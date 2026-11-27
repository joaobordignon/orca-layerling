#!/bin/sh
# Copy the plugin into OrcaSlicer's local plugin folder (restart Orca after).
set -e
dest="$HOME/.config/OrcaSlicer/orca_plugins/layerling-tab"
mkdir -p "$dest"
cp "$(dirname "$0")/layerling_tab.py" "$dest/"
echo "installed to $dest - restart OrcaSlicer"
