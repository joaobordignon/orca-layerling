A tab in OrcaSlicer with the [layerling](https://layerling.com) editor: easy 3D CAD for 3D printing, right next to Prepare and Preview. Design your part in the tab, then send it to the plate and back.

**Warning: designs made in the tab are not kept.** They are lost when OrcaSlicer closes. Before closing, click **Back up all** on layerling's start page; next time, click **Restore backup**. A fix is being worked on.

**Send to OrcaSlicer:** open layerling's start page in the tab, create or open a design, open **Export** and click **Send to OrcaSlicer**. The STL (or STEP/OBJ) is added to the plate of the running OrcaSlicer, with no download in between. A toast in the tab and an OrcaSlicer notification confirm it. 3MF is not sent, because OrcaSlicer opens it as a project that replaces the plate.

**Change it and send again:** each design is kept as one file, so sending it again with the same name updates that file instead of adding a copy. In Prepare, right-click the object → More → **Reload from disk** and it is replaced in place, keeping its position and settings.

**layerling panel in Prepare:** lists the objects that came from layerling and marks the changed ones. **Send to layerling** saves another object (STL) or the whole plate (3MF) to Downloads, with **Copy full path** and the steps for layerling's Import (Ctrl+L, paste the path, Enter), plus a list of recent files, a quick guide and links. Sending straight into the editor needs a layerling update that is not on layerling.com yet.

- Needs OrcaSlicer 2.5 or newer on **Linux** (Windows and macOS are planned).
- The editor runs from layerling.com; a local layerling server can be chosen instead.
- Optional: "exports too" puts new STL/STEP/OBJ files that land in Downloads onto the plate (off by default).
- Nothing leaves the editor until you click; no network permission is requested.

A community plugin, not made by the layerling authors. Source, issues and license (MIT): https://github.com/joaobordignon/orca-layerling
