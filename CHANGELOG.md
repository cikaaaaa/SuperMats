# Changelog

## 0.10.3 – Sharpen details when upscaling (unreleased)

- Process texture > Size > Upscale… has a new **Sharpen details** option with a **Strength** slider (0–100, starts at 50). After upscaling (Local AI or Basic) it makes edges crisper and brings out fine detail and surface texture, so upscaled textures look less soft.
- It works at two scales: a fine pass for crisp edges and small detail, and a wider, gentler pass for local contrast. Flat areas and noise are left alone so they don't turn grainy.
- The edges wrap around while sharpening, so seamless textures stay seamless.
- The preview shows the effect before you apply it.

## 0.10.2 – PBR preview zoom, lights and single-map export (unreleased)

- PBR maps preview: **zoom** in and out with the mouse wheel, the − / + buttons or the Zoom slider (50% to 300%); Reset goes back to 100%.
- **Preview lighting**: a light from the left and a light from the right, each with an on/off tick, a colour picker and a strength slider. "Studio light" turns the normal room light down so the coloured lights show on their own. Zoom and lights are remembered for next time.
- **Export… on each map** (Colour, Normal, Roughness, Ambient occlusion, Metallic, Height): saves just that map as a file. Normal, roughness, AO and height are made at full size with the settings in the panel, so they don't need to be applied first; metallic is a flat map at the Metallic value; colour is the texture as it is. The file name follows the "Names" choice (height is _Height, _Displacement for V-Ray, or _hgt). "Export maps…" still exports all maps on the material.

## 0.10.1 – Grout: planks either way (unreleased)

- Finding existing joints now works for planks running up and down as well as across: SuperMats looks both ways and keeps the way whose long joints run right across the picture. The clean planks are laid along the new planks, so the old joints no longer show inside them.
- Only joints that run the whole length of a row count, so marble veins, wood grain and concrete are no longer mistaken for grout.
- A warning shows when grout was found but "Remove it" is off, since the old lines would show inside the new tiles.

## 0.10.0 – Tile and plank grout (unreleased)

- Materials > (open a textured material) > Grout…: lay the material out as tiles or planks with grout joints and put it on the selected faces.
  - **Existing grout**: SuperMats looks for grout lines already in the texture and shows them marked in colour. Tick "Remove it and use the clean tiles" to cut the tiles out and re-lay them with your own joints. If the count is wrong, type how many tiles are across and down.
  - **Sizes and pattern**: tile width and height (or plank length and width) and joint in mm, grout colour, tile-to-tile variation and "New arrangement" to shuffle. Patterns: stack, ½ offset, ⅓ offset, random-length planks, herringbone and chevron.
  - **Live 3D preview** with relief: the joints sit lower and are rougher.
  - **OK, apply grout** makes a new material (with normal, roughness and AO maps on SketchUp 2025+) and paints it on the selected faces, lined up with the start point: the bottom-left corner of each face, its centre, or a point you click in the model. The original material is not changed. Ctrl+Z undoes it.
  - Optional: setting-out lines drawn on the faces (in a group on the "SuperMats setting out" tag, so they can be hidden), the grout alone as a transparent PNG, and saving to the library.
  - The settings are kept on the new material: Grout… on it later starts from the original texture with the same settings.

## 0.9.2 – Supplier import: keep real letters in codes (unreleased)

- Code correction no longer turns real letters into digits (AB-1200 and MM5-8885 stay as they are); only letters that can only be a misread digit are corrected (AI-1108 → A1-1108).
- Catalogue page headings keep their words apart (Solid Colour Classical).
- The engine self-check now checks the codes it reads exactly.

## 0.9.1 – Supplier import fixes (unreleased)

- Codes read from catalogues are corrected for look-alike letters (AI-1108 → A1-1108, E3-960B → E3-9608), and names get their spaces back and G read as C fixed (CREYWHITBY → Grey Whitby, LIME CREEN → Lime Green).
- List pages: codes are taken from product titles (Vera), and each product or collection has an Open link, so a collection opens as its own list instead of failing.
- Product pages: site backgrounds are left out, room scenes are listed after the material pictures and get no real width, and a name that repeats the code is shortened (T5-7200-E Walnut Supreme → Walnut Supreme).

## 0.9.0 – Import from supplier (unreleased)

- Materials > From supplier…: bring in material pictures from three kinds of source.
  - **Web page**: paste a supplier's address. A product list page (such as a Maica range) shows its products with pictures; tick the ones you want and SuperMats opens each product page for its full-size picture. A product page shows its pictures (largest first), name, code, sheet sizes, thickness and finish. Full-size originals are fetched instead of thumbnails where the site keeps them (Laravel media library, HikaShop, WordPress, Shopify names). When the picture shows a whole sheet (for example 1220 × 2440 px for a 2440 × 1220 mm sheet), its real width is set automatically.
  - **PDF catalogue**: open a PDF, choose a page and SuperMats finds the swatches on it and reads the code and name printed under each one (built-in text reading, offline). Works on catalogues made of page pictures, like the Vera catalogue.
  - **Picture or screenshot**: the same swatch finding on a screenshot, scan or photo.
- Adjust any box (move, resize from the corners), draw a new one, or set four corners to straighten a photo of a sample taken at an angle. Small swatches are enlarged 4× with Local AI by default.
- One swatch or picture opens in New material, filled in, with its live 3D preview. Several (ticked swatches, or several products) go to a review list: check names and real widths, then create them all in the model and/or library at once. The supplier and code are kept as library tags.
- Only the page or file you choose is read; nothing is crawled.
- New engine parts: pdfium (pypdfium2, Apache-2.0/BSD) for PDFs and PaddleOCR PP-OCRv3 text models (Apache-2.0) for reading labels; see engine/models/README.md.

## 0.8.1 – More natural wood and marble (unreleased)

- Wood planks: flat-sawn grain with arched growth rings, long fibres and colour streaks, thin joints in a dark wood tone (no more black gaps); rings fade instead of aliasing where they get dense.
- Marble: veins from warped noise, so they meander, branch and fade like real stone, with soft haze around the main veins.

## 0.8.0 – Live 3D PBR preview, map tips, new materials (unreleased)

- New material…: create materials from settings with a live 3D preview: tiles, brick, wood planks, concrete, stone paving, terrazzo and marble (colours, sizes, joints, gloss, "New variation"). All are seamless and come with their own height and roughness, so the normal, roughness and AO maps follow the real shape (joints sit lower, polished stone is shiny). Also from your own picture (maps made from it) or a plain colour. Set the name, real width and texture size (1K/2K/4K), then add it to the model, save it to your library (with a category), or both.
- Fixed: a library material without an id could be matched to an unrelated model material.

- PBR maps: a live 3D preview (sphere, cube or flat panel) with studio lighting, drawn with three.js (MIT). Every slider and tick shows on it straight away; drag to turn it, and set how often the texture repeats. Falls back to the flat lit preview if the PC has no WebGL.
- "Maps and where to use them": every map (colour, normal, roughness, AO, metallic, height) with a thumbnail, what it does and which slot it goes in, for SketchUp 2025+, V-Ray, Enscape, D5 Render or Twinmotion/Unreal (the choice is remembered).

## 0.7.0 – Seamless for the whole material, crop box, no repeats (unreleased)

- Smart seamless (new default): evens out light and colour drifts across the whole texture first, so repeats no longer show light and dark patches, then joins opposite edges along the least visible path through the pattern (min-error cut) with a soft two-band blend. No straight joins, no ghosting. "Move join" sliders choose where the join falls; "Calm spots" tones down stand-out marks. The older organic and straight blends are still available.
- Crop box: drag a box on the Before image to choose the part of the photo that becomes the texture (move it or resize it from the corners); the 3×3 tiled preview follows.
- Avoid repeats: builds a 1.5×, 2× or 3× larger seamless texture from rearranged pieces of the original (image quilting with min-error cuts, avoiding reusing the same piece), so the same marks don't repeat every tile. "New arrangement" gives another layout.
- The material's real size now follows crop, seamless and no-repeat (for example 2× larger texture = 2× wider material), so the pattern keeps its real-world scale.

## 0.6.0 – M5 Local AI upscale (unreleased)

- Local AI upscale: Real-ESRGAN (general x4 v3, BSD licence) runs inside the engine on this PC. Free, offline, nothing is uploaded. Uses the graphics card through DirectML (NVIDIA, AMD or Intel) and falls back to the processor.
- Large textures are upscaled in overlapping tiles (no visible joins, 8K-safe, progress and Cancel between tiles); tileable textures stay seamless.
- Quality choice per job (Best available, Local AI, Basic) and in Settings ("Best available" by default). If Local AI cannot run, SuperMats uses Basic and says so.
- Settings: Local AI hardware (automatic, graphics card or processor), "Test Local AI" with load time and speed, Cloud AI shown as off (optional, later).
- "Compare Basic and AI" shows both on a crop of the texture before applying.
- Fixed: choosing "Resize to…" or "Upscale…" (and JPG quality) now shows their options straight away.

## 0.5.1 – Reopen fix (unreleased)

- Closing and reopening the panel works again: a fresh panel window is built each time (a closed SketchUp dialog loses its links to Ruby, so the reopened panel stayed at "checking…" with 0 materials).
- Each preview and job gets its own temporary copy of the texture, so two on the same material no longer fail with "Permission denied" or "File not found". Temporary files are deleted when done and leftovers are cleared at startup.
- The panel shows "Loading materials…" until the list arrives, and one failing part of the panel can no longer stop it from loading.

## 0.5.0 – M4 PBR maps and advanced offline processing (unreleased)

- PBR maps from any texture, offline: normal (OpenGL), roughness and ambient occlusion (plus height for export), generated from the colour image with bump strength, fine detail, AO strength, roughness, variation and metallic controls, and a lit preview. Applied to SketchUp 2025+ materials in one undo step; "Remove maps" takes them off again.
- Export maps: colour texture and PBR maps saved as a set with renderer-style names (_BaseColor/_Normal…, V-Ray _Diffuse…, short _col/_nrm…).
- Background jobs: processing, PBR generation and folder import run on engine worker threads, with a progress bar and Cancel in the panel; the engine keeps answering previews meanwhile.
- 8K-safe processing: seamless works one channel at a time (about a quarter of the memory).
- Better seamless: "Organic" edges follow an irregular border, which hides the join much better than a straight blend; 3×3 tiling preview to check for seams.
- Faster start: the image engine starts in the background a few seconds after SketchUp loads (setting engine.start_with_sketchup), and the panel asks for its status before building the material list.
- Restart never freezes SketchUp (the old engine is shut down and, if needed, ended a few seconds later), is logged, shows "Restarting…", and ends requests to the old engine so they cannot overwrite the new status.
- Engine folders of older versions are removed at startup.
- Randomize across faces: select faces painted with a material (a floor, a wall); each face gets the original or one of 2–6 new versions at random, in one undo step.

## 0.4.2 – M3 basic processing and material library (unreleased)

- Process texture (offline, in the image engine): resize to 1K–8K, basic upscale 2×/4× (Lanczos + sharpening), brightness, contrast, saturation and hue, rotate, flip, crop, make seamless, randomize, and save as JPG (with quality) or PNG.
- Live before/after preview with the resulting pixel size; results are capped at the "Maximum texture size" setting.
- Every result is a new file in the SuperMats cache; the original image is kept (setting "Keep original textures") and "Revert to original" restores it. Each change is one undo step. Processing runs in the background.
- Create variations: 2–8 randomized copies of a material for floors and walls that should not repeat exactly.
- Library tab (SQLite + files in %APPDATA%\SuperMats\library): save materials from the model (texture, real-world size, colour, PBR maps), browse with thumbnails, search by name, category and tags, favourites, edit and delete.
- Add a library material to any model (reuses it if already added, then picks the Paint Bucket), or paint the current selection with it.
- Import a folder of textures; texture packs such as Wood_Color / Wood_NormalGL / Wood_Roughness become one PBR material.
- Faster previews (reduced-size JPG decoding, cached), hue, sharpening and seamless; JPG saving fixed for detailed textures; timing of each step in the logs.
- Follows SketchUp: selecting faces, groups or components (or picking a material with the Paint Bucket) highlights their materials in the list, opens a single one, and "Show only these" filters to the selection.
- Fixes from M2 testing: the engine connection is handled on SketchUp's main thread, so a busy SketchUp (opening a model) no longer causes "did not start in time"; a closed old engine connection is no longer logged as an error; sizes show as "1000 mm" instead of "1000.0000 mm".

## 0.3.0 – M2 material detection and management (unreleased)

- Materials tab: every material in the model with thumbnail, usage count, texture file, pixel size, real-world size and a PBR badge; search and sort (name, most used, unused first, largest texture).
- Rename, duplicate, set texture size (in model units, keeps aspect ratio), select in model (including groups and components that contain it).
- Merge: tick several materials and merge them into one, or use the duplicate finder (same colour, opacity and texture).
- Purge unused materials.
- Import an image as a new material; replace a material's texture while keeping its real-world width and UV mapping; export textures to a folder.
- Every change is one undo step and is rolled back completely if it fails.
- The list refreshes by itself when materials change in the model.

## 0.2.0 – M1 core and UI shell (unreleased)

- SuperMats panel: a dockable window with Materials, Library and Settings tabs and an image engine status bar with a Restart button.
- SuperMats toolbar button and Extensions › SuperMats › SuperMats Panel menu entry.
- Settings page: maximum texture size, keep originals, theme (system, light, dark) and log detail, validated and saved to settings.json.
- Message bridge between the panel and Ruby, with unit tests.
- Engine bridge: loopback connection with one-time token; Restart clears the crash counter.

## 0.1.0 – M0 project foundation (unreleased)

- Extension loader, boot sequence and Extensions › SuperMats menu.
- Core: settings (versioned JSON), rotating log file, platform paths, SketchUp version feature flags.
- Licensing interface (everything unlocked in the MVP).
- Python image engine skeleton with JSON-RPC (`ping`, `capabilities`, `shutdown`) and the AI provider interface.
- Engine bridge: starts the engine, talks to it over a private loopback connection (127.0.0.1 + one-time token), restarts it after a crash, never blocks SketchUp.
- Dialog UI scaffold built with Vite for HtmlDialog.
- Unit tests (Ruby + pytest), TestUp tests, packaging script and Windows CI.
