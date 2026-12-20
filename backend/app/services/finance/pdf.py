"""Arabic RTL PDF rendering for finance reports.

WeasyPrint is the researched primary engine, but it requires native Pango/GLib
libraries that are not present on the approved Windows host. This module uses
the documented Playwright Chromium fallback with self-hosted SIL OFL Amiri
fonts: unlike Noto Sans Arabic in Chromium, Amiri preserves real Unicode
letters in the PDF ToUnicode map so the report stays searchable.
"""

from __future__ import annotations

import base64
import json
import shutil
import subprocess
from html import escape
from pathlib import Path
from typing import Any, Mapping, Sequence

_ASSETS = Path(__file__).resolve().parents[2] / "assets"
_FONT_REGULAR = _ASSETS / "fonts" / "Amiri-Regular.ttf"
_FONT_BOLD = _ASSETS / "fonts" / "Amiri-Bold.ttf"
_RENDERER = _ASSETS / "pdf" / "render.js"


class ArabicPdfError(RuntimeError):
    """The Arabic PDF engine or its approved font is unavailable."""


def _font_url(path: Path) -> str:
    if not path.is_file():
        raise ArabicPdfError(f"Arabic font is missing: {path}")
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:font/ttf;base64,{encoded}"


def _cell(value: object, *, numeric: bool = False) -> str:
    text = escape(str(value if value is not None else ""))
    if numeric:
        return f'<td class="numeric"><bdi>{text}</bdi></td>'
    return f"<td>{text}</td>"


def build_arabic_html(
    title: str,
    rows: Sequence[Mapping[str, Any]],
    columns: Sequence[str],
    *,
    labels: Mapping[str, str] | None = None,
) -> str:
    """Build the print HTML used by both the PDF renderer and visual checks."""
    headings = labels or {column: column for column in columns}
    header = "".join(
        f'<th scope="col">{escape(str(headings.get(column, column)))}</th>'
        for column in columns
    )
    body_rows = []
    for row in rows:
        cells = "".join(
            _cell(
                row.get(column, ""), numeric=column not in {"name", "account", "actor"}
            )
            for column in columns
        )
        body_rows.append(f"<tr>{cells}</tr>")
    table_body = "".join(body_rows) or (
        f'<tr><td colspan="{len(columns)}">لا توجد بيانات</td></tr>'
    )

    html = f"""<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<style>
@font-face {{
  font-family: "Amiri";
  src: url("{_font_url(_FONT_REGULAR)}") format("truetype");
  font-weight: 400;
  font-style: normal;
  font-display: block;
}}
@font-face {{
  font-family: "Amiri";
  src: url("{_font_url(_FONT_BOLD)}") format("truetype");
  font-weight: 700;
  font-style: normal;
  font-display: block;
}}
@page {{
  size: A4;
  margin: 16mm 12mm 18mm;
  @bottom-center {{
    content: "صفحة " counter(page) " من " counter(pages);
    font-family: "Amiri", serif;
    font-size: 8pt;
    color: #555;
  }}
}}
* {{ box-sizing: border-box; }}
html, body {{
  direction: rtl;
  font-family: "Amiri", serif;
  color: #17212b;
  margin: 0;
}}
h1 {{ font-size: 17pt; margin: 0 0 3mm; text-align: right; font-weight: 700; }}
p.meta {{ font-size: 8pt; color: #5b6570; margin: 0 0 5mm; text-align: right; }}
table {{ width: 100%; border-collapse: collapse; direction: rtl; }}
thead {{ display: table-header-group; }}
th, td {{ border: 1px solid #c8d0d8; padding: 1.6mm 2mm; font-size: 8.5pt; }}
th {{ background: #eef3f7; text-align: right; font-weight: 700; }}
td.numeric {{ direction: ltr; text-align: right; unicode-bidi: isolate; }}
tr {{ break-inside: avoid; page-break-inside: avoid; }}
</style>
</head>
<body>
  <h1>{escape(title)}</h1>
  <p class="meta">تقرير مالي — نص عربي قابل للبحث — خط Amiri مرخّص OFL</p>
  <table>
    <thead><tr>{header}</tr></thead>
    <tbody>{table_body}</tbody>
  </table>
</body>
</html>"""
    return html


def render_arabic_pdf(
    title: str,
    rows: Sequence[Mapping[str, Any]],
    columns: Sequence[str],
    *,
    labels: Mapping[str, str] | None = None,
) -> bytes:
    """Render an Arabic RTL, multi-page, searchable finance report."""
    node = shutil.which("node")
    if node is None:
        raise ArabicPdfError("Node.js is required for the Arabic PDF renderer.")
    if not _RENDERER.is_file():
        raise ArabicPdfError(f"PDF renderer is missing: {_RENDERER}")

    html = build_arabic_html(title, rows, columns, labels=labels)
    payload = json.dumps({"html": html}, ensure_ascii=False).encode("utf-8")
    try:
        result = subprocess.run(
            [node, str(_RENDERER)],
            input=payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=90,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ArabicPdfError(f"Arabic PDF renderer failed: {exc}") from exc
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace").strip()[-2000:]
        raise ArabicPdfError(
            f"Arabic PDF renderer exited {result.returncode}: {detail}"
        )
    if not result.stdout.startswith(b"%PDF-"):
        raise ArabicPdfError("Renderer did not return a PDF document.")
    return result.stdout
