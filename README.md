# orca-layerling

Layerling tab for OrcaSlicer 2.5 on Linux, version 1.0.0. The tab frames the
Layerling editor next to Prepare / Preview / Device and lets you send an export
straight onto the plate.

## What it is

orca-layerling is an OrcaSlicer Python plugin that runs the Layerling editor
(`https://layerling.com/?editor=1`) in a plugin tab. Once the editor and the tab
complete the protocol v1 handshake, **Export → Send to OrcaSlicer** in layerling
transfers the exported STL or 3MF directly to the running OrcaSlicer, which
places it on the plate. If layerling.com does not answer the handshake, new STL,
3MF, STEP, or STP files in your Downloads folder are handed to OrcaSlicer
instead while the tab is open.

## Install

From Orca Cloud: open OrcaSlicer → Plugins → Shared → +, upload
`layerling_linux.py` (v1.0.0) with `assets/icon.png`, then paste the listing
text from `docs/orca-cloud-description.md`. Listing link placeholder:
https://cloud.orcaslicer.com/plugins/joaobordignon/orca-layerling

By hand: run `./install.sh` and restart OrcaSlicer. The script copies the Python
plugin into `~/.config/OrcaSlicer/orca_plugins/layerling-tab/`. Approve the
plugin's permissions in OrcaSlicer on first load.

## How to use

Open the Layerling tab, design in the editor, open **Export**, choose the
filename, format, and selection, then click **Send to OrcaSlicer**. STL is the
default; 3MF is also accepted (up to 300 MiB). The model lands on the plate in
Prepare. With the Downloads fallback active, exports you save to Downloads are
picked up automatically.

## Linux only for now

The first release is Linux only. On other systems the tab shows a notice, the
editor stays usable, and you can transfer files by hand via Downloads. Windows
and macOS support are tracked as GitHub issues, not shipped until tested.

## Permissions

OrcaSlicer asks you to approve: filesystem read/read-write (staging files and
the Downloads fallback), network HTTP (layerling.com), process and threading
(D-Bus handoff to the running OrcaSlicer). Each is required for the
send-to-plate flow and is not used for anything else.

## Privacy

Nothing leaves the editor without your click. Files are transferred only when
you trigger the export, staged locally, and handed to the locally running
OrcaSlicer over D-Bus. The tab only talks to layerling.com, the editor origin
you open yourself.

## Development

Build: `python3 tools/build.py` produces `dist/layerling_linux.py` with
`layerling_host.js` inlined (no file read at runtime); `dist/` is git-ignored.
Version comes from a single source (the metadata block / `VERSION` file).

Tests:

```sh
python -m unittest discover -s tests
node --test tests/host.test.js
```

Tests also run against the built file: import `dist/layerling_linux.py`, check
the page HTML contains the module, and the extracted script parses with
`node --check`.

Manual check: open `tools/host-sim.html` in a browser and load a v1 editor
(the simulator defaults to `http://127.0.0.1:3000/?editor=1`). It displays the
handshake status and lists each received file with its size and a download
link. For an OrcaSlicer smoke test, send an STL from the export window and
check that it appears in Prepare and the tab log reports D-Bus delivery.

## License

MIT. See `LICENSE`. Copyright (c) 2026 joaobordignon.
