# orca-layerling

layerling tab for OrcaSlicer 2.5 on Linux, version 1.0.2. The tab shows the
layerling editor next to Prepare / Preview / Device, sends your designs
straight onto the plate, and a panel in Prepare sends plate objects back to
layerling.

An unofficial community plugin, not made by the layerling authors.

> **Your designs are kept with layerling 1.205.0 or newer** (layerling.com has
> it). With an older local layerling they are lost when OrcaSlicer closes, and
> the tab shows a warning: click **Back up all** on layerling's start page
> before closing and **Restore backup** next time.

## What it is

orca-layerling is an OrcaSlicer Python plugin with two parts:

- **The layerling tab.** It opens layerling's start page
  (`https://layerling.com/`), where you create a design or open one of yours.
  A second source, "Local layerling", points at a URL you set on the layerling
  panel in Prepare (in the tab itself with a layerling older than 1.205.0; default `http://127.0.0.1:47317/`, the Omarchy app),
  used exactly as you wrote it. Once a design is open, the editor and the tab
  complete the embedding protocol v1 handshake and **Export → Send to
  OrcaSlicer** puts the model on the plate.
- **The layerling panel** in Prepare. It lists the objects that came from
  layerling and sends other objects, or the whole plate, to layerling.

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

1. Open the **layerling** tab and create or open a design on the start page.
   The tab connects once the editor is open.
2. In the editor, open **Export**, choose **STL** (STEP and OBJ work too), and
   click **Send to OrcaSlicer**. Files up to 300 MiB are accepted. The model is
   added to the plate as an object. 3MF is not sent: OrcaSlicer opens a single
   3MF as a project, which replaces the plate, so the tab answers "3MF opens as
   a project in OrcaSlicer; send STL instead".
3. A toast over the editor says what happened (green: on the plate, blue:
   updated, red: not sent), the status line repeats it, and an OrcaSlicer
   notification appears in the 3D view. Open **Prepare** yourself: plugins
   cannot switch tabs.

The tab's bar has ⟳ to reload the editor and **log**, which shows every message
between the editor, the tab and the plugin. The source, the local address and
**Send downloaded exports too** (see below) are under **Tab settings** on the
layerling panel in Prepare; a new source or address applies after a restart.
With a layerling older than 1.205.0 the bar has them too.

## Round trip: layerling ⇄ plate

1. Send a design as above, then slice and review it.
2. To change it, go back to the layerling tab, open the design from the start
   page, edit it and send it again **with the same name**. Each design is kept
   as one file in the plugin's `designs` folder under its export name, so the
   file is updated and no copy is added; the tab says **Updated**. In Prepare,
   right-click the object → **More → Reload from disk** (or select it and press
   Ctrl+Shift+R): the new version replaces the old one and keeps its position,
   rotation and settings. **Add another copy** puts a second object on the
   plate instead.
3. The **layerling panel** in Prepare opens by itself; reopen it with the
   plugin's *Show layerling panel* action.
   - **From layerling** lists the objects that came from layerling and marks
     the ones changed in layerling since they were loaded.
   - **Send to layerling** sends another object (as STL, with its position,
     rotation and scale applied) or the whole plate (as 3MF).
     - **Straight into the editor** only when the editor supports the drafted
       offer message, a layerling change that is **not on layerling.com yet**.
       The editor then asks before opening anything.
     - **Otherwise it is saved to Downloads** under a name without spaces
       (`whole-plate.3mf`, `testcube.stl`; a clash gets `-2`, `-3`). The panel
       shows the full path with **Copy full path**, and the tab's top bar shows
       it with **Copy path** and **How to import**. To import it:
       1. In the layerling tab, open **Import**.
       2. Click "click to choose from your computer".
       3. In the file window press **Ctrl+L**, paste the full path (Ctrl+V) and
          press Enter.

       The full path is needed: inside OrcaSlicer, layerling's file window does
       not list STL/3MF files, a path starting with `~` does not open, and
       dragging a file into the tab does not work.
   - **Recent files for layerling** lists the last five files saved this way
     that still exist, each with Copy full path.
   - **Tab settings** holds the source, the local address and **Send downloaded
     exports too**.
   - **Quick guide** sums this up. The footer links to layerling.com, its GitHub
     repository and guide, and to layerling's GitHub Sponsors and Ko-fi pages;
     they open in your browser (if that fails, the panel shows the link to copy).

## Downloads fallback ("exports too")

For a layerling without Send to OrcaSlicer: with **Send downloaded exports too**
ticked, new STL, STEP or OBJ files that land in your Downloads folder after the
tab was opened go onto the plate the same way. It is off by default and
remembered. Files the panel saved for layerling are never picked up, and a 3MF
is refused as above. The Downloads folder is found with `xdg-user-dir
DOWNLOAD`, then `$XDG_DOWNLOAD_DIR`, then `~/Downloads`.

## Linux only for now

The first release is Linux only. On other systems the tab shows "Sending to the
plate works on Linux for now", the editor stays usable, and you can move files
by hand. Windows and macOS support are tracked as GitHub issues, not shipped
until tested.

## Permissions

OrcaSlicer asks once, when the plugin loads, for:

- **read and write in the plugin's data folder** (the folder OrcaSlicer gives
  the plugin):
  - the tab icon and `send_to_orca.sh`, the helper that hands a file to the
    running OrcaSlicer over D-Bus;
  - `send_path.txt`, which tells that helper which file to send, so the command
    itself never changes;
  - `designs/`, one file per design you sent;
  - `outbox/`, the panel's exports before they go to layerling or Downloads.
- **write in your Downloads folder:** the panel's copies for layerling's
  Import (new files only, never overwriting).
- **read your Downloads folder:** only for the "exports too" fallback.
- **run fixed commands** (exactly these command lines, nothing else):
  - `xdg-open` with each of the five panel links (layerling.com, GitHub, the
    guide, GitHub Sponsors, Ko-fi);
  - `find` to list Downloads for the fallback;
  - `/bin/sh <data folder>/send_to_orca.sh <OrcaSlicer>` to hand a file to the
    running OrcaSlicer;
  - `xdg-user-dir DOWNLOAD`, if installed, to find the Downloads folder;
  - `/usr/bin/layerling`, if that app is installed, for **Start layerling**.
- **background threads** for the Downloads watcher, for writing and sending
  files without freezing OrcaSlicer, and for opening links.

The editor page itself loads in the tab like any web page; the plugin asks for
no network permission.

## Privacy

Nothing leaves the editor without your click: a file moves only when you send
it from the editor's Export window or from the panel. It is written to the
plugin's data folder (or Downloads, for layerling's Import) and handed to the
OrcaSlicer running on your computer over D-Bus. The tab shows layerling.com, or
the local layerling server you chose. The panel remembers the paths of the last
five files it saved for layerling in the plugin config. The Downloads fallback
("exports too") is off by default and only catches new files that land in
Downloads after the tab was opened, never older files.

## Troubleshooting

### The tab goes blank or crashes (NVIDIA on Wayland)

On NVIDIA with Wayland, some OrcaSlicer packages (the launcher of Arch's
`orca-slicer-bin`, for one) switch OpenGL to Mesa's Zink driver, and the tab's
web view inherits that. We have seen the web view crash there once, with a
stack overflow inside Mesa (26.3.1, NVIDIA 620.85.02, WebKitGTK 2.54.3).
OrcaSlicer kept running. The cause is not confirmed.

If it happens to you, close OrcaSlicer and start it with Zink turned off:

```sh
ZINK_DISABLE_OVERRIDE=1 orca-slicer
```

This applies only to launchers that read that variable. To keep it for the app
menu too, copy the desktop entry and add the variable:

```sh
mkdir -p ~/.local/share/applications
sed 's|^Exec=|Exec=env ZINK_DISABLE_OVERRIDE=1 |' \
  /usr/share/applications/orca-slicer.desktop \
  > ~/.local/share/applications/orca-slicer.desktop
```

The launcher turns Zink on to work around NVIDIA problems in OrcaSlicer's own
3D view. If Prepare or Preview misbehaves afterwards, delete the copied file.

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
node --test tests/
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
