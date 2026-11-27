# orca-layerling

OrcaSlicer plugin tab that shows https://layerling.com and sends the newest
export to the plate. Test build, v0.1.4.

Install: `./install.sh` (copies into ~/.config/OrcaSlicer/orca_plugins/layerling-tab/), then restart Orca.
Permissions are approved once in Orca on first load (Downloads read, plugin folder write, `find` + the D-Bus send script).

## Test checklist
1. Tab shows up, layerling.com renders (3D view works, shapes can be added).
2. A design survives closing and reopening Orca (storage works in the iframe).
3. Export STL/3MF inside the tab → does the file land in ~/Downloads?
   (the toolbar turns orange "Newest: …" when it does)
4. Send to plate → model appears in Prepare. Log shows "via D-Bus" (no second Orca window).
5. Auto-send toggle: export → lands on the plate with no click.

If 3 fails, the iframe can't download in Orca's webview → needs the upstream
"embedded export" hook (layerling posts the file to the parent page).

Reference: OrcaCAD (github.com/yazdannl/orcad-plugin, AGPL) for the plugin API.
Used for patterns only, no code copied.
