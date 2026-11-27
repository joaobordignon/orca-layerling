# orca-layerling

Layerling tab for OrcaSlicer 2.5 on Linux, version 0.3.0. The tab can open the
local Layerling app at `http://127.0.0.1:47317` or layerling.com.

## Install

Run `./install.sh` and restart OrcaSlicer. The script copies the Python plugin
and its JavaScript host module into
`~/.config/OrcaSlicer/orca_plugins/layerling-tab/`. Approve the plugin's
permissions in OrcaSlicer on first load. The plugin uses the Downloads folder,
its own staging directory, and D-Bus to hand files to the running OrcaSlicer
window.

## Send an export to OrcaSlicer

Once the tab displays **Connected — use Export → Send to OrcaSlicer**, open
**Export** in Layerling, choose the filename, format, and selection, then click
**Send to OrcaSlicer**. Use STL by default. A 3MF can open as a project and
replace the plate. Both formats are accepted up to 300 MiB. Exports that produce
ZIP files use the normal download option.

For an editor without protocol v1, leave **exports too** enabled and download
the model from the editor. The watcher hands new STL, 3MF, STEP, or STP files
in your configured Downloads folder to OrcaSlicer while the tab is open.
This includes matching downloads from other apps. Clear **exports too** to
disable automatic imports from Downloads.

## Embedding protocol v1

The framed editor sends `layerling:hello`. The host replies with
`layerling:host`, the name `OrcaSlicer`, and `accepts: ["stl", "3mf"]`.
The editor confirms with `layerling:ready`. Clicking the send target in the
export window transfers a `layerling:file` message with `fileName`,
`mediaType`, `size`, and an `ArrayBuffer` in `data`. Each message carries
`version: 1`. The host checks the iframe source, version, extension, and byte
count. The Orca adapter encodes the bytes for the Python bridge, which validates
the payload again and stages the file for D-Bus handoff.

`layerling_host.js` implements the handshake and file validation for embedded
hosts. The Orca-specific bridge lives in `layerling_tab.py`.

## Test

Run these commands from the repository root.

```sh
python -m unittest discover -s tests
node --test tests/host.test.js
```

For a manual protocol check, open `tools/host-sim.html` in a browser and load a
v1 editor. The simulator defaults to `http://127.0.0.1:3000/?editor=1`. It
displays the handshake status and lists each received file with its size and a
download link. For an OrcaSlicer smoke test, send an STL from the export window
and check that it appears in Prepare and the tab log reports D-Bus delivery.

Reference for the plugin API patterns: OrcaCAD (github.com/yazdannl/orcad-plugin).
