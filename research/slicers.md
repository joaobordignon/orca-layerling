# Slicer Embedding & Plate-Handoff Research (November 2026)

> Checked by Claude against the release pages on 2026-11-27: OrcaSlicer 2.5.0 (7 Nov, "Python plugins"), Bambu Studio 2.9.2 (24 Nov, no plugin/extension mention), PrusaSlicer 2.9.7 stable and 3.0.0-alpha15 (24 Nov); PrusaSlicer `doc/Plugin_API.md`: Lua, `info.params` + `execute()`, no `os`/`io`, no window/webview API. **Not verified:** the domain whitelists of the `bambustudio://` and `prusaslicer://` URL handlers, and the per-OS InstanceCheck details for Bambu Studio and PrusaSlicer — treat those as likely, not confirmed.

Can current releases of **OrcaSlicer**, **Bambu Studio**, and **PrusaSlicer** load a third-party plugin that renders a web page (such as `https://layerling.com/?editor=1`) in a tab or window and places an exported file directly onto the build plate?

## One-line verdicts

- **OrcaSlicer (v2.5.0+, Nov 2026): Yes** — its Python plugin system provides `orca.pages.PagesPluginCapabilityBase` (`get_ui()`, `orca.postMessage`) to host an HTML/iframe tab and hand received files to the running slicer plate over its single-instance IPC (D-Bus on Linux).
- **Bambu Studio (v2.9.2, Nov 2026): No** — it has no public third-party UI or page-plugin SDK (its built-in WebView2 tabs and C++ network plugin are closed/hardcoded); the best fallback today is downloading the STL/3MF and opening it with the `bambu-studio` / `BambuStudio.exe` single-instance CLI (or OS file association).
- **PrusaSlicer (v2.9.7 stable / v3.0.0-alpha15, Nov 2026): No** — v2.9 has no desktop plugin API, and v3.0's new Lua plugin API is a sandboxed procedural geometry/settings runner with auto-generated form dialogs (`info.params`), no webview/tab capability, and no `os`/`io` access; the best fallback today is saving the file and passing it to `prusa-slicer --single-instance <file>`.

---

## 1. OrcaSlicer 2.5 (Reference Implementation)

- **Checked versions & dates:**
  - **OrcaSlicer v2.5.0** — released **November 7, 2026** (followed by maintenance releases v2.5.1 and v2.5.2 in November 2026).
  - Sources:
    - [OrcaSlicer GitHub Releases](https://github.com/OrcaSlicer/OrcaSlicer/releases)
    - [OrcaSlicer Wiki — Releases Index](https://github.com/OrcaSlicer/OrcaSlicer/wiki/releases_index)
    - [OrcaSlicer Official Site / Plugin Docs](https://orcaslicer.com/)

### What OrcaSlicer 2.5 provides
1. **Embedded Python Plugin Architecture (`orca` module):**
   OrcaSlicer 2.5 embeds CPython and loads single-file `.py` scripts or `.whl` bundles from the user's `orca_plugins` directory (or the Orca Cloud plugin hub).
2. **Custom Webview Tabs (`orca.pages.PagesPluginCapabilityBase`):**
   A plugin registers a class inheriting from `orca.pages.PagesPluginCapabilityBase` via `orca.register_capability(...)`:
   - `get_name(self) -> str`: label for the main-window tab (placed alongside *Prepare*, *Preview*, *Device*, etc.).
   - `get_icon(self) -> str`: optional path to a `.svg` or `.png` tab icon.
   - `get_ui(self) -> str`: lazily called when the user first selects the tab; returns an HTML document string rendered inside OrcaSlicer's embedded webview component.
   - `on_message(self, data)` and `self.post_message(data)`: two-way JSON bridge between Python and the tab's JavaScript (`window.orca.postMessage(obj)` and `window.orca.onMessage(cb)`).
3. **Permission Auditing (`orca.request_permissions`):**
   Plugins declare capabilities at registration time (`threading=True`, `fs_read=[...]`, `fs_readwrite=[...]`, `process=[...]`), which OrcaSlicer prompts the user to approve once.
4. **How files reach the plate:**
   The Python host inspection module (`orca.host.model()`, `orca.host.plater()`, `orca.host.preset_bundle()`) is **read-only** and cannot mutate the scene or add meshes directly. Instead, a page plugin receives the file bytes from the iframe via `postMessage` → `orca.postMessage`, writes a staging `.stl` or `.3mf` file into its permitted plugin directory, and forwards the path to the running OrcaSlicer process via its `InstanceCheck` listener (on Linux, the D-Bus session bus service `com.orcaslicer.OrcaSlicer.InstanceCheck.<hash>` method `AnotherInstance`, which works even when the single-instance preference checkbox is off).

---

## 2. Bambu Studio (Late 2026)

- **Checked versions & dates:**
  - **Bambu Studio v2.9.1** — released **November 3, 2026**.
  - **Bambu Studio v2.9.2** — released **November 24, 2026**.
  - Sources:
    - [bambulab/BambuStudio GitHub Releases](https://github.com/bambulab/BambuStudio/releases)
    - [Bambu Lab Wiki — Bambu Network Plugin & Bambu Connect](https://wiki.bambulab.com/)

### Can it run a third-party webview tab plugin?
**No.**

### What is missing
- **No third-party plugin or extension SDK:** Although OrcaSlicer forked from Bambu Studio, the Python plugin runtime (`orca` module, `PagesPluginCapabilityBase`, permission auditor, and plugin hub) was built in OrcaSlicer 2.5 and does not exist in Bambu Studio 2.9.
- **Hardcoded webviews only:** Bambu Studio links against native webview runtimes (WebView2 on Windows, WebKitGTK on Linux, WKWebView on macOS) to render its built-in *Online Models / MakerWorld* tab (`https://makerworld.com/en/studio/webview`), *Home*, and *Academy* panels, but the tab list and URLs are compiled into the C++/wxWidgets binary. There is no user-facing manifest, script hook, or configuration to add a custom tab or point an existing tab at another URL without patching and recompiling Bambu Studio from source.
- **"Plugin" in Bambu Studio means internal C++ dynamic libraries:** The only plugins Bambu Studio loads are its own proprietary shared libraries (such as the *Bambu Network Plugin* for cloud/LAN printing and video streaming).

### Best available fallback today
1. **Normal download + OS file association or CLI hand-off (recommended):**
   Export `.stl` or `.3mf` from layerling (in Chrome/Edge, layerling can save straight into a chosen folder and overwrite the same file on `Ctrl+S` / subsequent STL exports) and open it with the Bambu Studio executable:
   - CLI: `bambu-studio /path/to/part.stl` (Linux/macOS) or `BambuStudio.exe C:\path\to\part.stl` (Windows).
   - Because Bambu Studio inherits Slic3r's `InstanceCheck` (`src/slic3r/GUI/InstanceCheck.cpp`), launching the binary with a file path (or calling `AnotherInstance` over Linux D-Bus / Windows `WM_COPYDATA` / macOS Apple Events from a local helper script) forwards the file to the running Bambu Studio window.
2. **Why `bambustudio://` / `bambustudioopen://` URL schemes cannot replace the protocol directly from the browser:**
   Bambu Studio registers custom URI schemes for one-click "Open in Bambu Studio" links on MakerWorld. However, the handler expects a remote `https://` download URL and checks it against a hardcoded domain whitelist (e.g. MakerWorld / Bambu domains). A browser application running on `layerling.com` or `127.0.0.1` cannot push an in-memory `Blob`/`ArrayBuffer` or an unwhitelisted origin URL through `bambustudio://open`. *(Note: Bambu Connect uses `bambu-connect://import-file?path=...` for local files, but modern browsers block web pages from knowing local filesystem paths.)*

---

## 3. PrusaSlicer (Late 2026)

- **Checked versions & dates:**
  - **PrusaSlicer v2.9.7 (Stable)** — released **November 2, 2026**.
  - **PrusaSlicer v3.0.0-alpha15 (Next-Gen Preview)** — released **November 24, 2026**.
  - Sources:
    - [prusa3d/PrusaSlicer GitHub Releases](https://github.com/prusa3d/PrusaSlicer/releases)
    - [PrusaSlicer `doc/Plugin_API.md` (official Lua Plugin API spec)](https://github.com/prusa3d/PrusaSlicer/blob/master/doc/Plugin_API.md)
    - [Community Lua API reference (`jedisct1/prusaslicer-lua-plugins-api-doc`)](https://github.com/jedisct1/prusaslicer-lua-plugins-api-doc)

### Can it run a third-party webview tab plugin?
**No** — neither in stable 2.9.7 nor in the 3.0.0-alpha15 plugin architecture.

### What is missing
- **PrusaSlicer 2.9.7 (Stable):** Has no third-party plugin architecture at all.
- **PrusaSlicer 3.0.0-alpha15 (Lua Plugin API):**
  PrusaSlicer 3.0 introduces an official **Plugin Marketplace** and a sandboxed **Lua Plugin API** (packaged as signed ZIP bundles with `manifest.json` and `.lua` scripts). However, by design (`doc/Plugin_API.md`), Lua plugins cannot host a webview or interactive tab:
  1. **Declarative form UI only:** A Lua plugin declares an `info` table with a `params` list limited to primitive form controls (`int`, `float`, `bool`, `string`, `combobox`, `font`). PrusaSlicer auto-generates a native modal parameter dialog from `info.params` and calls `execute(params)` once when the user confirms. Plugins cannot create custom windows, panels, tabs, or HTML webviews.
  2. **Strict Lua sandbox (`os` and `io` blocked):** Standard Lua `os` and `io` libraries and network sockets are disabled for security. A Lua plugin can only generate primitive meshes, convert SVGs/text, or load static STL assets bundled inside the plugin's own signed directory—it cannot read arbitrary files from `~/Downloads` or run a local HTTP/IPC server.
- **Note on Prusa Connect Local Extensions:** Prusa Connect Local (the printer-farm server web UI) supports JavaScript browser-bundle extensions that add cards/tabs to the Prusa Connect web dashboard, paired with a background process. Those run inside the farm management web interface, not inside the desktop PrusaSlicer plater.

### Best available fallback today
1. **Normal download + `--single-instance` CLI hand-off (recommended):**
   Export `.stl` or `.3mf` from layerling and open it in the running PrusaSlicer window:
   - CLI: `prusa-slicer --single-instance /path/to/part.stl` (or enable *"Allow just a single PrusaSlicer instance"* in Preferences → General so any file opened via the OS file manager lands on the existing plate).
   - Like Bambu Studio and OrcaSlicer, PrusaSlicer uses `InstanceCheck` (`AnotherInstance` over D-Bus on Linux, `WM_COPYDATA` on Windows, Apple Events on macOS) when `--single-instance` is active.
2. **Shared folder (self-hosted layerling):**
   When layerling runs with a shared server folder (`Save to the server` in the export window), PrusaSlicer can open the exported `.stl` or `.3mf` directly from that folder.
3. **Why `prusaslicer://open` cannot be used directly from `layerling.com`:**
   PrusaSlicer registers `prusaslicer://open?file=<url>`, which tells its internal downloader to fetch an HTTPS URL, but it restricts downloads to whitelisted domains (such as `printables.com`). It cannot receive an in-memory buffer from a browser tab.
