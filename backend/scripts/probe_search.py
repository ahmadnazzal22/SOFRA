"""Probe the running backend's catalog search with real UTF-8 Arabic queries."""

from __future__ import annotations

import json

import httpx

BASE = "http://127.0.0.1:8001"

with httpx.Client(base_url=BASE, timeout=30) as client:
    branches = client.get("/branches", params={"limit": 5}).json()
    print("branches:", len(branches), branches[0]["name"] if branches else None)

    for query in (
        "شاورما",
        "شورما",
        "بيتزا",
        "بيتزا مارغريتا",
        "مارجريتا",
        "برغر",
        "همبرغر",
        "burger",
    ):
        response = client.get("/catalog/search", params={"q": query, "limit": 5})
        payload = response.json()
        names = [row["item_name"] for row in payload.get("results", [])]
        print(f"{query!r} -> {response.status_code} {len(names)} {names[:3]}")
        if payload.get("detail"):
            print("   detail:", json.dumps(payload["detail"], ensure_ascii=False))
