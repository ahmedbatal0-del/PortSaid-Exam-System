# Arabic PDF rendering

The answer-sheet PDF renderer uses **Noto Naskh Arabic** with Arabic glyph shaping and Unicode bidirectional reordering before drawing text with ReportLab.

## Runtime requirements

- Install the Debian package `fonts-noto-core` in the backend image/runtime.
- Install the pinned Python dependencies in `backend/requirements.txt`: `arabic-reshaper` and `python-bidi`.
- The default font path is `/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf`. Set `ARABIC_FONT_PATH` if the font is installed elsewhere.
- The font is distributed under the SIL Open Font License (OFL); use the package-provided license and notices when redistributing the runtime image.

## Validation

The PDF template tests verify Arabic shaping and that a generated answer sheet embeds a TrueType font. CI installs `fonts-noto-core` before running the Python test suite.

These automated checks confirm font embedding and text shaping, not final visual quality on every printer or PDF viewer. Before operational use, inspect rendered pages at 100% and print a sample on the actual scanner/printer paper stock.
