"""Repair first-party Markdown encoding and exact stale references.

Windows PowerShell 5.1 used the system ANSI code page (windows-1256) when the
reconciliation script read UTF-8 files without a BOM, and wrote UTF-8 with a
BOM. This pass restores correct Unicode, removes BOMs, fixes the literal
backtick inserted before duration suffixes, and applies the small set of
context-aware replacements that the PowerShell reconciler could not match
because of non-ASCII delimiters. It touches only first-party report Markdown.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(r"C:\dev\SOFRA")

# Classic cp1252/cp1256 double-encoding sequences seen in the reports.
MOJIBAKE = {
    "\u00e2\u20ac\u201a": "\u201a",
    "\u00e2\u20ac\u201e": "\u201e",
    "\u00e2\u20ac\u2026": "\u2026",
    "\u00e2\u20ac\u2020": "\u2020",
    "\u00e2\u20ac\u2021": "\u2021",
    "\u00e2\u20ac\u02c6": "\u02c6",
    "\u00e2\u20ac\u2030": "\u2030",
    "\u00e2\u20ac\u0160": "\u0160",
    "\u00e2\u20ac\u2039": "\u2039",
    "\u00e2\u20ac\u0152": "\u0152",
    "\u00e2\u20ac\u017d": "\u017d",
    "\u00e2\u20ac\u2018": "\u2018",
    "\u00e2\u20ac\u2019": "\u2019",
    "\u00e2\u20ac\u201c": "\u201c",
    "\u00e2\u20ac\u201d": "\u201d",
    "\u00e2\u20ac\u2022": "\u2022",
    "\u00e2\u20ac\u2013": "\u2013",
    "\u00e2\u20ac\u2014": "\u2014",
    "\u00e2\u20ac\u02dc": "\u02dc",
    "\u00e2\u20ac\u2122": "\u2122",
    "\u00e2\u20ac\u0161": "\u0161",
    "\u00e2\u20ac\u203a": "\u203a",
    "\u00e2\u20ac\u0153": "\u0153",
    "\u00e2\u20ac\u017e": "\u017e",
    "\u00e2\u20ac\u0178": "\u0178",
    "\u00e2\u20ac\u00a6": "\u2026",
    "\u00c2\u00a0": "\u00a0",
    "\u00c2\u00a7": "\u00a7",
    "\u0622\u00a7": "\u00a7",
    "\u0622\u00a0": "\u00a0",
    # cp1252-decoded UTF-8 symbol bytes.
    "\u00e2\u2020\u2019": "\u2192",
    "\u00e2\u0153\u2013": "\u2716",
    "\u00e2\u2030\u00a0": "\u2260",
    # Windows-1256-decoded Arabic UTF-8 text.
    "\u0623\u2014": "\u00d7",
}

# Exact cp1256/cp1252 double-decoded Arabic fragments found in browser evidence.
ARABIC_MOJIBAKE = {
    "\u0637\u00b3\u0638\u0688\u0638\u067e\u0637\u00b1\u0637\u00a9": "\u0633\u064f\u0641\u0631\u0629",
    "\u0637\u00a7\u0638\u201e\u0638\u2026\u0637\u00a7\u0638\u201e\u0638\u0679": "\u0627\u0644\u0645\u0627\u0644\u064a",
    "\u0637\u00a7\u0637\u06be\u0637\u00ac\u0637\u00a7\u0638\u2021\u0637\u00a7\u0637\u06be": "\u0627\u062a\u062c\u0627\u0647\u0627\u062a",
    "\u0637\u00a7\u0638\u201e\u0638\u067e\u0637\u06be\u0637\u00b1\u0637\u00a9": "\u0627\u0644\u0641\u062a\u0631\u0629",
    "\u0638\u2026\u0638\u2020": "\u0645\u0646",
    "\u0637\u00a7\u0638\u201e\u0637\u00af\u0638\u067e\u0637\u06be\u0637\u00b1": "\u0627\u0644\u062f\u0641\u062a\u0631",
    "\u0637\u00a7\u0638\u201e\u0638\u2026\u0637\u00b3\u0637\u06be\u0637\u00ad\u0638\u201a\u0638\u201a\u0637\u00a7\u0637\u06be": "\u0627\u0644\u0645\u0633\u062a\u062d\u0642\u0642\u0627\u062a",
    "\u0637\u00ad\u0637\u00b3\u0637\u00a8": "\u062d\u0633\u0628",
    "\u0637\u00a7\u0638\u201e\u0637\u00b7\u0637\u00b1\u0638\u067e": "\u0627\u0644\u0637\u0631\u0641",
    "\u0637\u00a7\u0638\u201e\u0638\u2026\u0637\u00b1\u0638\u0192\u0637\u00b2": "\u0627\u0644\u0645\u0631\u0643\u0632",
    "\u0622\u00b7": "\u00b7",
}

# cp1252 reverse mapping: E2 80 93 (en dash) decoded as " and E2 80 94
# (em dash) decoded as ". The first pass turned those mojibake sequences into
# U+201C/U+201D; these files had no legitimate quote characters, so restore
# the intended dashes in exactly this explicit file set.
DASH_FIX_FILES = {
    "FINANCIAL_AUDIT_INVENTORY.md",
    "FINANCIAL_CORE_READINESS_REPORT.md",
    "FINANCIAL_E2E_TEST_REPORT.md",
    "FINANCIAL_TECHNOLOGY_RESEARCH.md",
    "KORSERA_FINANCIAL_SYSTEM_FINAL_REPORT.md",
    "KORSERA_PHASE_9_BLOCKER_RESOLUTION_REPORT.md",
    "KORSERA_PHASE_9_FINAL_ACCEPTANCE_REPORT.md",
    "KORSERA_PHASE_9_FINAL_CLOSURE_EVIDENCE.md",
    "KORSERA_PHASE_9_FINAL_DELIVERY_INDEX.md",
    "KORSERA_QUALITY_TOOLS_INSTALLATION_REPORT.md",
    "KORSERA_SECURITY_SCAN_REPORT.md",
    "KORSERA_UNIFIED_QUALITY_GATE_REPORT.md",
    "PHASE9_EVIDENCE_PACKAGE_SOURCE.md",
}

FINAL_LOG = "quality/reports/final-gate-run-after-all-fixes.log"
OLD_LOG = "quality/reports/final-gate-run.log"


def repair_text(text: str, name: str) -> tuple[str, list[str]]:
    notes: list[str] = []
    for bad, good in MOJIBAKE.items():
        n = text.count(bad)
        if n:
            text = text.replace(bad, good)
            notes.append(f"mojibake {bad.encode('unicode_escape').decode()} -> {good.encode('unicode_escape').decode()} x{n}")

    for bad, good in ARABIC_MOJIBAKE.items():
        n = text.count(bad)
        if n:
            text = text.replace(bad, good)
            notes.append(f"arabic mojibake x{n}")

    # A previous pass mapped this sequence to a dagger; the intended symbol is
    # "not equal" (the random test port is explicitly not 55620).
    n = text.count("random port \u2020")
    if n:
        text = text.replace("random port \u2020", "random port \u2260")
        notes.append(f"random-port dagger-to-not-equal x{n}")

    # Final authoritative working-tree recount. Preserve 253 as history in the
    # progression sentence, but update current claims to 255.
    current_count_replacements = {
        "Working tree:** 253 entries": "Working tree:** 255 entries",
        (
            "255 entries, all uncommitted/untracked (final recount after the final "
            "completion drive)"
        ): (
            "255 entries (35 modified, 1 deleted, 219 untracked; final recount "
            "after gate/report reconciliation; `quality/reports/` is ignored)"
        ),
        (
            "Working tree:** 253 uncommitted/untracked entries (final recount after "
            "the final completion drive; the increase from 252 is the additive "
            "top-level `KORSERA_PHASE_9_USER_ACTION_CHECKLIST.md`)"
        ): (
            "Working tree:** 255 entries (35 modified, 1 deleted, 219 untracked; "
            "final recount after gate/report reconciliation; `quality/reports/` is "
            "ignored)"
        ),
        "reports **253 entries**": "reports **255 entries**",
        "reports **255 entries**, all uncommitted/untracked.": "reports **255 entries** (35 modified, 1 deleted, 219 untracked).",
        "(253 entries at the final recount)": "(255 entries at the final recount)",
        (
            "→ 253 (the final completion drive's top-level "
            "`KORSERA_PHASE_9_USER_ACTION_CHECKLIST.md`; `quality/evidence/` and "
            "`quality/reports/` are already-collapsed untracked directories, so the "
            "new files inside them do not further raise the count)."
        ): (
            "→ 253 (the final completion drive's top-level "
            "`KORSERA_PHASE_9_USER_ACTION_CHECKLIST.md`) → 255 (final gate/report "
            "reconciliation; `quality/evidence/` is a collapsed untracked directory "
            "and `quality/reports/` is ignored, so new files there do not raise the "
            "count)."
        ),
    }
    for old, new in current_count_replacements.items():
        n = text.count(old)
        if n:
            text = text.replace(old, new)
            notes.append(f"working-tree count x{n}")

    if name in DASH_FIX_FILES:
        n1 = text.count("\u201c")
        n2 = text.count("\u201d")
        if n1 or n2:
            text = text.replace("\u201c", "\u2013").replace("\u201d", "\u2014")
            notes.append(f"quote-to-dash {n1}/{n2}")

    # Reconciler emitted ``87.83`s``-style artifacts: a literal backtick before
    # the s suffix of a measured duration. Only digit + backtick + s.
    text, n = re.subn(r"(\d)`s\b", r"\1s", text)
    if n:
        notes.append(f"duration backtick x{n}")

    if name == "KORSERA_PHASE_9_FINAL_ACCEPTANCE_REPORT.md":
        old = "final gate lists 33 tests in 9 files"
        if old in text:
            text = text.replace(old, "final gate lists 34 tests in 9 files")
            notes.append("acceptance playwright count")
        old = "`" + OLD_LOG + "`"
        if old in text:
            text = text.replace(old, "`" + FINAL_LOG + "`")
            notes.append("acceptance final log path")

    if name == "KORSERA_PHASE_9_FINAL_CLOSURE_EVIDENCE.md":
        old = "| 33 tests in 9 files (new synthetic spec included) |"
        if old in text:
            text = text.replace(old, "| 34 tests in 9 files (new synthetic spec included) |")
            notes.append("closure playwright inventory")
        old = "| `" + OLD_LOG + "` |"
        if old in text:
            text = text.replace(old, "| `" + FINAL_LOG + "` |")
            notes.append("closure orchestration log path")
        old = "Playwright `33 tests in 9 files` | `" + OLD_LOG + "`, `gate-01\u202627-*.log` |"
        if old in text:
            text = text.replace(
                old,
                "Playwright `34 tests in 9 files` | `"
                + FINAL_LOG
                + "`, `gate-01...28-*.log` |",
            )
            notes.append("closure final summary row")

    if name == "KORSERA_PHASE_9_FINAL_DELIVERY_INDEX.md":
        old = "see `" + OLD_LOG + "` and closure evidence \u00a79 | `" + OLD_LOG + "`, `gate-01\u202627-*.log` |"
        if old in text:
            text = text.replace(
                old,
                "see `"
                + FINAL_LOG
                + "` and closure evidence \u00a79 | `"
                + FINAL_LOG
                + "`, `gate-01...28-*.log` |",
            )
            notes.append("delivery index gate row")

    if name == "FINANCIAL_TECHNOLOGY_UPGRADE_RESEARCH.md":
        old = (
            "`npm audit --json` exit 1 with 7 moderate dev-only transitive advisories "
            "(`minimatch` \u2192 `@typescript-eslint/*` \u2192 `typescript-eslint`), "
            "left un-fixed to avoid an unauthorized bulk update."
        )
        if old in text:
            text = text.replace(
                old,
                "initial `npm audit --json` exit 1 with 7 moderate dev-only transitive "
                "advisories (`minimatch` \u2192 `@typescript-eslint/*` \u2192 "
                "`typescript-eslint`); final exit 0 / 0 vulnerabilities after the pinned "
                "`typescript-eslint@8.73.0` override, without an unauthorized bulk update.",
            )
            notes.append("upgrade research audit history")

    return text, notes


def main() -> None:
    files = sorted(ROOT.glob("*.md")) + sorted((ROOT / "quality" / "evidence").glob("*.md"))
    changed = 0
    for path in files:
        raw = path.read_bytes()
        had_bom = raw.startswith(b"\xef\xbb\xbf")
        text = raw.decode("utf-8-sig")
        fixed, notes = repair_text(text, path.name)
        if fixed != text or had_bom:
            path.write_bytes(fixed.encode("utf-8"))
            changed += 1
            if had_bom:
                notes.append("BOM removed")
            print(f"{path.relative_to(ROOT)}: " + ("; ".join(notes) if notes else "BOM removed"))
    print(f"FILES_CHANGED={changed}")


if __name__ == "__main__":
    main()
