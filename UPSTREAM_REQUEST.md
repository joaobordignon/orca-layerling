# Discussion draft — henmedia/layerling, category "Ideas"

**Title:** Send to slicer: let an app that embeds the editor take the design directly (OrcaSlicer plugin tab)

---

Hi! I've been building an OrcaSlicer plugin that puts layerling in a tab next to Prepare / Preview / Device. OrcaSlicer 2.5 has Python plugins that can add full tabs with an HTML page, so the tab shows layerling in an iframe (`https://layerling.com/?editor=1`, so it opens straight on the editor).

**What works today**

- layerling.com runs fine inside the tab: the 3D view and exporting work.
- To get a part onto the plate, the plugin watches the Downloads folder. When you click **Export** in layerling, the new STL/3MF is handed to the running OrcaSlicer, which puts it on the plate.

**What's missing**

The user still has to go through the export window for every change. The plugin can't take the design itself, because layerling runs on its own origin inside the tab and nothing in the editor talks to the page around it. The MCP bridge would work, but it's switched off on layerling.com, and that's the right call.

**The idea**

A small opt-in handshake over `postMessage`, between the editor and the window that frames it:

| direction | message |
| --- | --- |
| editor → host | `{ type: "layerling:hello", version: 1 }` on mount. It carries no design data. |
| host → editor | `{ type: "layerling:host", version: 1, name: "OrcaSlicer", format: "stl" \| "3mf" }` |
| editor → host | `{ type: "layerling:ready", version: 1 }` |
| host → editor | `{ type: "layerling:request-model", requestId, format }`, sent by the host's own button (optional) |
| editor → host | `{ type: "layerling:model", version: 1, requestId, fileName, format, bytes, base64 }` or `{ type: "layerling:error", … }` |

Once a host has introduced itself, the editor shows a **Send to OrcaSlicer** button, using whatever name the host gave. It sends the same file the export window writes. The editor only listens to `window.parent`, and only when it is actually framed, so nothing changes for normal use.

The file comes from the same code path as MCP `export_mesh`: visible solids, holes cut, overlapping bodies merged for STL, colours kept for 3MF. The editor-side change is one component plus about 10 lines in `LayerlingEditor.tsx`.

**I have a prototype.** It's a patch on v1.175.0 that type-checks and that I'm now testing in my local build: a floating button that only shows up when a host has said hello. The button's placement is your call, maybe next to Export in the File group. I'm happy to open a PR if you like the direction.

**Questions for you**

1. **Should the host be allowed to ask for the model (`request-model`), or only receive it when the user clicks the button?** Letting the host ask is what makes a "Send to plate" button in the slicer possible. On the other hand, any page that frames layerling.com could then read whatever the user builds inside that frame. Storage partitioning means it wouldn't see the user's existing designs. If that's a concern, the click-only version, or a confirmation the first time, would be fine for my use.
2. **Where should the button go?** Next to Export, or as an item in the export window ("Send to OrcaSlicer")?
3. **Is this worth naming as a small documented embedding API?** Other slicers (PrusaSlicer, Bambu Studio, Cura) and print-farm tools could use the same handshake.

Thanks for layerling. It's a joy to design in!
- Posted: https://github.com/henmedia/layerling/discussions/2144 (2026-11-26)
