#!/bin/sh
# Copy the plugin into OrcaSlicer's local plugin folder (restart Orca after).
set -e
dest="$HOME/.config/OrcaSlicer/orca_plugins/layerling-tab"
mkdir -p "$dest"
src=$(dirname "$0")
cp "$src/layerling_tab.py" "$src/layerling_host.js" "$dest/"
echo "installed to $dest - restart OrcaSlicer"
