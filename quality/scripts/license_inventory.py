"""Generate a reproducible production-license inventory from installed metadata."""

from __future__ import annotations

import json
import re
import tomllib
from collections import defaultdict
from importlib.metadata import PackageNotFoundError, distribution, distributions
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORT_DIR = ROOT / "quality" / "reports"


def normalize_license(raw: str | None) -> str:
    text = " ".join((raw or "").split())
    if not text:
        return "UNKNOWN"
    lowered = text.lower()
    if lowered.startswith("the mit license") or lowered == "mit":
        return "MIT"
    if lowered.startswith("apache license"):
        return "Apache-2.0"
    if "bsd license" in lowered and "3-clause" not in lowered:
        return "BSD-3-Clause"
    return text if len(text) <= 120 else text[:117] + "..."


def classifier_license(dist: object) -> str:
    classifiers = [
        value
        for key, value in dist.metadata.items()  # type: ignore[attr-defined]
        if key == "Classifier"
    ]
    joined = " ".join(classifiers).lower()
    if "apache software license" in joined:
        return "Apache-2.0"
    if "mit license" in joined:
        return "MIT"
    if "bsd license" in joined:
        return "BSD-3-Clause"
    return "UNKNOWN"


def node_licenses() -> list[dict[str, str]]:
    lock = json.loads((ROOT / "package-lock.json").read_text(encoding="utf-8"))
    packages: list[dict[str, str]] = []
    for install_path, info in lock.get("packages", {}).items():
        if not install_path or info.get("dev"):
            continue
        name = info.get("name") or install_path.split("node_modules/")[-1]
        version = info.get("version", "")
        license_value = info.get("license")
        package_json = ROOT / "node_modules" / install_path / "package.json"
        if package_json.is_file():
            installed = json.loads(package_json.read_text(encoding="utf-8"))
            license_value = installed.get("license") or license_value
        packages.append(
            {
                "name": name,
                "version": version,
                "license": normalize_license(license_value),
                "ecosystem": "npm",
            }
        )
    return packages


def python_production_names() -> set[str]:
    pyproject = tomllib.loads((ROOT / "backend" / "pyproject.toml").read_text("utf-8"))
    direct = [
        re.split(r"[<>=!~\[;]", requirement, maxsplit=1)[0].strip()
        for requirement in pyproject["project"]["dependencies"]
    ]
    resolved: set[str] = set()
    pending = list(direct)
    while pending:
        name = pending.pop()
        canonical = name.lower().replace("_", "-")
        if canonical in resolved:
            continue
        resolved.add(canonical)
        try:
            dist = distribution(name)
        except PackageNotFoundError:
            continue
        for requirement in dist.requires or []:
            child = re.split(r"[<>=!~\[;]", requirement, maxsplit=1)[0].strip()
            child_canonical = child.lower().replace("_", "-")
            if child_canonical not in resolved:
                pending.append(child)
    return resolved


def python_licenses(names: set[str]) -> list[dict[str, str]]:
    packages: list[dict[str, str]] = []
    for dist in distributions():
        name = (dist.metadata.get("Name") or "").lower().replace("_", "-")
        if name not in names:
            continue
        license_value = normalize_license(
            dist.metadata.get("License-Expression") or dist.metadata.get("License")
        )
        if license_value == "UNKNOWN":
            license_value = classifier_license(dist)
        packages.append(
            {
                "name": dist.metadata.get("Name") or name,
                "version": dist.version,
                "license": license_value,
                "ecosystem": "python",
            }
        )
    return packages


def main() -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    names = python_production_names()
    packages = node_licenses() + python_licenses(names)
    packages.sort(key=lambda item: (item["ecosystem"], item["name"].lower()))

    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for package in packages:
        grouped[package["license"]].append(package)

    payload = {
        "scope": "production dependencies only (npm dev=false; Python runtime closure)",
        "package_count": len(packages),
        "licenses": {
            license_name: {
                "count": len(items),
                "packages": [f"{item['ecosystem']}:{item['name']}@{item['version']}" for item in items],
            }
            for license_name, items in sorted(grouped.items())
        },
    }
    (REPORT_DIR / "license-inventory.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    lines = [
        "# Production License Inventory",
        "",
        f"Scope: {payload['scope']}.",
        f"Packages: {payload['package_count']}.",
        "",
        "| License expression | Count | Example packages |",
        "|---|---:|---|",
    ]
    for license_name, data in payload["licenses"].items():
        examples = ", ".join(data["packages"][:3])
        lines.append(f"| {license_name} | {data['count']} | {examples} |")
    (REPORT_DIR / "license-inventory.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    print(f"LICENSE_PACKAGES={payload['package_count']}")
    print(f"LICENSE_GROUPS={len(payload['licenses'])}")


if __name__ == "__main__":
    main()
