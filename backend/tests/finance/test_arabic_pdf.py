"""Evidence for searchable Arabic RTL finance PDFs.

The Playwright fallback is used because WeasyPrint's native Pango/GLib stack is
unavailable on the approved Windows host. These tests prove the PDF contains
real Unicode Arabic (not presentation forms, replacement marks or `?`).
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from app.services.finance import pdf as pdf_module
from app.services.finance.pdf import (
    ArabicPdfError,
    build_arabic_html,
    render_arabic_pdf,
)
from app.services.finance.reports import (
    REPORT_LABELS_AR,
    REPORT_TITLES_AR,
    FinanceReports,
)

COLUMNS = ["account", "name", "debit", "credit", "net"]


def _rows(count: int = 120) -> list[dict[str, str]]:
    return [
        {
            "account": f"حساب-{index:03d}",
            "name": "إيرادات المبيعات",
            "debit": "12.500",
            "credit": "0.000",
            "net": "12.500",
        }
        for index in range(count)
    ]


def test_arabic_html_uses_rtl_unicode_and_embedded_font() -> None:
    html = build_arabic_html(
        REPORT_TITLES_AR["trial-balance"],
        _rows(2),
        COLUMNS,
        labels=REPORT_LABELS_AR,
    )
    assert '<html lang="ar" dir="rtl">' in html
    assert "direction: rtl" in html
    assert "thead { display: table-header-group; }" in html
    assert "@font-face" in html
    assert "data:font/ttf;base64," in html
    assert REPORT_TITLES_AR["trial-balance"] in html
    assert REPORT_LABELS_AR["account"] in html
    assert "إيرادات المبيعات" in html


def test_arabic_pdf_is_multipage_and_text_is_searchable() -> None:
    pypdf = pytest.importorskip("pypdf", reason="PDF text extraction needs pypdf")
    pdf = FinanceReports.pdf_export("trial-balance", _rows(), COLUMNS)
    assert pdf.startswith(b"%PDF-")

    reader = pypdf.PdfReader(io.BytesIO(pdf))
    assert len(reader.pages) >= 3
    text = "\n".join(page.extract_text() or "" for page in reader.pages)

    assert REPORT_TITLES_AR["trial-balance"] in text
    assert REPORT_LABELS_AR["account"] in text
    assert REPORT_LABELS_AR["debit"] in text
    assert "إيرادات المبيعات" in text
    assert "\ufffd" not in text
    assert "\x00" not in text
    assert not any("\ufb50" <= char <= "\ufdff" for char in text)
    assert "?" not in text

    font_names = {
        str(font.get("/BaseFont"))
        for page in reader.pages
        for font in (page.get("/Resources", {}).get("/Font", {}) or {}).values()
    }
    assert any("Amiri-Regular" in name for name in font_names)
    assert any("Amiri-Bold" in name for name in font_names)


def test_font_licence_is_self_hosted() -> None:
    fonts = Path(pdf_module.__file__).resolve().parents[2] / "assets" / "fonts"
    assert (fonts / "Amiri-Regular.ttf").is_file()
    assert (fonts / "Amiri-Bold.ttf").is_file()
    assert (fonts / "Amiri-OFL.txt").is_file()
    assert "SIL OPEN FONT LICENSE" in (fonts / "Amiri-OFL.txt").read_text(
        encoding="utf-8"
    ).upper()


def test_renderer_fails_closed_without_node(monkeypatch) -> None:
    monkeypatch.setattr(pdf_module.shutil, "which", lambda _name: None)
    with pytest.raises(ArabicPdfError, match="Node.js"):
        render_arabic_pdf("ميزان المراجعة", _rows(1), COLUMNS)
