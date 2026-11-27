#!/usr/bin/env python3
"""Build the single-file OrcaSlicer plugin.

Orca loads exactly one entry file per plugin, so layerling_host.js is inlined
into layerling_tab.py (HOST_MODULE) and the result is written to
dist/layerling_linux.py, the file uploaded to Orca Cloud.

    python3 tools/build.py                  # build dist/layerling_linux.py
    python3 tools/build.py --out FILE       # build somewhere else
    python3 tools/build.py --print-version  # the plugin version, e.g. 1.0.0

The version has one source: the `version` key of the metadata block at the
top of layerling_tab.py.
"""

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "layerling_tab.py"
HOST_JS = ROOT / "layerling_host.js"
DEFAULT_OUT = ROOT / "dist" / "layerling_linux.py"
MARKER = "HOST_MODULE = None\n"
SEMVER = r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"


def metadata(source: str) -> dict[str, str]:
    """The [tool.orcaslicer.plugin] string keys of the PEP 723 script block."""
    block = re.search(r"^# /// script\n((?:#.*\n)*?)# ///$", source, re.M)
    if not block:
        raise SystemExit("build: no '# /// script' metadata block in layerling_tab.py")
    lines = [line[2:] if line.startswith("# ") else line[1:] for line in block.group(1).splitlines()]
    keys, in_plugin = {}, False
    for line in lines:
        if line.startswith("["):
            in_plugin = line.strip() == "[tool.orcaslicer.plugin]"
        elif in_plugin and (m := re.fullmatch(r'\s*([\w-]+)\s*=\s*"([^"]*)"\s*', line)):
            keys[m.group(1)] = m.group(2)
    return keys


def plugin_version(source: str | None = None) -> str:
    version = metadata(source if source is not None else SOURCE.read_text(encoding="utf-8")).get("version", "")
    if not re.fullmatch(SEMVER, version):
        raise SystemExit(f"build: version {version!r} is not X.Y.Z")
    return version


def build(source: str, host_js: str) -> str:
    meta = metadata(source)
    for key in ("name", "description", "author", "version"):
        if not meta.get(key):
            raise SystemExit(f"build: metadata key {key!r} is missing")
    plugin_version(source)
    if source.count(MARKER) != 1:
        raise SystemExit(f"build: expected exactly one line {MARKER.strip()!r} in layerling_tab.py")
    if "</script" in host_js.lower():
        raise SystemExit("build: layerling_host.js must not contain '</script' (it is inlined in a <script>)")
    # repr() gives a valid Python string literal for any text.
    out = source.replace(MARKER, f"HOST_MODULE = {host_js!r}\n")
    compile(out, "layerling_linux.py", "exec")
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output file (default: dist/layerling_linux.py)")
    parser.add_argument("--print-version", action="store_true", help="print the plugin version and exit")
    args = parser.parse_args(argv)
    if args.print_version:
        print(plugin_version())
        return 0
    out = build(SOURCE.read_text(encoding="utf-8"), HOST_JS.read_text(encoding="utf-8"))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(out, encoding="utf-8")
    print(f"built {args.out} (version {plugin_version(out)}, {len(out.encode())} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
