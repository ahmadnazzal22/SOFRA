"""Build and validate the Phase 9 evidence PDF package (local, read-only).

Uses the already-proven local Node + Playwright Chromium renderer and the
self-hosted SIL OFL Amiri font. This is the requested evidence PDF package;
it is NOT gate blocker B8 (production PDF runtime packaging in the backend
image), which remains BLOCKED.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import subprocess
from pathlib import Path

import markdown
from pypdf import PdfReader

ROOT = Path(r"C:\dev\SOFRA")
REPORTS = ROOT / "quality" / "reports"
EVIDENCE = ROOT / "quality" / "evidence"
NODE = Path(r"C:\Program Files\nodejs\node.exe")
RENDERER = ROOT / "backend" / "app" / "assets" / "pdf" / "render.js"
FONT = ROOT / "backend" / "app" / "assets" / "fonts" / "Amiri-Regular.ttf"

SOURCES = [
    "KORSERA_PHASE_9_BLOCKER_RESOLUTION_REPORT.md",
    "KORSERA_PHASE_9_FINAL_DELIVERY_INDEX.md",
    "KORSERA_PHASE_9_FINAL_ACCEPTANCE_REPORT.md",
    "KORSERA_PHASE_9_FINAL_CLOSURE_EVIDENCE.md",
    "KORSERA_UNIFIED_QUALITY_GATE_REPORT.md",
    "KORSERA_SECURITY_SCAN_REPORT.md",
    "KORSERA_FINANCIAL_SYSTEM_FINAL_REPORT.md",
    "KORSERA_DEPENDENCY_AND_LICENSE_AUDIT.md",
    "KORSERA_QUALITY_TOOLS_RESEARCH.md",
    "KORSERA_QUALITY_TOOLS_INSTALLATION_REPORT.md",
    "quality/evidence/PROVIDER_SECRET_INVENTORY.md",
    "quality/evidence/ACCOUNTANT_REVIEW_PACK.md",
]

SECRET_PATTERNS = [
    r"(?i)password\s*[=:]",
    r"(?i)api[_-]?key\s*[=:]",
    r"AKIA[0-9A-Z]{16}",
    r"-----BEGIN .*PRIVATE KEY-----",
    r"Bearer\s+[A-Za-z0-9._-]{20,}",
    r"sk-[A-Za-z0-9]{20,}",
]


def main() -> int:
    missing = [s for s in SOURCES if not (ROOT / s).is_file()]
    if missing:
        print("PDF_PACKAGE=FAIL missing sources: " + ", ".join(missing))
        return 1

    font_b64 = base64.b64encode(FONT.read_bytes()).decode("ascii")
    sections = [
        "# KORSERA Phase 9 — Evidence Package",
        "",
        "**Scope:** local, read-only package of Phase 9 reports and hand-off documents. "
        "No real secret, production data or unverified result is included.",
        "",
        "**Important:** this package does not close gate blocker B8 "
        "(`production PDF runtime packaging`). It uses the already-proven local "
        "Node + Chromium + embedded Amiri path and changes no runtime or image.",
        "",
        "## Source manifest",
        "",
        "| # | Source | SHA-256 (first 16) |",
        "|---:|---|---|",
    ]
    for index, source in enumerate(SOURCES, 1):
        digest = hashlib.sha256((ROOT / source).read_bytes()).hexdigest()
        sections.append(f"| {index} | `{source}` | `{digest[:16]}` |")

    for source in SOURCES:
        sections.extend(["", "---", "", (ROOT / source).read_text(encoding="utf-8")])

    manifest_md = "\n".join(sections)
    manifest_path = EVIDENCE / "PHASE9_EVIDENCE_PACKAGE_SOURCE.md"
    manifest_path.write_text(manifest_md, encoding="utf-8")

    body_html = markdown.markdown(
        manifest_md, extensions=["tables", "fenced_code", "toc"]
    )
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><style>
@font-face{{font-family:Amiri;src:url(data:font/ttf;base64,{font_b64}) format('truetype')}}
@page{{size:A4;margin:16mm 12mm 18mm}}
body{{font-family:Amiri,serif;font-size:8.5pt;line-height:1.35;color:#111}}
h1,h2,h3{{page-break-after:avoid}}
table{{border-collapse:collapse;width:100%;font-size:7pt;page-break-inside:auto}}
tr{{page-break-inside:avoid}} th,td{{border:1px solid #ccd;padding:3px;vertical-align:top;text-align:left}}
pre{{white-space:pre-wrap;word-break:break-word;background:#f5f5f5;padding:6px;font-size:7pt}}
code{{font-family:Consolas,monospace}}
</style></head><body>{body_html}</body></html>"""

    pdf_path = REPORTS / "PHASE9_EVIDENCE_PACKAGE.pdf"
    rendered = subprocess.run(
        [str(NODE), str(RENDERER)],
        input=json.dumps({"html": html}, ensure_ascii=False).encode("utf-8"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    pdf_path.write_bytes(rendered.stdout)

    reader = PdfReader(str(pdf_path))
    text = "\n".join((page.extract_text() or "") for page in reader.pages)
    headers_present = all(
        source.split("/")[-1].removesuffix(".md")[:22] in text for source in SOURCES[:4]
    )
    secret_hits = {
        pattern: re.findall(pattern, text)
        for pattern in SECRET_PATTERNS
        if re.search(pattern, text)
    }
    validation = {
        "pdf": "quality/reports/PHASE9_EVIDENCE_PACKAGE.pdf",
        "sourceManifest": "quality/evidence/PHASE9_EVIDENCE_PACKAGE_SOURCE.md",
        "bytes": len(rendered.stdout),
        "pages": len(reader.pages),
        "extractedCharacters": len(text),
        "tableCount": body_html.count("<table>"),
        "expectedHeadingFragmentsPresent": headers_present,
        "sourceCount": len(SOURCES),
        "markdownLinks": len(re.findall(r"\[[^\]]+\]\([^)]+\)", manifest_md)),
        "secretPatternHits": secret_hits,
        "b8ProductionRuntimeClaim": "NOT MADE",
    }
    (REPORTS / "pdf-package-validation.json").write_text(
        json.dumps(validation, indent=2), encoding="utf-8"
    )

    ok = (
        rendered.stdout.startswith(b"%PDF-")
        and len(reader.pages) > 0
        and len(text) > 1000
        and headers_present
        and not secret_hits
    )
    print("PDF_PACKAGE=" + ("PASS" if ok else "FAIL"))
    print(json.dumps(validation, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
