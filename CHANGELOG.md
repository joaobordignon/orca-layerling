# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0).

## [Unreleased]

### Changed
- The tab opens a new design: the source URLs are now
  `https://layerling.com/?editor=1&new=1` and
  `http://127.0.0.1:47317/?editor=1&new=1`. Each load of the editor (opening the
  tab, reload, switching source) starts a new, untitled design, saved once
  layerling supports `&new=1` (proposed upstream); earlier designs are on
  layerling's start page. A local URL set in the config is used
  as written.

## [1.0.0] - 2026-11-27

### Added
- First public release. Protocol v1: the layerling editor sends the exported file
  (`layerling:file`) from its export window; the plugin stages it and hands it to
  the running OrcaSlicer over D-Bus.
- Downloads folder fallback: new STL, 3MF, STEP, or STP files in Downloads are
  handed to OrcaSlicer while the tab is open.
- Tab status reports whether layerling.com answers the handshake; until it does,
  the Downloads fallback is used.

### Supported
- OrcaSlicer 2.5+ on Linux. Windows and macOS hand-off are tracked as GitHub
  issues, not shipped yet.

## [0.3.0] - 2026-11-27

### Added
- Protocol v1: receive exports only, no `request-model` support.

## [0.2.0] - 2026-11-27

### Added
- Baseline: plugin tab before the upstream protocol.
