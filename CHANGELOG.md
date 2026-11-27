# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0).

## [Unreleased]

### Added
- Round trip: each design is staged as its own file, so sending it again updates
  the object it is on the plate as (right-click → More → Reload from disk replaces it in place), with
  **Add another copy** as the alternative; an OrcaSlicer notification after each
  send; a **layerling panel** in Prepare that lists layerling objects, marks
  changed ones and saves an object or the whole plate for layerling's Import.

### Changed
- The tab opens layerling's start page (`https://layerling.com/`, local
  default `http://127.0.0.1:47317/`): create or open a design there. Until the
  editor connects, the status line says to open a design. A local URL set in
  the config is used as written.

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
