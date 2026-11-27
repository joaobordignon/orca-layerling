#!/bin/sh
# Build the single-file plugin and copy it into OrcaSlicer's local plugin
# folder (restart OrcaSlicer after). Linux only for now.
set -e
src=$(cd "$(dirname "$0")" && pwd)
dest="$HOME/.config/OrcaSlicer/orca_plugins/layerling-tab"
python3 "$src/tools/build.py"
mkdir -p "$dest"
# Orca loads one entry file per plugin: drop the files of 0.x installs.
rm -f "$dest/layerling_tab.py" "$dest/layerling_host.js"
cp "$src/dist/layerling_linux.py" "$dest/"
echo "installed to $dest - restart OrcaSlicer"
