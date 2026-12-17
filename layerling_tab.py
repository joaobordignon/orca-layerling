# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy"]
#
# [tool.orcaslicer.plugin]
# name = "layerling"
# description = "The layerling CAD editor as an OrcaSlicer tab: send exports straight to the plate."
# author = "joaobordignon"
# version = "1.0.2"
# ///
"""Embed the layerling editor and import protocol v1 exports over D-Bus.

The Downloads watcher also supports editors without the protocol.

This is the source file. tools/build.py inlines layerling_host.js into
HOST_MODULE and writes the single-file plugin to dist/layerling_linux.py.
"""

import base64
import hmac
import json
import os
import re
import secrets
import shutil
import struct
import subprocess
import sys
import threading
import time
import unicodedata
from pathlib import Path

try:
    import orca
except ImportError:  # imported outside OrcaSlicer (syntax check, tests)
    orca = None


# The tab opens layerling's start page: the user creates or opens a design
# there, and the editor says hello once a design is open.
WEB_URL = "https://layerling.com/"
# The Omarchy layerling app serves layerling here while it runs. A local URL
# the user sets in the config is used exactly as written.
DEFAULT_LOCAL_URL = "http://127.0.0.1:47317/"
SOURCES = ("web", "local")
DEFAULT_SOURCE = "web"
LAYERLING_APP = "/usr/bin/layerling"
# The D-Bus hand-off and the find(1) listing below are Linux-only for now.
CAN_SEND = sys.platform.startswith("linux")
# Formats OrcaSlicer adds to the plate as objects when handed one file
# (Plater::load_files, LoadFilesType::SingleOther -> LoadStrategy::LoadModel,
# OrcaSlicer 2.5.2). A single 3MF goes to open_3mf_file instead: it replaces
# the plate and becomes the project file, so Ctrl+S would overwrite the
# design. 3MF is therefore refused, also from Downloads.
SEND_FORMATS = ("stl", "step", "obj")
MODEL_EXTS = (".stl", ".step", ".stp", ".obj", ".3mf")  # watched in Downloads; .3mf only to explain the refusal
PROJECT_3MF_TEXT = "3MF opens as a project in OrcaSlicer; send STL instead"
MAX_MODEL_BYTES = 300 * 1024 * 1024
MAX_OFFER_BYTES = 200 * 1024 * 1024
OFFER_MEDIA_TYPES = {
    ".stl": "model/stl",
    ".3mf": "model/3mf",
    ".obj": "model/obj",
    ".step": "model/step",
    ".stp": "model/step",
}
_editor_state = (None, False, False)
# The last "saved for layerling" message the tab page has not seen yet.
_pending_saved: list[dict] = []
WHOLE_PLATE_FILE = "whole-plate.3mf"
# What the shell page may ask for. Settings and starting layerling are not in it.
SHELL_ACTIONS = frozenset(("shell_ready", "ready", "resume", "bye", "editor_state", "log", "file", "add_copy", "send_download"))
# The tab capability, for the settings in the Prepare panel (config is per capability).
_tab = None
# Inside OrcaSlicer, layerling's Import file chooser hides STL/3MF (its type
# filter matches nothing in Orca's bundled GTK) and drag and drop into the
# tab does not work, so the user types the path.
# Confirmed live: Ctrl+L there opens only a full absolute path ("/home/…");
# "~/…" or a path without the leading slash fails.
IMPORT_STEPS = ("1. In layerling, open Import. 2. Click 'click to choose from your computer'. "
                "3. In the file window press Ctrl+L, paste the full path (Ctrl+V) and press Enter.")
POLL_SECONDS = 2.0

TAB_ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32">
<rect width="32" height="32" rx="7" fill="#1f2329"/>
<path d="M7 22h18M9 18h14M11 14h10M13 10h6" stroke="#ff9f1c" stroke-width="2.4" stroke-linecap="round"/>
</svg>"""


# Replaced with the contents of layerling_host.js by tools/build.py.
HOST_MODULE = None

# ------------------------------------------------------------------
# Config
# ------------------------------------------------------------------

def valid_local_url(value) -> bool:
    return (isinstance(value, str) and len(value) <= 2048
            and re.fullmatch(r"https?://[^\s/?#]+[^\s]*", value) is not None)


def read_config(cfg: dict) -> dict:
    """Config with defaults filled in; older keys and bad values are ignored."""
    source = cfg.get("source")
    if source == "home":  # 0.x name of the local source
        source = "local"
    local_url = cfg.get("local_url")
    return {
        "source": source if source in SOURCES else DEFAULT_SOURCE,
        "local_url": local_url if valid_local_url(local_url) else DEFAULT_LOCAL_URL,
        # Off by default: while on, any model downloaded by any app goes onto the plate.
        "auto": bool(cfg.get("auto", False)),
    }


def init_message(cfg: dict, can_send: bool, has_app: bool) -> dict:
    cfg = read_config(cfg)
    return {
        "type": "init",
        "sources": {"web": WEB_URL, "local": cfg["local_url"]},
        "source": cfg["source"],
        "auto": cfg["auto"],
        "canSend": can_send,
        "hasApp": has_app,
    }


# ------------------------------------------------------------------
# Paths
# ------------------------------------------------------------------

# Only the folder matters: a cloud install gets a generated file name.
HERE = Path(__file__).resolve().parent
_storage: list[Path] = []
_panel_downloads: dict[Path, float] = {}
_panel_downloads_lock = threading.Lock()


XDG_USER_DIR = "/usr/bin/xdg-user-dir"
_downloads: list[Path] = []


def xdg_download_command() -> list[str]:
    return [XDG_USER_DIR, "DOWNLOAD"]


def find_downloads_dir() -> Path:
    """The user's download folder: xdg-user-dir, then $XDG_DOWNLOAD_DIR, then ~/Downloads.

    user-dirs.dirs is not read: Orca's audit denies every path containing
    "config", whatever is declared.
    """
    home = Path.home()
    if os.path.exists(XDG_USER_DIR):
        try:
            out = subprocess.run(xdg_download_command(), capture_output=True, text=True, timeout=5).stdout.strip()
            folder = Path(out)
            # Without a DOWNLOAD entry xdg-user-dir answers $HOME.
            if out and folder.is_absolute() and folder != home and folder.is_dir():
                return folder
        except Exception:
            pass
    value = os.environ.get("XDG_DOWNLOAD_DIR", "").replace("$HOME", str(home))
    if value and Path(value).is_absolute() and Path(value).is_dir():
        return Path(value)
    return home / "Downloads"


def downloads_dir() -> Path:
    # Found once, while loading (register_capabilities declares it), and kept:
    # the permissions name this folder, and nothing is run for it later.
    if not _downloads:
        _downloads.append(find_downloads_dir())
    return _downloads[0]


# Where orca.host.plugin.storage() answers (seen in plugins installed from
# Orca Cloud, OrcaSlicer 2.5): in register_capabilities and other plugin
# callbacks, yes; in a page's on_message, no; at import time, no. For a cloud
# install it is orca_plugins/plugin_data/_subscribed/<user>/<key>/.
def storage_dir() -> Path:
    """Where staged exports, the D-Bus helper and the tab icon go.

    orca.host.plugin.storage() answers inside plugin callbacks such as
    register_capabilities, but not in a page's on_message, so the first
    answer is kept: the permissions declared at load name the same folder
    that is written later. The folder is created here, on the loading thread,
    because Orca's audit denies os.mkdir from worker threads and never saves
    a grant for it. Without storage() (older builds, tests) the plugin's own
    folder is used; it exists already.
    """
    if not _storage:
        folder = HERE
        try:
            candidate = Path(os.path.realpath(os.fspath(orca.host.plugin.storage())))
            candidate.mkdir(parents=True, exist_ok=True)
            if candidate.is_dir():
                folder = candidate
        except Exception:
            pass
        _storage.append(folder)
    return _storage[0]


# ------------------------------------------------------------------
# One file per design
# ------------------------------------------------------------------
# Every send of the same design writes the same file, so the object Orca
# loaded from it can be replaced in place with Reload from disk (OrcaSlicer
# 2.5.2: right-click → More → Reload from disk, or Ctrl+Shift+R), which re-reads
# volume.source.input_file and keeps position, rotation, scale and settings.

DESIGN_NAME_MAX = 80
# Not allowed in file names on Windows; replaced so names travel.
_UNSAFE_NAME_CHARS = re.compile(r'[<>:"|?*]')


def designs_dir(storage) -> Path:
    return Path(storage) / "designs"


def safe_design_name(file_name: str) -> str:
    """The file name a design is staged under: same input, same name.

    Directories, control characters and leading dots go; unicode letters
    stay; the extension is kept (lower case, .stp becomes .step) and the whole
    name is at most DESIGN_NAME_MAX characters.
    """
    base = str(file_name).replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(c for c in unicodedata.normalize("NFC", base) if unicodedata.category(c)[0] != "C")
    base = _UNSAFE_NAME_CHARS.sub("_", base)
    stem, dot, ext = base.rpartition(".")
    if not dot or not ext or " " in ext:
        stem, ext = base, ""
    ext = ext.lower()
    ext = "step" if ext == "stp" else ext
    ext = "." + ext if ext else ""
    ext = ext[:DESIGN_NAME_MAX // 2]
    stem = stem.lstrip(". ").rstrip(" .")[:DESIGN_NAME_MAX - len(ext)].rstrip(" .")
    return (stem or "layerling") + ext


def design_path(storage, file_name: str) -> Path:
    return designs_dir(storage) / safe_design_name(file_name)


def ensure_designs_dir(storage) -> Path:
    # On the loading thread only: Orca's audit denies os.mkdir from worker
    # threads and never saves a grant for it.
    folder = designs_dir(storage)
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"[layerling] could not create {folder}: {exc}", file=sys.stderr)
    return folder


def layerling_objects(model, storage) -> list[dict]:
    """Plate objects loaded from a file in designs_dir(storage).

    Read the model on the UI thread only: orca.host.model() is the live
    plater model, which the UI thread changes.
    """
    folder = os.path.realpath(designs_dir(storage))
    found = []
    for index, obj in enumerate(model.objects()):
        source = getattr(obj, "input_file", "") or ""
        if not source:
            continue
        path = os.path.realpath(source)
        if os.path.dirname(path) != folder:
            continue
        try:
            mtime = os.stat(path).st_mtime
        except OSError:
            mtime = None
        found.append({"object_index": index, "name": obj.name, "file": path, "mtime": mtime})
    return found


def is_on_plate(model, storage, path) -> bool:
    target = os.path.realpath(path)
    return any(o["file"] == target for o in layerling_objects(model, storage))


def sent_text(name: str, updated: bool) -> str:
    if updated:
        return f"Updated {name} — in Prepare, right-click it → More → Reload from disk"
    return f"On the plate: {name} — open the Prepare tab"


def notify_text(name: str, updated: bool) -> str:
    """The OrcaSlicer notification, shown in the 3D view of Prepare."""
    if updated:
        return f"{name} changed in layerling — right-click it → More → Reload from disk"
    return f"{name} from layerling is on the plate"


def list_command(folder: Path) -> list[str]:
    # Orca's audit blocks os.scandir on Downloads even with an fs_read grant
    # (and does not prompt), so the listing runs as one fixed, declarable
    # command instead. NUL-separated so any file name survives.
    return ["/usr/bin/find", str(folder), "-maxdepth", "1", "-type", "f", "-printf", "%T@\\t%s\\t%p\\0"]


def is_panel_download(path: Path, mtime: float) -> bool:
    with _panel_downloads_lock:
        return _panel_downloads.get(path) == mtime


def newest_export(folder: Path) -> Path | None:
    try:
        out = subprocess.run(list_command(folder), capture_output=True, timeout=10).stdout
    except Exception:
        return None
    best, best_time = None, -1.0
    for record in out.split(b"\0"):
        try:
            mtime, _size, path = record.decode("utf-8", "surrogateescape").split("\t", 2)
            mtime = float(mtime)
        except ValueError:
            continue
        candidate = Path(path)
        if candidate.suffix.lower() in MODEL_EXTS and mtime > best_time:
            if not is_panel_download(candidate, mtime):
                best, best_time = candidate, mtime
    return best


def folder_mtime(folder: Path) -> float:
    # os.stat is not an audited event: the cheap "did anything change?" check.
    try:
        return folder.stat().st_mtime
    except OSError:
        return 0.0


def describe(path: Path | None) -> dict | None:
    if path is None:
        return None
    try:
        st = path.stat()
    except OSError:
        return None
    return {"name": path.name, "path": str(path), "size": st.st_size, "mtime": st.st_mtime}


def refuse_project_3mf(file_name: str) -> None:
    if str(file_name).lower().rstrip(" .").endswith(".3mf"):
        raise ValueError(PROJECT_3MF_TEXT)


def log_summary(msg) -> str:
    """A message for the log: file contents shortened to their length."""
    if isinstance(msg, dict) and isinstance(msg.get("base64"), str):
        msg = {**msg, "base64": f"<{len(msg['base64'])} chars>"}
    try:
        text = json.dumps(msg, ensure_ascii=False, default=str)
    except Exception:
        text = repr(msg)
    return text[:300]


def error_text(exc: Exception) -> str:
    """What went wrong, without the file path an OSError puts in its text."""
    return (isinstance(exc, OSError) and exc.strerror) or str(exc)


def validate_file_payload(data: dict) -> tuple[str, str, bytes]:
    """Validate an export from the page before it reaches the staging file."""
    name = data.get("fileName")
    if not isinstance(name, str) or not isinstance(data.get("mediaType"), str):
        raise ValueError("invalid file metadata")
    refuse_project_3mf(name)
    basename = name.replace("\\", "/").rsplit("/", 1)[-1]
    _, dot, extension = basename.rpartition(".")
    extension = "step" if extension.lower() == "stp" else extension.lower()
    ext = dot + extension
    if not dot or extension not in SEND_FORMATS:
        raise ValueError(f"unexpected file extension {ext!r}")

    size = data.get("size")
    if type(size) is not int or not 0 < size <= MAX_MODEL_BYTES:
        raise ValueError("file is empty or exceeds the size limit")
    encoded = data.get("base64")
    if not isinstance(encoded, str) or len(encoded) != 4 * ((size + 2) // 3):
        raise ValueError("invalid base64 length")
    try:
        payload = base64.b64decode(encoded, validate=True)
    except ValueError as exc:
        raise ValueError("invalid base64 payload") from exc
    if len(payload) != size:
        raise ValueError("file size does not match payload")

    return safe_design_name(name), ext, payload


def export_design_name(data: dict) -> str:
    """The design file name of an export, checked without decoding it (UI thread)."""
    name = data.get("fileName")
    if not isinstance(name, str):
        raise ValueError("invalid file metadata")
    refuse_project_3mf(name)
    safe = safe_design_name(name)
    if Path(safe).suffix[1:] not in SEND_FORMATS:
        raise ValueError(f"unexpected file extension {Path(safe).suffix!r}")
    return safe


# ------------------------------------------------------------------
# Hand-off to the running OrcaSlicer
# ------------------------------------------------------------------

def orca_executable() -> str:
    try:
        return os.path.realpath("/proc/self/exe")
    except OSError:
        return sys.executable or "orca-slicer"


# Hands a file to the OrcaSlicer that started this shell ($PPID), over the
# D-Bus channel Orca's single-instance check listens on. That listener runs
# even with "single instance" off in Preferences, unlike `orca-slicer <file>`,
# which then opens a second window. Orca's permission grant needs a fixed
# command line, so nothing per design is on it: the file to send is the first
# line of send_path.txt beside the script, written just before each run, and
# the bus name (it ends in a hash that can change between Orca builds) is
# looked up at send time.
SEND_SCRIPT = r"""#!/bin/sh
# Written by the layerling OrcaSlicer plugin. Usage: send_to_orca.sh ORCA_EXE
# Sends the file named on the first line of send_path.txt next to this script.
exe=$1
IFS= read -r f < "$(dirname "$0")/send_path.txt" || [ -n "$f" ] || { echo "no file in send_path.txt" >&2; exit 2; }
[ -f "$f" ] || { echo "not a file: $f" >&2; exit 2; }
names=$(busctl --user list --no-legend 2>/dev/null | awk '$1 ~ /^com[.]orcaslicer[.]OrcaSlicer[.]InstanceCheck[.]/ {print $1, $2}')
name=$(printf '%s\n' "$names" | awk -v pid="$PPID" '$2 == pid {print $1; exit}')
[ -n "$name" ] || name=$(printf '%s\n' "$names" | awk 'NF {print $1; exit}')
[ -n "$name" ] || { echo "OrcaSlicer is not listening on D-Bus" >&2; exit 3; }
esc() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'; }
exec dbus-send --session --type=method_call --dest="$name" "/$(printf '%s' "$name" | tr . /)" \
  "$name.AnotherInstance" "string:\"$(esc "$exe")\";\"$(esc "$f")\""
"""

def send_script_path() -> Path:
    return storage_dir() / "send_to_orca.sh"


def send_path_file() -> Path:
    return storage_dir() / "send_path.txt"


def write_send_script() -> None:
    path = send_script_path()
    try:
        if not path.is_file() or path.read_text(encoding="utf-8") != SEND_SCRIPT:
            with open(path, "w", encoding="utf-8") as out:
                out.write(SEND_SCRIPT)
    except OSError as exc:
        print(f"[layerling] could not write {path}: {exc}", file=sys.stderr)


def send_command() -> list[str]:
    # The one command declared to Orca's audit; the file goes via send_path.txt.
    return ["/bin/sh", str(send_script_path()), orca_executable()]


def start_layerling_command() -> list[str]:
    return [LAYERLING_APP]


def hand_to_orca(model_path: Path) -> tuple[bool, str]:
    """Load model_path into the running OrcaSlicer (it is added as a new object)."""
    try:
        with open(send_path_file(), "w", encoding="utf-8") as out:
            out.write(os.path.realpath(model_path) + "\n")
        proc = subprocess.run(send_command(), capture_output=True, text=True, timeout=15)
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()[:300]
    return True, "D-Bus"


def notification_level(ui):
    """ImportantNotificationLevel (stays until closed), else Regular (fades), else None.

    The enum is orca.host.ui.NotificationLevel; export_values() also puts
    the values on orca.host.ui itself (PluginHostUi.cpp, OrcaSlicer 2.5.2).
    """
    levels = getattr(ui, "NotificationLevel", None)
    for name in ("ImportantNotificationLevel", "RegularNotificationLevel"):
        for owner in (levels, ui):
            level = getattr(owner, name, None)
            if level is not None:
                return level
    return None


def notify(text: str) -> str:
    """Show text as an OrcaSlicer notification in the 3D view. Returns "" or why not.

    push_notification marshals itself onto the UI thread and waits for it
    (run_on_ui_blocking in OrcaSlicer 2.5's PluginHostUi.cpp), so a worker
    thread may call it. Orca does not log a plugin's stderr, so the caller
    shows the reason in the page log.
    """
    ui = getattr(getattr(orca, "host", None), "ui", None)
    push = getattr(ui, "push_notification", None)
    if push is None:
        return "this OrcaSlicer has no orca.host.ui.push_notification"
    level = notification_level(ui)
    if level is None:
        return "this OrcaSlicer has no NotificationLevel"
    try:
        push(level, text)
        return ""
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        print(f"[layerling] notification failed: {error}", file=sys.stderr)
        return error


# ------------------------------------------------------------------
# Page
# ------------------------------------------------------------------

PAGE_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>layerling</title>
<style>
  :root { color-scheme: light dark; --bar: #1f2329; --fg: #e8eaed; --muted: #9aa0a6; --accent: #ff9f1c; --ok: #34c759; --bad: #ff453a; }
  html, body { margin: 0; height: 100%; background: var(--bar); color: var(--fg); font: 13px/1.4 system-ui, sans-serif; }
  body { display: flex; flex-direction: column; }
  .bar { display: flex; align-items: center; gap: 10px; padding: 6px 10px; border-bottom: 1px solid #343942; flex: none; flex-wrap: wrap; }
  .bar b { color: var(--accent); }
  button, select, input[type=url] { font: inherit; padding: 4px 12px; border-radius: 6px; border: 1px solid #4a505a; background: #2b3038; color: var(--fg); }
  button, select { cursor: pointer; }
  input[type=url] { width: 22ch; padding: 4px 8px; }
  input[type=url]:invalid { border-color: var(--bad); }
  button.primary { background: var(--accent); border-color: var(--accent); color: #1a1a1a; font-weight: 600; }
  button:disabled { opacity: .5; cursor: default; }
  label { display: flex; align-items: center; gap: 4px; color: var(--muted); }
  [hidden] { display: none !important; }
  #info { color: var(--muted); min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; }
  #status { white-space: nowrap; }
  #saved { display: flex; align-items: center; gap: 6px; min-width: 0; color: var(--fg); }
  #saved[hidden] { display: none; }
  #savedtext { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
  #savedpath { width: 28ch; padding: 3px 6px; font: 12px ui-monospace, monospace; }
  #saved .x, #howtopanel .x { padding: 0 6px; border: 0; background: transparent; font-size: 16px; }
  #howtopanel { flex: none; display: flex; align-items: flex-start; gap: 10px; padding: 8px 12px;
                background: #2b3038; border-bottom: 1px solid #343942; }
  #howtopanel[hidden] { display: none; }
  #howtopanel p { margin: 0; flex: 1; }
  #toast-actions { display: flex; gap: 6px; flex: none; }
  #toast-actions:empty { display: none; }
  #toast #toast-actions button { border: 1px solid rgba(255, 255, 255, .6); border-radius: 6px; padding: 2px 8px; font-size: 13px; line-height: 1.4; }
  #toast.saved { background: #1a73e8; }
  #status.ok { color: var(--ok); } #status.bad { color: var(--bad); }
  #nokeep { flex: none; margin: 0; padding: 6px 10px; background: #5c3b00; color: #ffe2b0; border-bottom: 1px solid #8a5a00; }
  .stage { flex: 1; position: relative; min-height: 0; }
  iframe { position: absolute; inset: 0; width: 100%; height: 100%; border: 0; background: #fff; }
  #toast { position: absolute; top: 12px; left: 50%; transform: translateX(-50%); z-index: 10; max-width: min(640px, calc(100% - 32px));
           display: flex; align-items: flex-start; gap: 12px; padding: 10px 12px 10px 16px; border-radius: 8px; color: #fff;
           font-size: 14px; font-weight: 500; box-shadow: 0 6px 24px rgba(0, 0, 0, .35); }
  #toast.added { background: #1e8e3e; } #toast.updated { background: #1a73e8; } #toast.failed { background: #d93025; }
  #toast button { flex: none; padding: 0 6px; border: 0; background: transparent; color: inherit; font-size: 18px; line-height: 1.2; }
  #toast-text { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  #down { position: absolute; inset: 0; display: none; flex-direction: column; align-items: center; justify-content: center; gap: 12px; text-align: center; padding: 16px; }
  #down p { margin: 0; max-width: 46ch; color: var(--muted); }
  #log { flex: none; max-height: 7em; overflow: auto; margin: 0; padding: 4px 10px; font: 11px/1.4 ui-monospace, monospace; color: var(--muted); border-top: 1px solid #343942; display: none; }
  /* color-scheme must match the shell's frame element, or WebKit paints the frame opaque. */
  html.shelled { color-scheme: dark; overflow: hidden; }
  html.shelled, html.shelled body { height: auto; min-height: 0; background: transparent; }
  html.shelled .stage { flex: none; height: 0; }
  html.shelled #app, html.shelled #down { display: none; }
  html.shelled .bar { background: var(--bar); }
  html.shelled #log { background: var(--bar); order: -1; }
  html.shelled .bar, html.shelled #howtopanel { order: -2; }
</style>
</head>
<body>
  <div class="bar">
    <b>layerling</b>
    <span id="info" title="Send STL (STEP and OBJ work too): it is added to the plate as an object. 3MF is not sent: OrcaSlicer opens it as a project, which replaces the plate.">Connecting…</span>
    <span id="status"></span>
    <button id="addcopy" hidden title="Put one more copy of this design on the plate">Add another copy</button>
    <span id="saved" hidden>
      <span id="savedtext"></span>
      <input id="savedpath" readonly hidden aria-label="Full path of the saved file">
      <button id="copypath" title="Copy the full path, to paste in the file window">Copy path</button>
      <button id="howto" aria-expanded="false" aria-controls="howtopanel">How to import</button>
      <button id="saveddismiss" class="x" title="Dismiss" aria-label="Dismiss">×</button>
    </span>
    <select id="source" title="Which layerling to show">
      <option value="web">layerling.com</option>
      <option value="local">Local layerling</option>
    </select>
    <input id="localurl" type="url" hidden required pattern="https?://.+" title="Address of your local layerling (Enter to load)">
    <label id="autolabel" title="Exports that land in Downloads go onto the plate (for a layerling without Send to OrcaSlicer)"><input type="checkbox" id="auto"> exports too</label>
    <button id="reload" title="Reload layerling">⟳</button>
    <button id="logbtn" title="Show log">log</button>
  </div>
  <div id="howtopanel" hidden><p id="howtosteps"></p><button id="howtoclose" class="x" title="Close" aria-label="Close">×</button></div>
  <p id="nokeep" role="note"><b>Designs made here are not kept:</b> they are lost when OrcaSlicer closes.
    This happens with a layerling older than 1.205.0, or when it could not be reached.
    Before closing, click <b>Back up all</b> on layerling's start page; next time, click <b>Restore backup</b>.</p>
  <div class="stage">
    <div id="toast" role="status" aria-live="polite" hidden><span id="toast-text"></span><span id="toast-actions"></span><button id="toast-close" title="Close" aria-label="Close">×</button></div>
    <iframe id="app" allow="clipboard-read; clipboard-write; fullscreen"
            sandbox="allow-scripts allow-same-origin allow-downloads allow-forms allow-popups allow-modals"></iframe>
    <div id="down">
      <h3 style="margin:0">Local layerling isn't running</h3>
      <p id="downtext"></p>
      <button class="primary" id="start" hidden>Start layerling</button>
      <button id="useweb">Use layerling.com</button>
      <p id="downnote"></p>
    </div>
  </div>
  <pre id="log"></pre>
<script>__HOST_MODULE__</script>
<script>
const PROJECT_3MF_TEXT = __PROJECT_3MF_TEXT__;
const NO_SEND_TEXT = 'Sending to the plate works on Linux for now';
const NO_SEND_HINT = 'Export (download) from layerling, then open the file in OrcaSlicer.';
const HANDSHAKE_MS = 10000;
const $ = (id) => document.getElementById(id);
const log = (msg) => { const t = new Date().toLocaleTimeString(); $('log').textContent += `[${t}] ${msg}\n`; $('log').scrollTop = 1e9; };
// In the shell mode this same page runs in a sandboxed frame of layerling's
// orca-shell.html, which is on top of the tab: it relays to the plugin and the editor.
const SHELLED = __SHELLED__;
const toShell = (m, transfer) => parent.postMessage(m, '*', transfer || []);
const shellListeners = {};
const on = (kind, fn) => { (shellListeners[kind] ||= []).push(fn); };
if (SHELLED) {
  window.addEventListener('message', (event) => {
    if (event.source !== parent || !event.data) return;
    for (const fn of shellListeners[event.data.k] || []) fn(event.data);
  });
}
const bridge = SHELLED
  ? { postMessage: (message) => toShell({ k: 'orca', message }), onMessage: (fn) => on('plugin', (e) => fn(e.message)) }
  : (typeof orca !== 'undefined' ? orca : null);
const hasOrca = !!bridge && typeof bridge.postMessage === 'function';
// Any page shown in this tab gets the orca bridge; the plugin obeys only this token.
const PAGE_TOKEN = __PAGE_TOKEN__;
const post = (m) => { if (hasOrca) bridge.postMessage({ ...m, token: PAGE_TOKEN }); else log('no orca bridge: ' + JSON.stringify(m).slice(0, 200)); };
const status = (text, cls) => { $('status').textContent = text; $('status').className = cls || ''; };
const info = (text) => { $('info').textContent = text; $('info').title = text; };
let sources = __SOURCES__;
let source = 'web', canSend = false, connected = false, waitTimer = null, handshakeTimer = null, loadSequence = 0;
let host = null;

// Shell mode: the editor frame belongs to the shell; these stand in for it.
const editorFrame = {
  postMessage: (data) => toShell({ k: 'editor', data }, data && data.data instanceof ArrayBuffer ? [data.data] : []),
};
const iframe = SHELLED ? {
  contentWindow: editorFrame,
  style: {},
  set src(url) { toShell({ k: 'load' }); },
  addEventListener: (type, fn) => on('frame-' + type, fn),
} : $('app');
const editorEvents = SHELLED ? {
  addEventListener: (type, fn) => on('from-editor', (e) => fn({ source: editorFrame, origin: e.origin, data: e.data })),
  removeEventListener: () => {},
} : window;
const reportEditor = () => {
  if (hasOrca) post({ action: 'editor_state', connected, offers: connected && host?.offers() === true });
};
const disconnectEditor = () => {
  connected = false;
  reportEditor();
};

iframe.addEventListener('load', () => host?.frameLoaded());

function createHost() {
  return createLayerlingHost({
    window: editorEvents, iframe, name: 'OrcaSlicer', accepts: __SEND_FORMATS__, maxBytes: __MAX_MODEL_BYTES__,
    onReady() {
      connected = true;
      clearTimeout(handshakeTimer);
      reportEditor();
      info(canSend ? 'Connected — use Export → Send to OrcaSlicer' : NO_SEND_HINT);
      log('layerling answered the handshake');
    },
    onDisconnect: disconnectEditor,
    onFile({ fileName, mediaType, size, data }) {
      if (!hasOrca) return;
      if (!canSend) {
        status(NO_SEND_TEXT);
        return;
      }
      status('Sending…');
      try {
        const bytes = new Uint8Array(data);
        const chunks = [];
        // Multiples of three keep padding confined to the last base64 chunk.
        const chunkSize = 3 * 8192;
        for (let offset = 0; offset < size; offset += chunkSize) {
          chunks.push(btoa(String.fromCharCode(...bytes.subarray(offset, offset + chunkSize))));
        }
        log(`file from layerling: ${fileName} (${size} bytes)`);
        post({ action: 'file', fileName, mediaType, size, base64: chunks.join('') });
      } catch (error) {
        status('Not sent', 'bad');
        log('could not send export: ' + error.message);
      }
    },
  });
}

function noHandshake() {
  // The start page says nothing: the editor says hello once a design is open.
  if (connected || !canSend) return;
  info($('auto').checked
    ? 'Create or open a design — Send to OrcaSlicer is in its Export window. Downloaded exports go onto the plate too.'
    : 'Create or open a design — Send to OrcaSlicer is in its Export window.');
  log('no handshake yet (start page, or a layerling without protocol v1)');
}

async function reachable(url) {
  // An opaque no-cors answer still proves the server is up; a refused connection rejects.
  try { await fetch(url, { mode: 'no-cors', cache: 'no-store' }); return true; } catch { return false; }
}

// The shell is there if its marker image loads (layerling.com sends no CORS header).
function hasShell(url) {
  return new Promise((resolve) => {
    const image = new Image();
    const done = (found) => { clearTimeout(timer); image.onload = image.onerror = null; resolve(found); };
    const timer = setTimeout(done, 5000, false);
    image.onload = () => done(true);
    image.onerror = () => done(false);
    image.src = new URL('orca-shell-marker.png?t=' + Date.now(), url).href;
  });
}
let shellToken = '';
// Tells the plugin this page is not moving to the shell, so it can send what waited.
const stay = () => { if (!SHELLED) post({ action: 'stay' }); };

async function load(next) {
  const sequence = ++loadSequence;
  source = sources[next] ? next : 'web';
  // In the shell mode there is no "not running" screen: keep the loaded editor.
  if (SHELLED && source === 'local' && !await reachable(sources[source])) {
    if (sequence === loadSequence) toast('Local layerling is not running. Start it, then press reload.', 'failed');
    return;
  }
  if (sequence !== loadSequence) return;
  if (host) host.reset();
  disconnectEditor();
  clearTimeout(waitTimer); clearTimeout(handshakeTimer);
  $('source').value = source;
  $('localurl').hidden = source !== 'local';
  $('localurl').value = sources.local;
  const url = sources[source];
  const available = SHELLED || source !== 'local' || await reachable(url);
  if (sequence !== loadSequence) return;
  if (!available) {
    stay();
    $('down').style.display = 'flex'; iframe.style.visibility = 'hidden';
    $('downtext').textContent = `The tab shows your local layerling at ${new URL(url).host}, which answers only while it runs.`;
    info('Local layerling is not running');
    waitTimer = setTimeout(() => load(source), 3000);
    return;
  }
  $('down').style.display = 'none'; iframe.style.visibility = 'visible';
  if (shellToken && await hasShell(url)) {
    if (sequence !== loadSequence) return;
    log('opening the layerling shell page');
    location.replace(new URL('orca-shell.html', url).href + '#t=' + shellToken);
    return;
  }
  if (sequence !== loadSequence) return;
  stay();
  if (canSend) {
    info('Waiting for the editor handshake…');
    handshakeTimer = setTimeout(noHandshake, HANDSHAKE_MS);
  } else {
    info(NO_SEND_HINT);
  }
  iframe.src = url;
  log('loading ' + url);
}

$('source').onchange = () => { post({ action: 'source', value: $('source').value }); load($('source').value); };
$('localurl').onchange = () => {
  const field = $('localurl');
  if (!field.checkValidity()) { field.reportValidity(); return; }
  sources.local = field.value.trim();
  post({ action: 'local_url', value: sources.local });
  load('local');
};
$('auto').onchange = () => { post({ action: 'auto', value: $('auto').checked }); if (!connected && canSend) noHandshake(); };
$('reload').onclick = () => load(source);
$('start').onclick = () => { $('downnote').textContent = 'Starting… the layerling window opens too; you can leave it in the background.'; post({ action: 'start_layerling' }); };
$('useweb').onclick = () => { post({ action: 'source', value: 'web' }); load('web'); };
$('logbtn').onclick = () => { const l = $('log'); l.style.display = l.style.display === 'block' ? 'none' : 'block'; };
window.addEventListener('error', (e) => log('page error: ' + e.message));

// A toast over the editor: the Orca notification is only drawn in the 3D view.
// Added and updated hide after TOAST_MS unless hovered; failures stay until closed.
const TOAST_MS = 8000;
let toastTimer = null, toastHover = false;
function hideToast() { clearTimeout(toastTimer); $('toast').hidden = true; }
function armToast() {
  clearTimeout(toastTimer);
  if (!$('toast').hidden && $('toast').className !== 'failed' && !toastHover) toastTimer = setTimeout(hideToast, TOAST_MS);
}
function toast(text, kind, actions = []) {
  $('toast-text').textContent = text;
  $('toast-actions').replaceChildren(...actions.map(([label, onclick]) => {
    const button = document.createElement('button');
    button.textContent = label; button.onclick = onclick;
    return button;
  }));
  $('toast').className = kind;
  $('toast').hidden = false;
  armToast();
}
$('toast').onmouseenter = () => { toastHover = true; clearTimeout(toastTimer); };
$('toast').onmouseleave = () => { toastHover = false; armToast(); };
$('toast-close').onclick = hideToast;

// Where the Prepare panel saved a file for layerling's Import (when the editor
// could not take it directly), with the full path to paste in the file window.
let savedPath = '';
function showHowto(open) {
  $('howtopanel').hidden = !open;
  $('howto').setAttribute('aria-expanded', String(open));
}
async function copySavedPath() {
  try {
    await navigator.clipboard.writeText(savedPath);
    status('Path copied', 'ok');
  } catch {
    // No clipboard API in this web view: select the path so Ctrl+C copies it.
    const field = $('savedpath');
    field.hidden = false; field.focus(); field.select();
    let copied = false;
    try { copied = document.execCommand('copy'); } catch {}
    status(copied ? 'Path copied' : 'Press Ctrl+C to copy the path', copied ? 'ok' : '');
  }
}
function savedForLayerling(msg) {
  savedPath = msg.path;
  const text = `Saved for layerling: ${msg.path}`;
  $('savedtext').textContent = text; $('savedtext').title = msg.path;
  $('savedpath').value = msg.path; $('savedpath').hidden = true;
  $('howtosteps').textContent = msg.steps;
  $('saved').hidden = false;
  log(`saved for layerling: ${msg.path}`);
  toast(text, 'saved', [['Copy path', copySavedPath], ['How to import', () => showHowto(true)]]);
}
$('copypath').onclick = copySavedPath;
$('howto').onclick = () => showHowto($('howtopanel').hidden);
$('howtoclose').onclick = () => showHowto(false);
$('saveddismiss').onclick = () => { $('saved').hidden = true; showHowto(false); };

function sent(msg) {
  if (!msg.ok) {
    status('Not sent', 'bad'); $('addcopy').hidden = true;
    toast(`Not sent: ${msg.error}`, 'failed');
    log(`send failed: ${msg.error}`); $('log').style.display = 'block';
    return;
  }
  status(msg.text, 'ok');
  toast(msg.text, msg.updated ? 'updated' : 'added');
  log(`${msg.name}: ${msg.updated ? 'already on the plate, file updated' : 'sent to the plate (' + msg.via + ')'}`);
  // An update replaces nothing by itself; one more copy is the other choice.
  $('addcopy').hidden = !msg.updated;
  $('addcopy').dataset.name = msg.name;
}

$('addcopy').onclick = () => {
  $('addcopy').hidden = true;
  status('Sending…');
  post({ action: 'add_copy', name: $('addcopy').dataset.name });
};

// Everything the editor says, for the log panel and Orca's log; file data as its size only.
editorEvents.addEventListener('message', (event) => {
  const m = event.data;
  if (event.source !== iframe.contentWindow || !m || typeof m.type !== 'string' || !m.type.startsWith('layerling:')) return;
  let text = `editor → ${m.type}`;
  if (m.fileName !== undefined) text += ` ${m.fileName}`;
  if (m.size !== undefined) text += ` (${m.size} bytes)`;
  log(text);
  if (hasOrca) post({ action: 'log', text });
  // The host module ignores formats it did not offer; say why for a 3MF.
  if (m.type === 'layerling:file' && typeof m.fileName === 'string' && /\.3mf$/i.test(m.fileName)) {
    status(PROJECT_3MF_TEXT, 'bad');
    toast(`Not sent: ${PROJECT_3MF_TEXT}`, 'failed');
  }
});

function init(msg) {
  sources = msg.sources || sources;
  canSend = !!msg.canSend;
  $('auto').checked = !!msg.auto;
  $('autolabel').hidden = !canSend;
  $('start').hidden = !msg.hasApp;
  shellToken = msg.shellToken || '';
  if (!host) host = createHost();
  if (SHELLED) {
    // Changing these needs the plugin's own page: they are in the Prepare panel.
    for (const id of ['source', 'localurl', 'autolabel', 'nokeep']) $(id).style.display = 'none';
  }
  if (canSend) log('plugin ready; exports are watched in Downloads');
  else { status(NO_SEND_TEXT); log('sending to the plate is not available on this system'); }
  load(msg.source);
}

function receiveOffer(msg) {
  try {
    if (host?.offers() && host.offer(msg.fileName, msg.mediaType, decodeOfferBase64(msg.base64))) {
      return;
    }
  } catch (error) {
    log('could not deliver offer: ' + error.message);
  }
  status('Offer unavailable — reconnect the editor and send again from Prepare', 'bad');
}

if (hasOrca) {
  if (!SHELLED) window.addEventListener('pagehide', () => {
    if (host) host.reset();
    disconnectEditor();
    post({ action: 'bye' });
  });
  // "Back" can restore this page without running its scripts again.
  if (!SHELLED) window.addEventListener('pageshow', (event) => { if (event.persisted) post({ action: 'resume' }); });
  bridge.onMessage((msg) => {
    log('plugin → ' + JSON.stringify(msg).slice(0, 200));
    switch (msg.type) {
      case 'init':
        init(msg);
        break;
      case 'offer':
        receiveOffer(msg);
        break;
      case 'new_export':
        log(`new export in Downloads: ${msg.file.name}`);
        if (msg.send) post({ action: 'send_download', ref: msg.ref });
        break;
      case 'auto':
        $('auto').checked = !!msg.value;
        break;
      case 'log':
        log(msg.text);
        break;
      case 'saved_for_layerling':
        savedForLayerling(msg);
        break;
      case 'sent':
        sent(msg);
        break;
      case 'started':
        log(msg.ok ? 'layerling started' : 'could not start layerling: ' + msg.error);
        if (!msg.ok) $('downnote').textContent = msg.error;
        break;
      case 'error':
        status('Error', 'bad'); log(msg.message); $('log').style.display = 'block';
        break;
    }
  });
  if (SHELLED) {
    document.documentElement.classList.add('shelled');
    let last = '';
    const report = () => {
      const top = document.body.offsetHeight;
      const box = $('toast').hidden ? null : $('toast').getBoundingClientRect();
      const layout = { k: 'layout', top, total: box ? Math.max(top, Math.ceil(box.bottom) + 8) : top,
        left: box ? Math.floor(box.left) - 8 : 0, right: box ? Math.ceil(box.right) + 8 : 0 };
      const key = JSON.stringify(layout);
      if (last !== key) { last = key; toShell(layout); }
    };
    new ResizeObserver(report).observe(document.body);
    new MutationObserver(() => requestAnimationFrame(report)).observe(document.body, { subtree: true, childList: true, attributes: true });
    report();
  }
  post({ action: 'ready' });
} else {
  // Opened outside OrcaSlicer (a browser, for testing): the handshake still runs.
  $('log').style.display = 'block';
  init({ canSend: true, hasApp: false, auto: false, source: 'web' });
  info('orca bridge missing — not running inside OrcaSlicer');
}
</script>
</body>
</html>
"""


def host_module() -> str:
    if HOST_MODULE is not None:
        return HOST_MODULE
    # Source checkout only (tests, development): the built plugin has it inlined.
    return (HERE / "layerling_host.js").read_text(encoding="utf-8")


def page_html(token: str = "", shelled: bool = False) -> str:
    return (PAGE_HTML.replace("__PAGE_TOKEN__", json.dumps(token))
            .replace("__SHELLED__", json.dumps(shelled))
            .replace("__SOURCES__", json.dumps({"web": WEB_URL, "local": DEFAULT_LOCAL_URL}))
            .replace("__SEND_FORMATS__", json.dumps(SEND_FORMATS))
            .replace("__PROJECT_3MF_TEXT__", json.dumps(PROJECT_3MF_TEXT))
            .replace("__MAX_MODEL_BYTES__", str(MAX_MODEL_BYTES))
            .replace("__HOST_MODULE__", host_module()))


PANEL_LINKS = {
    "site": WEB_URL,
    "github": "https://github.com/henmedia/layerling",
    "guide": "https://layerling.com/guide",
    "sponsors": "https://github.com/sponsors/henmedia",
    "kofi": "https://ko-fi.com/henmedia",
}


def browser_command(url: str) -> list[str] | None:
    if sys.platform.startswith("linux"):
        return ["xdg-open", url]
    if sys.platform == "darwin":
        return ["open", url]
    return None


def open_panel_url(key) -> dict | None:
    """Open a known link and return a copyable fallback if the launch fails."""
    url = PANEL_LINKS.get(key) if isinstance(key, str) else None
    if url is None:
        return None
    try:
        if sys.platform == "win32":
            os.startfile(url)
            return None
        command = browser_command(url)
        if command and subprocess.Popen(command).wait(timeout=5) == 0:
            return None
    except subprocess.TimeoutExpired:
        # xdg-open can stay alive while the browser window is open.
        return None
    except (OSError, RuntimeError):
        pass
    return {"type": "link-fallback", "url": url}


def permissions(can_send: bool = CAN_SEND) -> dict:
    """Declare storage writes and the Prepare panel’s Downloads destination."""
    storage = storage_dir()
    downloads = downloads_dir()
    # Orca grants trees with a trailing /*. The panel's export names and
    # collision suffixes depend on the plate and Downloads at export time.
    outbox = str(storage / "outbox" / "*")
    perms = {
        "fs_readwrite": [str(storage), str(storage / "*"), outbox, str(downloads / "*")],
        "fs_read": [outbox],
    }
    browser_processes = [repr(command) for url in PANEL_LINKS.values()
                         if (command := browser_command(url)) is not None]
    if browser_processes:
        perms.update(process=browser_processes, threading=True)
    if not can_send:
        return perms
    designs = designs_dir(storage)
    perms["fs_readwrite"] += [str(designs), str(designs / "*"), str(send_path_file())]
    process = [*browser_processes, repr(list_command(downloads)), repr(send_command())]
    if os.path.exists(XDG_USER_DIR):
        process.append(repr(xdg_download_command()))
    if os.path.exists(LAYERLING_APP):
        process.append(repr(start_layerling_command()))
    perms["fs_read"].extend([str(downloads), str(downloads / "*")])
    perms.update(
        threading=True,
        process=process,
    )
    return perms


# ------------------------------------------------------------------
# Plugin
# ------------------------------------------------------------------

if orca is not None:
    class LayerlingPage(orca.pages.PagesPluginCapabilityBase):
        def get_name(self):
            return "layerling"

        def get_icon(self):
            try:
                icon = storage_dir() / "layerling_tab.svg"
                if not icon.exists() or icon.read_text(encoding="utf-8") != TAB_ICON_SVG:
                    icon.write_text(TAB_ICON_SVG, encoding="utf-8")
                return str(icon)
            except OSError:
                return ""

        def has_config_ui(self):
            return False

        def __init__(self):
            super().__init__()
            global _tab
            _tab = self

        def get_ui(self):
            # A new token for each page: only the page built here holds it.
            global _tab
            _tab = self
            self._token = secrets.token_hex(16)
            self._shell_token = secrets.token_hex(16)
            self._sent_names = set()
            self._on_top = False
            self._shell_source = None
            return page_html(self._token)

        # -- config -----------------------------------------------------
        def _cfg(self) -> dict:
            try:
                cfg = json.loads(self.get_config() or "{}")
                return cfg if isinstance(cfg, dict) else {}
            except Exception:
                return {}

        def _set_cfg(self, **changes) -> None:
            cfg = self._cfg()
            cfg.update(changes)
            self.save_config(json.dumps(cfg))

        # -- Downloads fallback -----------------------------------------
        def _start_watcher(self):
            if not CAN_SEND or getattr(self, "_watcher", None) is not None:
                return
            self._downloads = downloads_dir()
            self._storage = storage_dir()
            self._dir_mtime = folder_mtime(self._downloads)
            # Only exports made after the tab opened count: never an old download.
            self._seen = max(time.time(), (describe(newest_export(self._downloads)) or {}).get("mtime", 0.0))
            self._delivery_lock = threading.Lock()
            self._stop = threading.Event()
            self._watcher = threading.Thread(target=self._watch, name="layerling-watch", daemon=True)
            self._watcher.start()

        def _watch(self):
            while not self._stop.wait(POLL_SECONDS):
                # A finished download is created or renamed into place, which
                # bumps the folder's mtime; only then is a listing worth it.
                mtime = folder_mtime(self._downloads)
                if mtime == self._dir_mtime:
                    continue
                self._dir_mtime = mtime
                info = describe(newest_export(self._downloads))
                if not info or info["mtime"] <= self._seen:
                    continue
                time.sleep(0.8)  # wait until the browser has finished writing
                again = describe(Path(info["path"]))
                if (not again or again["size"] != info["size"]
                        or is_panel_download(Path(again["path"]), again["mtime"])):
                    continue
                self._seen = again["mtime"]
                send = read_config(self._cfg())["auto"]
                if send:
                    ref = secrets.token_hex(8)
                    self._announced = (ref, again["path"])
                # The plate may only be read on the UI thread, so the page
                # sends it back as "send_download" and on_message goes on.
                message = {"type": "new_export", "file": {"name": again["name"]}, "send": send}
                if send:
                    message["ref"] = ref
                self.post_message(message)

        def __del__(self):
            stop = getattr(self, "_stop", None)
            if stop is not None:
                stop.set()

        # -- sending ----------------------------------------------------
        # The plate is read here, in on_message, on the UI thread; the
        # decoding, writing and hand-off run on a worker thread.
        def _on_plate(self, path: Path) -> bool:
            try:
                return is_on_plate(orca.host.model(), storage_dir(), path)
            except Exception as exc:
                # Not knowing means adding: a second copy beats a lost send.
                print(f"[layerling] could not read the plate: {exc}", file=sys.stderr)
                return False

        def _deliver(self, name: str, prepare, updated: bool) -> None:
            """Write the design file and hand it over unless it is on the plate already.

            prepare() checks the input and returns write(dst); it runs before
            the design file is opened, so a bad send never truncates the file
            an object on the plate was loaded from. prepare=None: keep the file.
            """
            target = design_path(storage_dir(), name)
            with self._delivery_lock:
                try:
                    write = prepare() if prepare is not None else None
                except Exception as exc:
                    self.post_message({"type": "sent", "ok": False, "error": error_text(exc)})
                    return
                try:
                    if write is not None:
                        with open(target, "wb") as dst:
                            write(dst)
                except Exception as exc:
                    self.post_message({"type": "sent", "ok": False, "error": f"could not stage {name}: {error_text(exc)}"})
                    return
                ok, via = (True, "updated in place") if updated else hand_to_orca(target)
                if ok:
                    self.__dict__.setdefault("_sent_names", set()).add(name)
            text = sent_text(name, updated) if ok else ""
            if ok:
                error = notify(notify_text(name, updated))
                if error:
                    self.post_message({"type": "log", "text": f"OrcaSlicer notification not shown: {error}"})
            self.post_message({"type": "sent", "ok": ok, "updated": updated if ok else False, "name": name,
                               "text": text, "via": via if ok else "", "error": "" if ok else via})

        def _start(self, *args) -> None:
            threading.Thread(target=self._deliver, args=args, daemon=True).start()

        def _send_export(self, data: dict) -> None:
            try:
                name = export_design_name(data)
            except ValueError as exc:
                self.post_message({"type": "sent", "ok": False, "error": str(exc)})
                return
            updated = self._on_plate(design_path(storage_dir(), name))

            def prepare():
                payload = validate_file_payload(data)[2]
                return lambda dst: dst.write(payload)
            self._start(name, prepare, updated)

        def _send_download(self, source: Path) -> None:
            name = safe_design_name(source.name)
            if Path(name).suffix == ".3mf":
                self.post_message({"type": "sent", "ok": False, "name": name,
                                   "error": f"{name}: {PROJECT_3MF_TEXT}"})
                return
            if Path(name).suffix[1:] not in SEND_FORMATS:
                return
            updated = self._on_plate(design_path(storage_dir(), name))

            def prepare():
                src = open(source, "rb")  # fails here, before the design file is touched

                def copy(dst):
                    # Plain open(): shutil.copyfile is its own audit event, denied on worker threads.
                    with src:
                        while chunk := src.read(1 << 20):
                            dst.write(chunk)
                return copy
            self._start(name, prepare, updated)

        def _add_copy(self, name) -> None:
            if not isinstance(name, str) or safe_design_name(name) != name:
                return
            if not design_path(storage_dir(), name).is_file():
                self.post_message({"type": "sent", "ok": False, "error": f"{name} is no longer staged"})
                return
            self._start(name, None, False)

        def _start_layerling(self):
            try:
                subprocess.Popen(start_layerling_command(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
                self.post_message({"type": "started", "ok": True})
            except Exception as exc:
                self.post_message({"type": "started", "ok": False, "error": f"{type(exc).__name__}: {exc}"})

        def post_message(self, msg):
            # OrcaSlicer delivers to whatever page the tab shows, so nothing is
            # pushed unless the plugin's own page is there. Results wait for it.
            with self._gate():
                if not getattr(self, "_on_top", False):
                    if msg.get("type") in ("sent", "started"):
                        self._held = [*getattr(self, "_held", []), msg][-5:]
                    print(f"[layerling] page is away, not delivered: {msg.get('type')}", file=sys.stderr)
                    return False
            return self._push(msg)

        def _push(self, msg):
            # Everything the tab is told also goes to Orca's log.
            logged = {k: v for k, v in msg.items() if k not in ("html", "shellToken")}
            print(f"[layerling] → page: {log_summary(logged)}", file=sys.stderr)
            return super().post_message(msg)

        def _gate(self):
            # Send workers and the UI thread both touch the waiting results.
            return self.__dict__.setdefault("_lock", threading.Lock())

        def _deliver_waiting(self):
            """The page is back: push what waited for it."""
            with self._gate():
                self._on_top = True
                held, self._held = getattr(self, "_held", []), []
            if _pending_saved:
                held.append(_pending_saved.pop())
            for message in held:
                self.post_message(message)

        def _sender(self, data) -> str | None:
            """Check and remove the token; it never reaches a log. "page" or "shell"."""
            given = data.pop("token", None)
            if isinstance(given, str):
                for role, expected in (("page", getattr(self, "_token", None)),
                                       ("shell", getattr(self, "_shell_token", None))):
                    if expected and hmac.compare_digest(given.encode(), expected.encode()):
                        return role
            return None

        def _current_source(self) -> tuple:
            cfg = read_config(self._cfg())
            return cfg["source"], WEB_URL if cfg["source"] == "web" else cfg["local_url"]

        def settings(self) -> dict:
            cfg = read_config(self._cfg())
            return {**{key: cfg[key] for key in ("source", "local_url", "auto")}, "canSend": CAN_SEND}

        def change_settings(self, data: dict) -> None:
            """From the Prepare panel. Source and address apply after a restart."""
            if data.get("source") in SOURCES:
                self._set_cfg(source=data["source"])
            if valid_local_url(data.get("local_url")):
                self._set_cfg(local_url=data["local_url"])
            if isinstance(data.get("auto"), bool):
                self._set_cfg(auto=data["auto"])
                self.post_message({"type": "auto", "value": data["auto"]})

        def on_message(self, data):
            global _editor_state
            if not isinstance(data, dict):
                return
            data = dict(data)
            role = self._sender(data)
            if role is None:
                print("[layerling] ignored a message without the page token", file=sys.stderr)
                return
            action = data.get("action")
            if role == "shell" and action not in SHELL_ACTIONS:
                print(f"[layerling] refused from the shell page: {str(action)[:40]}", file=sys.stderr)
                return
            if action == "log":
                # The page's own log lines (e.g. what the editor sent).
                print(f"[layerling] page: {str(data.get('text'))[:300]}", file=sys.stderr)
                return
            print(f"[layerling] page → {log_summary(data)}", file=sys.stderr)
            try:
                if action == "shell_ready" and role == "shell":
                    _source, url = getattr(self, "_shell_source", None) or self._current_source()
                    # Past the gate: nothing else may go until the toolbar says "ready".
                    self._push({"type": "shell_toolbar", "url": url, "html": page_html(shelled=True)})
                elif action == "ready":
                    _editor_state = (self, False, False)
                    self._on_top = True
                    self._start_watcher()
                    init = init_message(self._cfg(), CAN_SEND, os.path.exists(LAYERLING_APP))
                    if role == "page":
                        # The shell page is opened from this address and stays on it
                        # until a restart, whatever the panel saves meanwhile.
                        self._shell_source = self._current_source()
                        init["shellToken"] = self._shell_token
                    else:
                        source, url = getattr(self, "_shell_source", None) or self._current_source()
                        init["hasApp"] = False
                        # Not told the other address: a web page has no need of the local one.
                        init["source"], init["sources"] = source, {source: url}
                    self.post_message(init)
                    if role == "shell":
                        self._deliver_waiting()
                elif action == "stay" and role == "page":
                    self._deliver_waiting()
                elif action == "resume":
                    _editor_state = (self, False, False)
                    self._deliver_waiting()
                elif action == "bye":
                    self._on_top = False
                    if _editor_state[0] is self:
                        _editor_state = (self, False, False)
                elif action == "editor_state" and _editor_state[0] is self:
                    connected = data.get("connected") is True
                    _editor_state = (self, connected, connected and data.get("offers") is True)
                elif action == "auto":
                    self._set_cfg(auto=bool(data.get("value")))
                elif action == "source":
                    if data.get("value") in SOURCES:
                        self._set_cfg(source=data["value"])
                        self._shell_source = self._current_source()
                elif action == "local_url":
                    if valid_local_url(data.get("value")):
                        self._set_cfg(local_url=data["value"])
                        self._shell_source = self._current_source()
                elif action == "file" and CAN_SEND:
                    self._start_watcher()
                    # Plate check here (UI thread); decoding and writing a big
                    # model run on a worker so Orca does not freeze.
                    self._send_export(data)
                elif action == "add_copy" and CAN_SEND:
                    self._start_watcher()
                    name = data.get("name")
                    if role == "page" or (isinstance(name, str) and name in getattr(self, "_sent_names", ())):
                        self._add_copy(name)
                elif action == "send_download" and CAN_SEND:
                    # Only the file the watcher announced, once.
                    announced = getattr(self, "_announced", None)
                    if announced and data.get("ref") == announced[0]:
                        self._announced = None
                        self._send_download(Path(announced[1]))
                elif action == "start_layerling" and os.path.exists(LAYERLING_APP):
                    self._start_layerling()
            except Exception as exc:
                self.post_message({"type": "error", "message": f"{type(exc).__name__}: {exc}"})

# ------------------------------------------------------------------
# Prepare panel
# ------------------------------------------------------------------

PANEL_HTML = r"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<style>
  :root { color-scheme: dark; --bar: #1f2329; --fg: #e8eaed; --muted: #9aa0a6; --accent: #ff9f1c; }
  body { margin: 0; height: 100vh; display: flex; flex-direction: column; background: var(--bar); color: var(--fg);
         font: 13px/1.4 system-ui, sans-serif; overflow-wrap: anywhere; }
  main { flex: 1; min-height: 0; overflow: auto; padding: 10px 12px; }
  footer { flex-shrink: 0; padding: 6px 12px; border-top: 1px solid #343942; color: var(--muted); font-size: 11px; }
  footer p { margin: 2px 0; }
  .link { display: inline; padding: 0; border: 0; background: transparent; color: inherit; text-decoration: underline; }
  #quick-guide { margin-top: 10px; }
  #quick-guide summary { cursor: pointer; font-weight: 600; }
  #quick-guide ol { padding-left: 20px; margin: 4px 0; }
  #quick-guide li { border: 0; padding: 3px 0; }
  #quick-guide .link { color: var(--accent); }
  h2 { font-size: 14px; margin: 10px 0 6px; }
  ul { margin: 0; padding: 0; list-style: none; }
  li { padding: 6px 0; border-bottom: 1px solid #343942; }
  p { margin: 4px 0; color: var(--muted); }
  .changed { color: var(--accent); }
  button, select { font: inherit; padding: 4px 10px; border-radius: 6px; border: 1px solid #4a505a;
                   background: #2b3038; color: var(--fg); cursor: pointer; }
  select { display: block; width: 100%; margin: 0 0 6px; }
  #export { background: var(--accent); color: #1a1a1a; font-weight: 600; }
  #status { margin-top: 8px; }
  #saved { margin: 8px 0; padding: 10px; border: 1px solid #4a505a; border-radius: 6px;
           background: #252a31; }
  .saved-header, .recent-row { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
  .recent-row button { font-size: 11px; padding: 3px 6px; flex-shrink: 0; }
  #copypath { display: block; width: 100%; padding: 8px; background: var(--accent);
              color: #1a1a1a; font-weight: 700; }
  #steps { margin: 6px 0 0; padding-left: 20px; color: var(--muted); }
  #steps li { padding: 0; border: none; }
  .path-field { width: 100%; box-sizing: border-box; margin: 4px 0; font: 12px ui-monospace, monospace;
                 background: #2b3038; color: var(--fg); border: 1px solid #4a505a; border-radius: 4px; padding: 3px 6px; }
</style>
<main>
<button id="refresh" type="button">Refresh</button>
<h2>From layerling</h2>
<ul id="designs"></ul>
<p id="empty">Loading…</p>
<h2>Send to layerling</h2>
<select id="target" aria-label="Object or whole plate">
  <option value="">Whole plate</option>
</select>
<button id="export" type="button">Send</button>
<p id="status" role="status"></p>
<div id="saved" hidden>
  <div class="saved-header">
    <strong id="savedname"></strong>
    <button id="dismiss" type="button">Dismiss</button>
  </div>
  <input id="savedpath" class="path-field" type="text" readonly aria-label="Full path">
  <button id="copypath" type="button">Copy full path</button>
  <ol id="steps">
    <li>Open the layerling tab → Import → click to choose.</li>
    <li>Press Ctrl+L, then Ctrl+V.</li>
    <li>Press Enter.</li>
  </ol>
</div>
<section id="recent" hidden>
  <h2>Recent files for layerling</h2>
  <ul id="recentfiles"></ul>
</section>
<section id="settings" hidden>
  <h2>Tab settings</h2>
  <select id="source" aria-label="Which layerling the tab shows">
    <option value="web">layerling.com</option>
    <option value="local">Local layerling</option>
  </select>
  <input id="localurl" class="path-field" type="url" required pattern="https?://.+" aria-label="Address of your local layerling">
  <p>The source and address apply after restarting OrcaSlicer.</p>
  <label id="autolabel" title="Exports that land in Downloads go onto the plate"><input type="checkbox" id="auto"> Send downloaded exports too</label>
</section>
<details id="quick-guide">
  <summary>Quick guide</summary>
  <ol>
    <li>Open the <strong>layerling</strong> tab and create or open a design. The start page lists your designs.</li>
    <li>Choose Export → STL → <strong>Send to OrcaSlicer</strong>. Open Prepare to see it on the plate.</li>
    <li>To change it, edit in the layerling tab and send it again with the same name. In Prepare, right-click the object → More → <strong>Reload from disk</strong>. Its position and settings stay.</li>
    <li>To edit a plate object in layerling, pick it here and click <strong>Send</strong>. If a file is saved, click <strong>Copy full path</strong>. In the layerling tab, go to Import → click to choose → Ctrl+L → Ctrl+V → Enter. If it was sent directly, open the tab and confirm.</li>
  </ol>
  <button class="link" type="button" data-url-key="guide">Full layerling guide</button>
</details>
</main>
<footer>
  <p><button class="link" type="button" data-url-key="site">layerling.com</button> ·
    <button class="link" type="button" data-url-key="github">GitHub</button> ·
    <button class="link" type="button" data-url-key="guide">Guide</button></p>
  <p>Support layerling: <button class="link" type="button" data-url-key="sponsors">GitHub Sponsors</button> ·
    <button class="link" type="button" data-url-key="kofi">Ko-fi</button></p>
  <p>This plugin is unofficial and not made by the layerling authors.</p>
  <div id="link-fallback" hidden>
    <p role="status">Couldn’t open the browser. Copy the link to open it manually.</p>
    <input id="link-url" class="path-field" type="text" readonly aria-label="Link URL">
    <button id="copylink" type="button">Copy link</button>
  </div>
</footer>
<script>
  const $ = id => document.getElementById(id);
  const refresh = () => orca.postMessage({type: "refresh"});
  let refreshTimer, recentSnapshot;
  $("refresh").onclick = refresh;
  $("export").onclick = () => orca.postMessage({type: "export", id: $("target").value});
  async function copyFullPath(field, clipboard, copySelection) {
    const path = field.value;
    try {
      await clipboard.writeText(path);
      return true;
    } catch {
      if (field.value !== path) return false;
      field.hidden = false;
      field.focus();
      field.select();
      try { return copySelection(); } catch { return false; }
    }
  }

  function bindCopy(button, field, label = "Copy full path") {
    let timer;
    button.onclick = async () => {
      clearTimeout(timer);
      const path = field.value;
      const copied = await copyFullPath(field, navigator.clipboard, () => document.execCommand("copy"));
      if (field.value !== path) return;
      button.textContent = copied ? "Copied ✓" : "Press Ctrl+C";
      if (copied) timer = setTimeout(() => { button.textContent = label; }, 2000);
    };
  }

  function renderRecent(files) {
    const snapshot = JSON.stringify(files);
    if (snapshot === recentSnapshot) return;
    recentSnapshot = snapshot;
    const list = $("recentfiles");
    list.replaceChildren();
    $("recent").hidden = !files.length;
    for (const file of files) {
      const item = document.createElement("li");
      const row = document.createElement("div");
      row.className = "recent-row";
      const name = document.createElement("span");
      name.textContent = file.name;
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = "Copy full path";
      const field = document.createElement("input");
      field.type = "text";
      field.className = "path-field";
      field.readOnly = true;
      field.hidden = true;
      field.value = file.path;
      field.setAttribute("aria-label", "Full path for " + file.name);
      bindCopy(button, field);
      row.append(name, button);
      item.append(row, field);
      list.append(item);
    }
  }

  const change = settings => orca.postMessage({type: "settings", ...settings});
  $("source").onchange = () => { $("localurl").hidden = $("source").value !== "local"; change({source: $("source").value}); };
  $("localurl").onchange = () => { if ($("localurl").reportValidity()) change({local_url: $("localurl").value.trim()}); };
  $("auto").onchange = () => change({auto: $("auto").checked});
  function renderSettings(settings) {
    $("settings").hidden = !settings;
    if (!settings) return;
    $("source").value = settings.source;
    if (document.activeElement !== $("localurl")) $("localurl").value = settings.local_url;
    $("localurl").hidden = settings.source !== "local";
    $("auto").checked = settings.auto;
    $("autolabel").hidden = !settings.canSend;
  }

  const guide = $("quick-guide");
  try { guide.open = localStorage.getItem("layerling.quickGuideOpen") === "true"; } catch {}
  guide.ontoggle = () => {
    try { localStorage.setItem("layerling.quickGuideOpen", String(guide.open)); } catch {}
  };
  document.querySelectorAll("[data-url-key]").forEach(button => {
    button.onclick = () => {
      $("link-fallback").hidden = true;
      orca.postMessage({action: "open_url", key: button.dataset.urlKey});
    };
  });
  bindCopy($("copylink"), $("link-url"), "Copy link");
  bindCopy($("copypath"), $("savedpath"));
  $("dismiss").onclick = () => { $("saved").hidden = true; };
  orca.onMessage(message => {
    if (message.type === "changed") {
      clearTimeout(refreshTimer);
      refreshTimer = setTimeout(refresh, 250);
    } else if (message.type === "link-fallback") {
      $("link-url").value = message.url;
      $("copylink").textContent = "Copy link";
      $("link-fallback").hidden = false;
    } else if (message.type === "saved") {
      $("status").textContent = "";
      $("savedname").textContent = message.name;
      $("savedpath").value = message.path;
      $("copypath").textContent = "Copy full path";
      $("saved").hidden = false;
      renderRecent(message.recent);
    } else if (message.type === "status" || message.type === "offered") {
      $("status").textContent = message.message;
      if (message.type === "offered") $("saved").hidden = true;
    } else if (message.type === "state") {
      renderSettings(message.settings);
      renderRecent(message.recent);
      const designs = $("designs");
      designs.replaceChildren();
      $("empty").textContent = message.designs.length ? "" : "No layerling designs on the plate.";
      for (const design of message.designs) {
        const row = document.createElement("li");
        row.textContent = design.name;
        if (design.changed) {
          const changed = document.createElement("span");
          changed.className = "changed";
          changed.textContent = " · changed in layerling";
          row.append(changed);
        }
        const hint = document.createElement("p");
        hint.textContent = "To change it: open the layerling tab (your design is on its start page), edit, Export → Send to OrcaSlicer, then here right-click it → More → Reload from disk";
        row.append(hint);
        designs.append(row);
      }
      const target = $("target");
      const previous = target.value;
      target.replaceChildren(new Option("Whole plate", ""));
      for (const object of message.objects) {
        target.add(new Option(object.name, object.id));
      }
      if ([...target.options].some(option => option.value === previous)) target.value = previous;
    }
  });
  refresh();
</script>
</html>
"""

PLATE_EVENTS = {
    "NewProject", "ProjectOpened", "ProjectClosed",
    "ObjectAdded", "ObjectDeleted", "ObjectRenamed", "ObjectChanged",
    "PlateSelected", "PlateDeleted",
}


def object_stl_meshes(obj):
    """Yield transformed vertices and triangle indices for each printable part."""
    import numpy as np

    instances = [np.asarray(instance.matrix()) for instance in obj.instances()]
    for volume in obj.volumes():
        if not volume.is_model_part():
            continue
        mesh = volume.mesh()
        count = mesh.triangle_count()
        if not count:
            continue
        try:
            vertices = mesh.vertices()
            triangles = mesh.triangles()
        except (AttributeError, ImportError):
            vertices = np.asarray([mesh.vertex(i) for i in range(mesh.vertex_count())])
            triangles = np.asarray([mesh.triangle(i) for i in range(count)])
        local = np.asarray(volume.matrix())
        for instance in instances:
            world = instance @ local
            linear = world[:3, :3]
            # Mirroring reverses orientation. Preserve outward winding.
            faces = triangles[:, [0, 2, 1]] if np.linalg.det(linear) < 0 else triangles
            yield vertices @ linear.T + world[:3, 3], faces


def write_binary_stl(path, meshes):
    import numpy as np

    record = np.dtype([("normal", "<f4", 3), ("vertices", "<f4", (3, 3)), ("attribute", "<u2")])
    with path.open("wb") as dst:
        dst.write(b"layerling".ljust(80, b"\0"))
        dst.write(struct.pack("<I", sum(len(faces) for _, faces in meshes)))
        for vertices, faces in meshes:
            # Limit temporary triangle and normal arrays for large meshes.
            for start in range(0, len(faces), 65536):
                points = vertices[faces[start:start + 65536]].astype(np.float64, copy=False)
                normals = np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0])
                lengths = np.linalg.norm(normals, axis=1, keepdims=True)
                np.divide(normals, lengths, out=normals, where=lengths != 0)
                data = np.zeros(len(points), dtype=record)
                data["normal"] = normals
                data["vertices"] = points
                dst.write(data.tobytes())


def copy_panel_download(source: Path, downloads: Path) -> Path:
    if not downloads.is_dir():
        downloads.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as src, _panel_downloads_lock:
        number = 1
        while True:
            # No spaces, so the path survives being typed or pasted: "-2", "-3".
            name = source.name if number == 1 else f"{source.stem}-{number}{source.suffix}"
            target = downloads / name
            try:
                dst = target.open("xb")
            except FileExistsError:
                number += 1
                continue
            try:
                with dst:
                    # Use ordinary file opens so Orca audits the declared paths.
                    shutil.copyfileobj(src, dst)
                _panel_downloads[target] = target.stat().st_mtime
            except OSError:
                target.unlink(missing_ok=True)
                raise
            return target


def saved_for_layerling_message(path) -> dict:
    # Always the absolute path, shown and copied as is: the file window's
    # Ctrl+L opens nothing else (no "~").
    path = Path(os.path.abspath(path))
    return {"type": "saved_for_layerling", "path": str(path), "name": path.name, "steps": IMPORT_STEPS}


def recent_panel_paths(entries) -> list[str]:
    """Keep the five newest distinct absolute paths that still exist."""
    paths = []
    if isinstance(entries, list):
        for entry in entries:
            if not isinstance(entry, str) or entry in paths:
                continue
            path = Path(entry)
            try:
                if path.is_absolute() and path.is_file():
                    paths.append(entry)
            except OSError:
                continue
            if len(paths) == 5:
                break
    return paths


def announce_saved_for_layerling(path) -> bool:
    """Tell the tab page where a file for layerling's Import was saved.

    The panel and the page are separate capabilities; the page that last
    said "ready" is in _editor_state. Without one (or if posting fails) the
    message waits in _pending_saved for the page's next "ready".
    """
    message = saved_for_layerling_message(path)
    page = _editor_state[0]
    if page is not None:
        try:
            if page.post_message(message) is not False:
                _pending_saved.clear()
                return True
        except Exception:
            pass
    _pending_saved[:] = [message]
    return False


def offer_to_editor(path: Path) -> bool:
    page, connected, offers = _editor_state
    media_type = OFFER_MEDIA_TYPES.get(path.suffix.lower())
    if page is None or not connected or not offers or media_type is None:
        return False
    file_name = path.name
    if len(file_name) > 120 or re.search(r'[/\\\x00-\x1f\x7f]', file_name):
        return False
    try:
        with path.open("rb") as source:
            size = os.fstat(source.fileno()).st_size
            if not 0 < size <= MAX_OFFER_BYTES:
                return False
            payload = source.read(size + 1)
        if len(payload) != size:
            return False
        message = {
            "type": "offer", "fileName": file_name, "mediaType": media_type,
            "base64": base64.b64encode(payload).decode("ascii"),
        }
        return page.post_message(message) is not False
    except (OSError, RuntimeError):
        return False


def panel_object_id(obj) -> str:
    value = obj.id
    return str(value() if callable(value) else value)


def panel_object_filename(name: str) -> str:
    """The name a file for layerling gets: lower case, no spaces ("testcube.stl")."""
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", name).strip(" .")
    stem = re.sub(r"\s+", "-", stem.lower())
    # Use a portable name even for Windows devices and long UTF-8 names.
    if re.match(r'(?i)^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)', stem):
        stem = "_" + stem
    return (stem[:50].rstrip(" .-") or "object") + ".stl"


if orca is not None:
    class LayerlingPanel(orca.script.ScriptPluginCapabilityBase):
        def __init__(self):
            super().__init__()
            self._panel = None
            self._first_mtimes = {}

        def get_name(self):
            return "Show layerling panel"

        def on_load(self):
            try:
                self._open_panel()
            except Exception as exc:
                print(f"[layerling] could not open panel: {exc}", file=sys.stderr)

        def execute(self):
            if self._panel is not None:
                return orca.ExecutionResult.skipped("The layerling panel is already open.")
            self._open_panel()
            return orca.ExecutionResult.success("layerling panel opened.")

        def _open_panel(self):
            if self._panel is None:
                self._storage = storage_dir()
                self._panel = orca.host.ui.create_dock_panel(
                    html=PANEL_HTML, title="layerling", width=300, height=420, dock="right",
                    on_message=self.on_message, on_close=self.on_close,
                )

        def on_close(self, *_):
            self._panel = None

        def on_lifecycle_event(self, event, ctx):
            name = str(getattr(event, "name", event)).split(".")[-1]
            if name in {"NewProject", "ProjectOpened", "ProjectClosed"}:
                self._first_mtimes.clear()
            if self._panel is not None and name in PLATE_EVENTS:
                # Let the WebView request fresh state after the model update settles.
                self._panel.post({"type": "changed"})

        def _recent_files(self, saved_path=None):
            try:
                config = json.loads(self.get_config() or "{}")
            except (TypeError, ValueError, RuntimeError):
                config = {}
            if not isinstance(config, dict):
                config = {}

            stored = config.get("recent_files", [])
            paths = recent_panel_paths(stored)
            if saved_path is not None:
                paths = recent_panel_paths([saved_path, *paths])
            if paths != stored:
                config["recent_files"] = paths
                try:
                    if self.save_config(json.dumps(config)) is False:
                        print("[layerling] Could not save recent files", file=sys.stderr)
                except Exception as exc:
                    print(f"[layerling] Could not save recent files: {exc}", file=sys.stderr)
            return [{"name": Path(path).name, "path": path} for path in paths]

        def _refresh(self, objects, designs, targets):
            rows = []
            seen = {}
            for design in designs:
                key = (panel_object_id(objects[design["object_index"]]), str(design["file"]))
                mtime = design["mtime"]
                first = self._first_mtimes.get(key, mtime)
                if first is None:
                    first = mtime
                seen[key] = first
                rows.append({"name": design["name"],
                             "changed": mtime is not None and first is not None and mtime > first})
            self._first_mtimes = seen
            self._panel.post({
                "type": "state",
                "designs": rows,
                "recent": self._recent_files(),
                "settings": _tab.settings() if _tab is not None else None,
                "objects": [{"id": key, "name": obj.name or "Object"} for key, obj in targets.items()],
            })

        def _export(self, obj):
            outbox = self._storage / "outbox"
            if not outbox.is_dir():
                outbox.mkdir(exist_ok=True)
            if obj is None:
                path = outbox / WHOLE_PLATE_FILE
                orca.host.plater().export_3mf_copy(str(path))
            else:
                path = outbox / panel_object_filename(obj.name)
                meshes = list(object_stl_meshes(obj))
                if not meshes:
                    raise ValueError("This object has no model parts to export.")
                write_binary_stl(path, meshes)
            if offer_to_editor(path):
                return {"type": "offered", "message": "Sent to the layerling tab — open it and confirm"}
            download = copy_panel_download(path, downloads_dir())
            announce_saved_for_layerling(download)
            saved = saved_for_layerling_message(download)
            return {"type": "saved", "name": saved["name"], "path": saved["path"],
                    "recent": self._recent_files(saved["path"])}

        def _open_link(self, key):
            if not isinstance(key, str) or key not in PANEL_LINKS:
                return
            panel = self._panel

            def launch():
                fallback = open_panel_url(key)
                if fallback:
                    panel.post(fallback)

            if browser_command(PANEL_LINKS[key]):
                try:
                    threading.Thread(target=launch, daemon=True).start()
                except (OSError, RuntimeError):
                    panel.post({"type": "link-fallback", "url": PANEL_LINKS[key]})
            else:
                launch()

        def on_message(self, data):
            if self._panel is None:
                return
            try:
                if isinstance(data, str):
                    data = json.loads(data)
                if not isinstance(data, dict):
                    return
                if data.get("action") == "open_url":
                    self._open_link(data.get("key"))
                    return
                if data.get("type") == "settings":
                    if _tab is not None:
                        _tab.change_settings(data)
                    return
                if data.get("type") not in ("refresh", "export"):
                    return
                model = orca.host.model()
                objects = model.objects()
                designs = layerling_objects(model, self._storage)
                from_layerling = {design["object_index"] for design in designs}
                targets = {panel_object_id(obj): obj for index, obj in enumerate(objects)
                           if index not in from_layerling}
                if data["type"] == "refresh":
                    self._refresh(objects, designs, targets)
                else:
                    key = data.get("id")
                    if not isinstance(key, str) or (key and key not in targets):
                        raise ValueError("That object is no longer available. Refresh the list and try again.")
                    self._panel.post(self._export(targets.get(key)))
            except Exception as exc:
                self._panel.post({"type": "status", "message": str(exc)})


if orca is not None:
    @orca.plugin
    class LayerlingPlugin(orca.base):
        def register_capabilities(self):
            # Declared once while loading: audited calls from worker threads are
            # denied unless declared here. storage_dir() is resolved here too,
            # so the paths declared are the paths written later.
            try:
                orca.request_permissions(**permissions())
            except Exception as exc:
                print(f"[layerling] permission declaration failed: {exc}", file=sys.stderr)
            if CAN_SEND:
                ensure_designs_dir(storage_dir())
                write_send_script()
            orca.register_capability(LayerlingPage)
            orca.register_capability(LayerlingPanel)
