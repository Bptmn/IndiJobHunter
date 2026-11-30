---
paths:
  - "docs/architecture.excalidraw"
  - "docs/architecture.svg"
  - "docs/README.md"
---

# The architecture diagram

- `docs/architecture.excalidraw` is the project's map, edited by hand too (excalidraw.com or the
  VS Code extension). Update it when a zone or a flow changes.
- Read the file first and keep the edits made by hand. Edit the JSON elements by id, keeping bound texts
  (`containerId`, `boundElements`) consistent; never reformat the whole file. It round-trips byte
  for byte through `json.dumps(indent=1, ensure_ascii=False)`, so editing elements through it is
  safe: check that the diff touches only the elements edited.
- Colours: purple code, orange LLM step, blue external service, teal storage, green output,
  yellow entry point, grey dashed improvement idea. Labels are in English; each zone is named
  exactly as its section of `docs/README.md` and its file in `docs/`, and links to that section.

## The image of the diagram

`docs/architecture.svg` is the diagram as an image, which the README links and the guide
shows: GitHub shows a `.excalidraw` file as raw JSON. It is exported from the file and carries
the scene it shows (Excalidraw's "embed scene"), which `tests/test_docs.py` compares with
`docs/architecture.excalidraw`: a change to the diagram is exported again in the same pull
request, or that test fails.

- By hand: open the file in excalidraw.com or the VS Code extension, Export image, SVG, with
  "Embed scene" and "Background" on and the light theme, and save it over `docs/architecture.svg`.
- Headless, as an agent does: in a scratch folder outside the repository, with Node 22.22.2,
  24.15 or 26 and later (what `jsdom` asks for), `npm install --ignore-scripts @excalidraw/utils@0.1.8 jsdom@30.1.3`, save the script
  below there as `export-diagram.mjs`, then
  `node export-diagram.mjs <repo>/docs/architecture.excalidraw <repo>/docs/architecture.svg`.
  Look at the SVG (a browser opens it) before committing it.

```js
import { readFileSync, writeFileSync } from "node:fs";
import { JSDOM } from "jsdom";

const [, , input, output] = process.argv;
const dom = new JSDOM("<!doctype html><html><body></body></html>");
globalThis.window = dom.window;
globalThis.document = dom.window.document;

const { exportScene } = await import("@excalidraw/utils");
const scene = JSON.parse(readFileSync(input, "utf-8"));
const svg = await exportScene({
  type: "svg",
  data: {
    elements: scene.elements.filter((element) => !element.isDeleted),
    appState: { viewBackgroundColor: scene.appState.viewBackgroundColor },
    files: scene.files ?? {},
  },
  config: {
    embedScene: true,
    padding: 24,
    theme: "light",
    canvasBackgroundColor: "#ffffff",
    skipInliningFonts: true, // the diagram uses Helvetica, a system font
    environment: { document: dom.window.document, loadFonts: async () => {} },
  },
});
writeFileSync(output, svg.outerHTML + "\n");
```
