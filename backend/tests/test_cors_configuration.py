"""CORS origin configuration: exact origins only, empty by default.

The browser normally talks to the same-origin Next.js BFF, so CORS is
off unless the operator explicitly lists origins for direct-API
clients (e.g. the Flutter web build on GitHub Pages). Wildcards must
never be honored, especially with credentialed requests.
"""

from app.main import _cors_origins


def test_cors_origins_empty_by_default(monkeypatch):
    monkeypatch.delenv("SOFRA_CORS_ORIGINS", raising=False)
    assert _cors_origins() == []


def test_cors_origins_parses_exact_list(monkeypatch):
    monkeypatch.setenv(
        "SOFRA_CORS_ORIGINS",
        "https://ahmadnazzal22.github.io, https://app.example.com ",
    )
    assert _cors_origins() == [
        "https://ahmadnazzal22.github.io",
        "https://app.example.com",
    ]


def test_cors_origins_rejects_wildcard(monkeypatch):
    monkeypatch.setenv("SOFRA_CORS_ORIGINS", "*,https://app.example.com")
    assert _cors_origins() == ["https://app.example.com"]
