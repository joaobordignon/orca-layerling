# orca-layerling

layerling tab for OrcaSlicer 2.5 on Linux, version 1.0.0. The tab frames the
layerling editor next to Prepare / Preview / Device and lets you send an export
straight onto the plate.

## What it is

orca-layerling is an OrcaSlicer Python plugin that runs the layerling editor in
a plugin tab. The default source is layerling.com
(`https://layerling.com/?editor=1&new=1`). A second source, "Local layerling",
points at a URL you set in the plugin config (default
`http://127.0.0.1:47317/?editor=1&new=1`, the Omarchy app); a URL you set is
used exactly as you wrote it. `&new=1` asks layerling to open a new, untitled,
saved design (proposed upstream; a layerling without it ignores the parameter
and opens an editor that does not keep the design). Once the editor and the tab complete the protocol v1
handshake, **Export → Send to OrcaSlicer** in layerling transfers the exported
STL or 3MF directly to the running OrcaSlicer, which places it on the plate. If
layerling.com does not answer the handshake, the Downloads fallback can pick up
new exports instead (see Privacy).

## Install

**From Orca Cloud** (once published): in OrcaSlicer open the plugin browser,
find **layerling**, subscribe and activate it, then approve its permissions.
The listing link will be added here after the first release.

If you installed a copy by hand before, remove
`~/.config/OrcaSlicer/orca_plugins/layerling-tab` first, or two layerling tabs
load.

**By hand:** `./install.sh` builds the plugin and copies it into
`~/.config/OrcaSlicer/orca_plugins/layerling-tab/`; restart OrcaSlicer and
approve the permissions on first load.

Publishing the plugin is described in [PUBLISHING.md](PUBLISHING.md).

## How to use

Each time the tab loads the editor — opening the tab, the ⟳ reload button, or
switching source — layerling starts a new design. Once layerling supports
`&new=1`, your earlier designs are saved and listed on its start page; until
then, export or save before reloading. (The tab cannot reopen the last
design itself: the editor's address is on another origin, so the plugin cannot
read it.)

Open the layerling tab, design in the editor, open **Export**, choose the
filename, format, and selection, then click **Send to OrcaSlicer**. STL is the
default; 3MF is also accepted (up to 300 MiB). The model lands on the plate in
Prepare. With the Downloads fallback active, exports you save to Downloads are
picked up automatically.

## Linux only for now

The first release is Linux only. On other systems the tab shows a notice, the
editor stays usable, and you can transfer files by hand via Downloads. Windows
and macOS support are tracked as GitHub issues, not shipped until tested.

## Permissions

OrcaSlicer asks once for:

- **read and write in the plugin's own data folder:** the tab icon, the staged
  file and the small helper script that hands it to Orca;
- **read your Downloads folder** (and `~/.config/user-dirs.dirs` to find it):
  only for the optional "exports too" fallback;
- **run fixed commands:** `find` to list Downloads, the helper script that
  sends the staged file to the running OrcaSlicer over D-Bus, and
  `/usr/bin/layerling` if that app is installed;
- **one background thread** for the Downloads watcher.

The editor page itself loads in the tab like any web page; the plugin asks for
no network permission.

## Privacy

Nothing leaves the editor without your click. Files are transferred only when
you trigger the export, staged locally, and handed to the locally running
OrcaSlicer over D-Bus. The tab shows layerling.com, or the local layerling
server you chose. The Downloads fallback ("exports too") is off by default and
only catches new exports that land in Downloads while the tab is open — never
older files.

## Development

Build:

```sh
python3 tools/build.py        # writes dist/layerling_linux.py (version from the metadata block in layerling_tab.py)
python3 tools/build.py --out FILE
python3 tools/build.py --print-version
```

Tests:

```sh
python3 -m unittest discover -s tests
node --test tests/host.test.js
```

Run the same tests against the built file:

```sh
LAYERLING_PLUGIN=dist/layerling_linux.py python3 -m unittest discover -s tests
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
