# /// script
# requires-python = ">=3.12"
# dependencies = []
#
# [tool.orcaslicer.plugin]
# name = "layerling"
# description = "layerling CAD as a tab in OrcaSlicer: send exports from the editor to the plate."
# author = "john"
# version = "0.3.0"
# ///
"""Embed the layerling editor and import protocol v1 exports over D-Bus.

The Downloads watcher also supports editors without the protocol.
"""

import base64
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

try:
    import orca
except ImportError:  # imported outside OrcaSlicer (syntax check, tests)
    orca = None


SOURCES = {
    # ?editor=1 opens the design editor straight away instead of the start page.
    "home": "http://127.0.0.1:47317/?editor=1",
    "web": "https://layerling.com/?editor=1",
}
DEFAULT_SOURCE = "home"
LAYERLING_APP = "/usr/bin/layerling"
MODEL_EXTS = (".stl", ".3mf", ".step", ".stp")
SEND_FORMATS = ("stl", "3mf")
MAX_MODEL_BYTES = 300 * 1024 * 1024
POLL_SECONDS = 2.0

TAB_ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32">
<rect width="32" height="32" rx="7" fill="#1f2329"/>
<path d="M7 22h18M9 18h14M11 14h10M13 10h6" stroke="#ff9f1c" stroke-width="2.4" stroke-linecap="round"/>
</svg>"""


# ------------------------------------------------------------------
# Paths
# ------------------------------------------------------------------

HERE = Path(__file__).resolve().parent


def downloads_dir() -> Path:
    """XDG download folder, read from user-dirs.dirs (no subprocess needed)."""
    home = Path.home()
    cfg = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "user-dirs.dirs"
    try:
        for line in cfg.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("XDG_DOWNLOAD_DIR="):
                value = line.split("=", 1)[1].strip().strip('"')
                return Path(value.replace("$HOME", str(home)))
    except OSError:
        pass
    return home / "Downloads"


def storage_dir() -> Path:
    # The plugin's own folder, inside OrcaSlicer's: the same path while loading
    # (when orca.host.plugin.storage() is not allowed) and later. It already
    # exists, which matters: Orca's audit denies os.mkdir from worker threads
    # and never saves a grant for it.
    return HERE


def staging_path(storage: Path, ext: str) -> Path:
    # One fixed file per extension, so the hand-off command is the same string
    # every time and can be declared to Orca's permission audit up front.
    return storage / f"layerling_export{ext}"


def list_command(folder: Path) -> list[str]:
    # Orca's audit blocks os.scandir on Downloads even with an fs_read grant
    # (and does not prompt), so the listing runs as one fixed, declarable
    # command instead. NUL-separated so any file name survives.
    return ["/usr/bin/find", str(folder), "-maxdepth", "1", "-type", "f", "-printf", "%T@\\t%s\\t%p\\0"]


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
        if Path(path).suffix.lower() in MODEL_EXTS and mtime > best_time:
            best, best_time = Path(path), mtime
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


def validate_file_payload(data: dict) -> tuple[str, str, bytes]:
    """Validate an export from the page before it reaches the staging file."""
    name = data.get("fileName")
    if not isinstance(name, str) or not isinstance(data.get("mediaType"), str):
        raise ValueError("invalid file metadata")
    basename = name.replace("\\", "/").rsplit("/", 1)[-1]
    _, dot, extension = basename.rpartition(".")
    ext = dot + extension.lower()
    if not dot or extension.lower() not in SEND_FORMATS:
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

    stem = re.sub(r"[\x00-\x1f\x7f-\x9f/\\]+", "_", name[:-len(ext)]).strip(" .")
    return (stem or "layerling")[:120 - len(ext)] + ext, ext, payload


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
# which then opens a second window. The bus name ends in a hash that can
# change between Orca builds, so it is looked up at send time; that keeps the
# command itself fixed, which is what Orca's permission grant needs.
SEND_SCRIPT = r"""#!/bin/sh
# Written by the layerling OrcaSlicer plugin. Usage: send_to_orca.sh FILE ORCA_EXE
f=$1; exe=$2
names=$(busctl --user list --no-legend 2>/dev/null | awk '$1 ~ /^com[.]orcaslicer[.]OrcaSlicer[.]InstanceCheck[.]/ {print $1, $2}')
name=$(printf '%s\n' "$names" | awk -v pid="$PPID" '$2 == pid {print $1; exit}')
[ -n "$name" ] || name=$(printf '%s\n' "$names" | awk 'NF {print $1; exit}')
[ -n "$name" ] || { echo "OrcaSlicer is not listening on D-Bus" >&2; exit 3; }
esc() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'; }
exec dbus-send --session --type=method_call --dest="$name" "/$(printf '%s' "$name" | tr . /)" \
  "$name.AnotherInstance" "string:\"$(esc "$exe")\";\"$(esc "$f")\""
"""

SEND_SCRIPT_PATH = HERE / "send_to_orca.sh"


def write_send_script() -> None:
    try:
        if not SEND_SCRIPT_PATH.is_file() or SEND_SCRIPT_PATH.read_text(encoding="utf-8") != SEND_SCRIPT:
            with open(SEND_SCRIPT_PATH, "w", encoding="utf-8") as out:
                out.write(SEND_SCRIPT)
    except OSError as exc:
        print(f"[layerling] could not write {SEND_SCRIPT_PATH}: {exc}", file=sys.stderr)


def send_command(model_path: Path) -> list[str]:
    return ["/bin/sh", str(SEND_SCRIPT_PATH), str(model_path), orca_executable()]


def start_layerling_command() -> list[str]:
    return [LAYERLING_APP]


def hand_to_orca(model_path: Path) -> tuple[bool, str]:
    try:
        proc = subprocess.run(send_command(model_path), capture_output=True, text=True, timeout=15)
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()[:300]
    return True, "D-Bus"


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
  button, select { font: inherit; padding: 4px 12px; border-radius: 6px; border: 1px solid #4a505a; background: #2b3038; color: var(--fg); cursor: pointer; }
  button.primary { background: var(--accent); border-color: var(--accent); color: #1a1a1a; font-weight: 600; }
  button:disabled { opacity: .5; cursor: default; }
  label { display: flex; align-items: center; gap: 4px; color: var(--muted); }
  #info { color: var(--muted); min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; }
  #status { white-space: nowrap; }
  #status.ok { color: var(--ok); } #status.bad { color: var(--bad); }
  .stage { flex: 1; position: relative; min-height: 0; }
  iframe { position: absolute; inset: 0; width: 100%; height: 100%; border: 0; background: #fff; }
  #down { position: absolute; inset: 0; display: none; flex-direction: column; align-items: center; justify-content: center; gap: 12px; text-align: center; padding: 16px; }
  #down p { margin: 0; max-width: 46ch; color: var(--muted); }
  #log { flex: none; max-height: 7em; overflow: auto; margin: 0; padding: 4px 10px; font: 11px/1.4 ui-monospace, monospace; color: var(--muted); border-top: 1px solid #343942; display: none; }
</style>
</head>
<body>
  <div class="bar">
    <b>layerling</b>
    <span id="info" title="STL is the default. A 3MF can open as a project and replace the plate.">Connecting…</span>
    <span id="status"></span>
    <select id="source" title="Which layerling to show">
      <option value="home">Home layerling</option>
      <option value="web">layerling.com</option>
    </select>
    <label title="Exports that land in Downloads go onto the plate (for a layerling without Send to OrcaSlicer)"><input type="checkbox" id="auto" checked> exports too</label>
    <button id="reload" title="Reload layerling">⟳</button>
    <button id="logbtn" title="Show log">log</button>
  </div>
  <div class="stage">
    <iframe id="app" allow="clipboard-read; clipboard-write; fullscreen"
            sandbox="allow-scripts allow-same-origin allow-downloads allow-forms allow-popups allow-modals"></iframe>
    <div id="down">
      <h3 style="margin:0">Home layerling isn't running</h3>
      <p>The tab shows the layerling app's server at 127.0.0.1:47317, which runs while the app is open.</p>
      <button class="primary" id="start">Start layerling</button>
      <p id="downnote"></p>
    </div>
  </div>
  <pre id="log"></pre>
<script>__HOST_MODULE__</script>
<script>
const SOURCES = __SOURCES__;
const $ = (id) => document.getElementById(id);
const log = (msg) => { const t = new Date().toLocaleTimeString(); $('log').textContent += `[${t}] ${msg}\n`; $('log').scrollTop = 1e9; };
const hasOrca = typeof orca !== 'undefined' && orca && typeof orca.postMessage === 'function';
const post = (m) => { if (hasOrca) orca.postMessage(m); else log('no orca bridge: ' + JSON.stringify(m).slice(0, 200)); };
const status = (text, cls) => { $('status').textContent = text; $('status').className = cls || ''; };
const info = (text) => { $('info').textContent = text; };
let source = 'home', waitTimer = null, loadSequence = 0;

const iframe = $('app');
const host = createLayerlingHost({
  window, iframe, name: 'OrcaSlicer', accepts: __SEND_FORMATS__, maxBytes: __MAX_MODEL_BYTES__,
  onReady() {
    info('Connected — use Export → Send to OrcaSlicer');
    log('layerling answered the handshake');
  },
  onFile({ fileName, mediaType, size, data }) {
    if (!hasOrca) return;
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

async function reachable(url) {
  // An opaque no-cors answer still proves the server is up; a refused connection rejects.
  try { await fetch(url, { mode: 'no-cors', cache: 'no-store' }); return true; } catch { return false; }
}

async function load(next) {
  const sequence = ++loadSequence;
  source = next;
  host.reset();
  clearTimeout(waitTimer);
  $('source').value = source;
  const url = SOURCES[source];
  const available = source !== 'home' || await reachable(url);
  if (sequence !== loadSequence) return;
  if (!available) {
    $('down').style.display = 'flex'; iframe.style.visibility = 'hidden';
    info('Home layerling is not running');
    waitTimer = setTimeout(() => load(next), 3000);
    return;
  }
  $('down').style.display = 'none'; iframe.style.visibility = 'visible';
  info('Waiting for the editor handshake… Downloads fallback is available.');
  iframe.src = url;
  log('loading ' + url);
}

$('source').onchange = () => { post({ action: 'source', value: $('source').value }); load($('source').value); };
$('auto').onchange = () => post({ action: 'auto', value: $('auto').checked });
$('reload').onclick = () => load(source);
$('start').onclick = () => { $('downnote').textContent = 'Starting… the layerling window opens too; you can leave it in the background.'; post({ action: 'start_layerling' }); };
$('logbtn').onclick = () => { const l = $('log'); l.style.display = l.style.display === 'block' ? 'none' : 'block'; };
window.addEventListener('error', (e) => log('page error: ' + e.message));

if (hasOrca) {
  orca.onMessage((msg) => {
    switch (msg.type) {
      case 'init':
        log(`plugin ready; exports watched in ${msg.downloads}`);
        $('auto').checked = !!msg.auto;
        load(SOURCES[msg.source] ? msg.source : 'home');
        break;
      case 'new_export':
        log(`new export in Downloads: ${msg.file.name}`);
        break;
      case 'sent':
        status(msg.ok ? `On the plate ✓` : 'Not sent', msg.ok ? 'ok' : 'bad');
        log(msg.ok ? `${msg.name} sent to the plate (${msg.via})` : `send failed: ${msg.error}`);
        if (!msg.ok) $('log').style.display = 'block';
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
  post({ action: 'ready' });
} else {
  info('orca bridge missing — not running inside OrcaSlicer');
  $('log').style.display = 'block';
  load('home');
}
</script>
</body>
</html>
"""


def page_html() -> str:
    return (PAGE_HTML.replace("__SOURCES__", json.dumps(SOURCES))
            .replace("__SEND_FORMATS__", json.dumps(SEND_FORMATS))
            .replace("__MAX_MODEL_BYTES__", str(MAX_MODEL_BYTES))
            .replace("__HOST_MODULE__", (HERE / "layerling_host.js").read_text(encoding="utf-8")))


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

        def get_ui(self):
            return page_html()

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
            if getattr(self, "_watcher", None) is not None:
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
                if not again or again["size"] != info["size"]:
                    continue
                self._seen = again["mtime"]
                self.post_message({"type": "new_export", "file": again})
                if self._cfg().get("auto", True):
                    self._send_file(Path(again["path"]))

        def __del__(self):
            stop = getattr(self, "_stop", None)
            if stop is not None:
                stop.set()

        # -- sending ----------------------------------------------------
        def _deliver(self, name: str, ext: str, write) -> None:
            with self._delivery_lock:
                try:
                    target = staging_path(self._storage, ext)
                    with open(target, "wb") as dst:
                        write(dst)
                except Exception as exc:
                    self.post_message({"type": "sent", "ok": False, "error": f"could not stage {name}: {exc}"})
                    return
                ok, via = hand_to_orca(target)
            self.post_message({"type": "sent", "ok": ok, "name": name,
                               "via": via if ok else "", "error": "" if ok else via})

        def _send_file(self, source: Path):
            ext = source.suffix.lower()
            ext = ".step" if ext == ".stp" else ext
            if ext not in MODEL_EXTS:
                return

            def copy(dst):
                # Plain open(): shutil.copyfile is its own audit event, denied on worker threads.
                with open(source, "rb") as src:
                    while chunk := src.read(1 << 20):
                        dst.write(chunk)
            self._deliver(source.name, ext, copy)

        def _send_export(self, data: dict):
            try:
                name, ext, payload = validate_file_payload(data)
            except ValueError as exc:
                self.post_message({"type": "sent", "ok": False, "error": str(exc)})
                return
            self._deliver(name, ext, lambda dst: dst.write(payload))

        def _start_layerling(self):
            try:
                subprocess.Popen(start_layerling_command(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
                self.post_message({"type": "started", "ok": True})
            except Exception as exc:
                self.post_message({"type": "started", "ok": False, "error": f"{type(exc).__name__}: {exc}"})

        def on_message(self, data):
            if not isinstance(data, dict):
                return
            action = data.get("action")
            try:
                if action == "ready":
                    self._start_watcher()
                    cfg = self._cfg()
                    self.post_message({
                        "type": "init",
                        "downloads": str(self._downloads),
                        "auto": bool(cfg.get("auto", True)),
                        "source": cfg.get("source", DEFAULT_SOURCE),
                    })
                elif action == "auto":
                    self._set_cfg(auto=bool(data.get("value")))
                elif action == "source":
                    if data.get("value") in SOURCES:
                        self._set_cfg(source=data["value"])
                elif action == "file":
                    self._start_watcher()
                    # Off the UI thread: decoding and writing a big model must not freeze Orca.
                    threading.Thread(target=self._send_export, args=(data,), daemon=True).start()
                elif action == "start_layerling":
                    self._start_layerling()
            except Exception as exc:
                self.post_message({"type": "error", "message": f"{type(exc).__name__}: {exc}"})

    @orca.plugin
    class LayerlingPlugin(orca.base):
        def register_capabilities(self):
            # Declared once while loading: audited calls from worker threads are
            # denied unless declared here.
            write_send_script()
            try:
                storage = storage_dir()
                downloads = downloads_dir()
                staged = [staging_path(storage, ext) for ext in (".stl", ".3mf", ".step")]
                process = [repr(list_command(downloads)), repr(start_layerling_command())]
                process += [repr(send_command(path)) for path in staged]
                orca.request_permissions(
                    threading=True,
                    fs_read=[str(HERE / "layerling_host.js"), str(downloads), str(downloads / "*"),
                             str(Path.home() / ".config" / "user-dirs.dirs")],
                    fs_readwrite=[str(storage), str(storage / "*")],
                    process=process,
                )
            except Exception as exc:
                print(f"[layerling] permission declaration failed: {exc}", file=sys.stderr)
            orca.register_capability(LayerlingPage)
