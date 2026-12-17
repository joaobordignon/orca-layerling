# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0).

## [1.0.2] - 2026-12-17

### Fixed
- Designs made in the layerling tab are now kept after OrcaSlicer closes
  ([#5](https://github.com/joaobordignon/orca-layerling/issues/5)). This needs
  layerling 1.205.0 or newer (layerling.com has it); with an older one the tab
  works as before and shows the warning.

### Changed
- The source, the local address and "exports too" can also be set on the
  layerling panel in Prepare; a changed source or address applies after a
  restart. With layerling 1.205.0 or newer they are only there.

## [1.0.1] - 2026-12-14

### Security
- The tab accepts messages from its own page only.

### Known issue
- **Designs made in the layerling tab are not kept after OrcaSlicer closes**
  ([#5](https://github.com/joaobordignon/orca-layerling/issues/5)). The tab's
  web view keeps a framed page's storage in memory only. This release does not
  fix it; it adds a warning to the tab, the README and the listing. Use **Back
  up all** on layerling's start page before closing.

### Documentation
- Troubleshooting note for a web view crash seen on NVIDIA with Wayland and
  Zink, with the workaround.

## [1.0.0] - 2026-11-27

First public release.

### Added
- **The layerling tab.** It opens layerling's start page
  (`https://layerling.com/`), where you create or open a design, or a local
  layerling at a URL set in the plugin config (default
  `http://127.0.0.1:47317/`, used exactly as written). **Start layerling** is
  offered when `/usr/bin/layerling` is installed.
- **Send to OrcaSlicer (embedding protocol v1).** The editor sends the export
  from its Export window; the tab checks it and hands it to the running
  OrcaSlicer over D-Bus. STL, STEP and OBJ up to 300 MiB, added as objects.
  3MF is refused ("3MF opens as a project in OrcaSlicer; send STL instead"),
  because OrcaSlicer opens a single 3MF as a project that replaces the plate.
- **One file per design.** Each design is kept as one file in the plugin's
  `designs` folder under its export name. Sending it again updates that file
  and adds no copy; in Prepare, right-click the object → More → **Reload from
  disk** (or select it and press Ctrl+Shift+R) to replace it in place.
  **Add another copy** puts a second one on the plate instead.
- **Feedback after each send.** A toast over the editor (green added, blue
  updated, red failed), the status line, and an OrcaSlicer notification in the
  3D view that stays until closed. The tab's log panel shows every protocol
  message.
- **The layerling panel in Prepare** (reopen it with *Show layerling panel*):
  - lists the plate objects that came from layerling and marks the ones changed
    in layerling since they were loaded;
  - **Send to layerling** for any other object (as STL) or the whole plate (as
    3MF): offered straight to the editor when the editor supports the drafted
    offer message (not on layerling.com yet); otherwise saved to Downloads under
    a name without spaces (`whole-plate.3mf`, `testcube.stl`; clashes get `-2`,
    `-3`), with **Copy full path** and the import steps (layerling's Import →
    click to choose → Ctrl+L → Ctrl+V → Enter). The tab's top bar shows the same
    path, with Copy path and How to import;
  - **Recent files for layerling**: the last five saved files, each with Copy
    full path;
  - a **Quick guide**, and links to layerling.com, GitHub, the guide, GitHub
    Sponsors and Ko-fi, opened in your browser.
- **Downloads fallback** ("exports too", off by default): new STL, STEP or OBJ
  files that land in Downloads after the tab was opened go onto the plate the
  same way (for a layerling without Send to OrcaSlicer).

### Supported
- OrcaSlicer 2.5+ on Linux. On other systems the tab shows a notice and the
  editor stays usable; Windows and macOS hand-off are tracked as GitHub issues.

## [0.3.0] - 2026-11-27

### Added
- Protocol v1: receive exports only, no `request-model` support.

## [0.2.0] - 2026-11-27

### Added
- Baseline: plugin tab before the upstream protocol.
