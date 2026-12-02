# Template format, version 1

Templates and data are UTF-8 JSON files. Templates use a root object with:

| Property | Meaning |
| --- | --- |
| `version` | Integer `1` |
| `page_mm` | `[297, 210]`, A4 landscape |
| `safe_area_mm` | `[left, top, width, height]`, contained in the page |
| `background_fit` | `contain` (default) or `cover` |
| `fonts` | Optional mapping from ReportLab font alias to external TTF path, relative to the template file; absolute paths also work locally |
| `fields` | Nonempty list of text or signature objects |

Each field defines `type` (`text` or `signature`), `key` (data lookup), `x_mm`, `y_mm`, `width_mm`, `font`, `font_size`, optional `min_font_size`, `color` (`#RRGGBB`) and `align` (`left`, `center`, `right`; default center).

Coordinates reference the top-left corner of the field box. X is always its left edge, including centered and right-aligned fields. Font sizes and `leading` are in **points**. `leading` is the distance between successive baselines; default is 1.3 times the fitted size. Text Y is the top of its font ascent. Explicit `\n` in a JSON string starts a new line. Fitting measures the widest line. Automatic wrapping is not implemented.

Signatures also define `role_key` and optional `role_size` (points, default 9). Y locates the signature rule. Reserve clear space above it for handwriting. Name and role appear below the rule; both must fit on one line. Name size may shrink within its configured range; role size remains fixed. Baseline geometry uses the font descent to validate the lower safe boundary.

The data file is an independent object mapping keys to nonempty strings. It can be reused with any compatible template; extra keys are ignored. Missing keys, unsupported glyphs and overflow cause explicit errors. Fields must fit horizontally and vertically within the safe area. Independent field collision detection is reserved for a future editor.

Built-ins such as `Times-Roman`, `Times-Bold` and `Helvetica` require no font assets. To use your own licensed font, add `"fonts": {"MyFont": "../assets/fonts/my-font.ttf"}` and select `"font": "MyFont"` in fields. The font is embedded in the PDF. No external font is redistributed by this project.

The rendering API accepts `Template.load(path)`, a data dictionary, a PDF output path and an optional background path / fit override. It returns the PDF and preview paths. This boundary allows future CSV/TXT adapters and a UI without changing composition logic.

## Independent signature roles (optional extension)

A signature may include `role_style`, a text style object with `x_mm`, `y_mm`, `width_mm`, `font`, `font_size`, and optional `min_font_size`, `color`, `align` and `leading`. The engine renders `role_key` using these independent coordinates; role Y is the top of the text ascent. Without `role_style`, the existing role positioning and `role_size` behavior are preserved. The editor adds this optional object when opening an older template. Exported layouts retain version 1 and load in the updated CLI as well as the editor.
