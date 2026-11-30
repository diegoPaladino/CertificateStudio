# Certificate Studio

**Automated Document Composition Engine**

Certificate Studio composes reusable certificates, diplomas and awards from independent artwork, vector text, institutional data and recipient data. Its first working example is a Portuguese early childhood completion certificate with entirely synthetic data.

Manually editing names inside artwork makes documents difficult to reuse and print consistently. This engine separates JSON layouts from content, measures real font widths and exports searchable PDFs with PNG previews.

## Installation

Python 3.11 or newer, Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pip check
```

No activation or global package updates are required. The installation resolves compatible versions from `pyproject.toml`. `requirements-lock.txt` records the exact validated environment; use `pip install -r requirements-lock.txt` before the editable installation when reproducing it.

## Quick start

Run from the repository root:

```powershell
.\.venv\Scripts\python.exe -m certificate_studio --template templates/early_childhood.json --data examples/demo_data.json --output-dir output/demo
```

Outputs: `output/demo/certificate.pdf` and `output/demo/certificate.png`.

Optional artwork:

```powershell
.\.venv\Scripts\python.exe -m certificate_studio --template templates/early_childhood.json --data examples/demo_data.json --background "path/to/background.png" --fit cover --output-dir output/artwork
```

`contain` centers the entire image with possible margins; `cover` centers and clips it to fill the page. Neither distorts the image. Backgrounds below 300 effective DPI issue a warning. The default demonstration uses a light page and needs no artwork.

## Architecture and technology

- `core/layout.py`: physical units and aspect-preserving image geometry.
- `core/typography.py`: glyph-width measurement and bounded font fitting.
- `core/renderer.py`: preflight, ReportLab PDF composition and PyMuPDF preview.
- `models.py`: JSON layout loading and validation.
- `cli.py`: thin command line interface independent of the rendering API.
- `templates/`: layouts; `examples/`: synthetic certificate content.
- `tests/`: Pytest integration and validation checks.

Pillow reads images; ReportLab draws vector text; PyMuPDF verifies and rasterizes PDFs. Standard library JSON, pathlib, logging and type hints keep the core small. Streamlit is available as an optional UI dependency.

## Current features

A4 landscape at exactly 297 x 210 mm; configurable safe content area; top-left millimeter coordinates; optional PNG/JPEG backgrounds; text alignment, color, size, minimum size, line spacing and maximum width; external TrueType fonts; Portuguese accents; three signature areas with writing space, rules, names and smaller roles; PDF text extraction and PNG preview.

Explicit newlines create multiple lines. Text is reduced using measured glyph widths. Text that still exceeds its width emits a validation warning and fails generation before replacing an existing PDF. Vertical overflow and unsupported glyphs also fail explicitly. See [template format](docs/template-format.md).

## Visual layout editor

Install the optional UI in the project environment:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev,ui]"
.\.venv\Scripts\python.exe -m streamlit run src/certificate_studio/ui.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

The sidebar shows one compact module at a time: Background, Tipografia, Diagramação, Assinaturas, Diagnóstico, Templates or Exportação. The main SVG editor supports direct selection, drag-and-drop and arrow-key movements (0.1 mm, or 1 mm with Shift). Sidebar controls follow the selected element. Signature lines, names and roles move as a group when dragged; roles retain independent numeric controls. Positions are converted through the SVG screen transform, independently of preview size.

Upload, replace or remove PNG/JPEG backgrounds and select contain/cover. Click **Atualizar pr?via** to render through the existing PDF engine. Edits alone do not regenerate documents. The last successful preview stays visible; PDF export is disabled until the current edits have a successful preview. Validation errors and background resolution warnings appear in the interface.

Save layouts with **Salvar layout JSON** and reload them with **Carregar diagramação salva (JSON)** and **Aplicar layout JSON**. Downloads contain layout only; recipient data and artwork are separate. Custom TTF aliases declared in a template appear in the font selector. Paths resolve relative to the project's `templates/` directory, so use trusted local layouts with accessible fonts. Fonts and backgrounds are not embedded in layout JSON.

Text/style changes update the SVG layer after the Streamlit input is committed. Dragging updates the frontend locally and sends a single event on release; stale events and invalid moves are rejected. No PDF is generated during editing. Exportação provides an explicit faithful PDF preview through the unchanged ReportLab engine. Vector baselines, per-character advances, font sizes and signature geometry use the engine's real metrics. Built-in fonts use browser equivalents (Arial, Times New Roman, Courier New), so glyph appearance may vary by platform; custom TTFs are embedded locally in the editor. Review the PDF before printing. Selection outlines never enter PDF output.

Preview/PDF bytes remain in the individual Streamlit session; temporary rendering files are cleaned after each request. There is no shared cache containing recipient data. Background image bytes and transformed preview backgrounds are cached locally. Serve on localhost for personal data. Batch generation is not implemented.

Background supports multi-image imports into `backgrounds/`. Existing different files are preserved with hash suffixes on incoming name collisions. Explicitly select Biblioteca or Upload temporário; a prior upload cannot silently override a library selection. Each image's SHA-256 identifies its independent layout in ignored `templates/layouts/<hash>.json`. New images receive an unsaved adaptive proposal; approved saved layouts are recovered without re-adaptation. Unsaved drafts survive background/module switches within the session. Templates offers **Salvar diagramação**, **Salvar todas as diagramações** (all visited background drafts), unsaved indicators and JSON download/import. Only explicitly saved layouts survive a restarted session. Storage and downloads contain geometry/style, never recipient values or embedded artwork.

Diagnóstico groups problems by element and severity, including collisions, safe-area violations, insufficient space, effective DPI and contrast. Default contrast references are 4.5:1 for small text and 3:1 for text at least 18 pt (14 pt when bold); both are configurable. Relevant issues are written without recipient text to ignored `logs/layout_diagnostics.jsonl`, deduplicated by background, element, issue and coordinates. Occupancy guides are diagnostic-only. A proposal with relevant collisions or insufficient contrast is rejected. The spatial heuristic remains conservative and cannot identify the semantic meaning of illustrations.

The local JavaScript component uses installed Streamlit Components v2, with no CDN or frontend installation. UI checks use Streamlit AppTest; actual browser pointer events require a manual browser check where browser automation is unavailable. Focused validation: `.\.venv\Scripts\python.exe -m pytest -q tests/test_interactive.py tests/test_editor.py tests/test_adaptive.py`. The full regression command remains `.\.venv\Scripts\python.exe -m pytest -q`, run directly by the operator.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Tests inspect PDF dimensions and extracted text, real image transforms, font embedding, preview validity, long names, accents, malformed input and overflow behavior.

## DevBridge

DevBridge stays in the central development infrastructure and is invoked by its global Python. It is deliberately absent from project dependencies. Its `run --` command can record tests launched with the isolated Python:

```powershell
python -m devbridge run -- .venv/Scripts/python.exe -m pytest -q
python -m devbridge report --include-output
```

These commands require the global interpreter to have DevBridge installed. Version 0.4.1 was diagnosed during initial validation. Reports and `.dev_bridge` evidence are local and ignored by Git. See [development notes](docs/development.md).

## Privacy considerations

Use synthetic data in tracked examples. Real student records, photos, names, individualized certificates and production logs belong in ignored `data/`, `output/` and `logs/` directories. Keep credentials and `.env` files outside version control. Existing local artwork and prompts are preserved and excluded pending content and licensing review. Review Git changes before sharing. No automated publication is performed.

External fonts and artwork must be supplied under appropriate licenses. Built-in PDF fonts support Portuguese through the standard Western encoding; glyphs outside that repertoire require a suitable external TTF. No proprietary fonts are bundled.

## Roadmap and limitations

Planned: TXT/CSV recipient import, batch generation, richer template validation and advanced typography. These are not implemented. The current engine uses fixed A4 landscape pages, explicit line breaks, single-line signature labels and simple local font fitting. Adaptive layout offers conservative collision diagnostics; PDF/X, CMYK proofing, bleed and printer certification are not provided. The default template is a starting point; each artwork needs visual review and suitable safe margins.

## Smart adaptive layout

The background library discovers PNG/JPG/JPEG files directly in the root `backgrounds/` folder, sorted by their unchanged filenames. Click **Atualizar biblioteca de backgrounds** after adding files. Select the background source explicitly; a library selection takes effect independently of any previous manual upload.

Click **Adaptar diagramação ao background** to explicitly replace current positions with a local proposal. Analysis uses a configurable grid (Python API), luminance, saturation, contrast, texture and edge density after the actual centered contain/cover transform. It adapts the spatial scoring approach from Lucimar-Portifólio commit `8284f5d`, using Pillow and the existing ReportLab font metrics. A bounded in-memory cache keys analysis by artwork bytes, fit and grid, without recipient data.

The engine searches for a continuous composition area, preserves font hierarchy and alignment, and reserves 12 mm above each of three equally spaced signature lines for handwriting. It rejects insufficient space or contrast without partially replacing manual positions. Manual editing remains available afterwards. **Carregar diagramação salva (JSON)** restores the resulting positions and styles through the existing format; artwork and recipient text remain separate.

**Exibir mapa de ocupação** shows texture/edge occupancy and composition envelopes only in the interface. Diagnostics flag overlap, margins and background contrast below the configurable size-based references (4.5:1 small, 3:1 large). These conservative heuristics cannot recognize the meaning of illustrations: flat colored areas may be suitable for text, and a fragmented usable area may be rejected. Always review the PDF visually. Guides never enter PDF rendering.

Focused checks: `.\.venv\Scripts\python.exe -m pytest -q tests/test_adaptive.py`. Full regression remains an operator action: `.\.venv\Scripts\python.exe -m pytest -q`.



