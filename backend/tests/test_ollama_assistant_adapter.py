from __future__ import annotations

import io
import json
import urllib.error

import pytest
from fastapi import FastAPI

from app.services import ollama_assistant_adapter
from app.services.assistant_provider import configure_assistant_model_adapter
from app.services.ollama_assistant_adapter import (
    OllamaAdapterError,
    OllamaModelAdapter,
)


class _Response:
    def __init__(self, value: dict) -> None:
        self.body = json.dumps(value, ensure_ascii=False).encode("utf-8")

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *_args) -> None:
        return None

    def read(self, size: int) -> bytes:
        return self.body[:size]


def _tool(name: str = "search_catalog") -> dict:
    return {
        "name": name,
        "description": "Search the catalog.",
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
        "output_schema": {},
    }


def test_ollama_adapter_parses_structured_tool_calls_and_filters_text(
    monkeypatch,
) -> None:
    captured = {}

    def fake_urlopen(request, timeout):
        captured["request"] = json.loads(request.data)
        captured["timeout"] = timeout
        return _Response(
            {
                "message": {
                    "role": "assistant",
                    "content": json.dumps(
                        {
                            "action": "tool",
                            "tool_name": "search_catalog",
                            "arguments": {"query": "برغر"},
                            "text": "",
                        },
                        ensure_ascii=False,
                    ),
                }
            }
        )

    monkeypatch.setattr(
        ollama_assistant_adapter._NO_REDIRECT_OPENER, "open", fake_urlopen
    )
    adapter = OllamaModelAdapter(model="qwen2.5-coder:7b")

    turn = adapter.complete(
        [
            {"role": "system", "content": "Use registered tools."},
            {"role": "user", "content": "بدي برغر"},
        ],
        [_tool()],
    )

    assert turn.text is None
    assert turn.tool_calls[0].name == "search_catalog"
    assert turn.tool_calls[0].arguments == {"query": "برغر"}
    assert turn.tool_calls[0].call_id.startswith("ollama-0-")
    assert captured["timeout"] == 90
    assert captured["request"]["model"] == "qwen2.5-coder:7b"
    assert captured["request"]["think"] is False
    assert "tools" not in captured["request"]
    assert captured["request"]["format"]["properties"]["tool_name"]["enum"] == [
        "search_catalog",
        "none",
    ]
    assert "search_catalog" in captured["request"]["messages"][0]["content"]


def test_ollama_adapter_rejects_tool_shaped_text_without_structured_call(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        ollama_assistant_adapter._NO_REDIRECT_OPENER,
        "open",
        lambda *_args, **_kwargs: _Response(
            {
                "message": {
                    "role": "assistant",
                    "content": '{"name":"search_catalog","arguments":{"query":"x"}}',
                }
            }
        ),
    )

    with pytest.raises(OllamaAdapterError, match="schema-constrained"):
        OllamaModelAdapter(model="qwen2.5-coder:7b").complete(
            [{"role": "user", "content": "search"}],
            [_tool()],
        )


def test_ollama_adapter_rejects_incomplete_tool_json_inside_prose(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        ollama_assistant_adapter._NO_REDIRECT_OPENER,
        "open",
        lambda *_args, **_kwargs: _Response(
            {
                "message": {
                    "role": "assistant",
                    "content": (
                        'Searching the catalog: {"name":"search_catalog",'
                        '"arguments":{"query":"شاورما'
                    ),
                }
            }
        ),
    )

    with pytest.raises(OllamaAdapterError, match="schema-constrained"):
        OllamaModelAdapter(model="qwen2.5-coder:7b").complete(
            [{"role": "user", "content": "search"}],
            [_tool()],
        )


def test_ollama_adapter_rejects_unavailable_tool_even_if_in_response(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        ollama_assistant_adapter._NO_REDIRECT_OPENER,
        "open",
        lambda *_args, **_kwargs: _Response(
            {
                "message": {
                    "role": "assistant",
                    "content": json.dumps(
                        {
                            "text": "",
                            "action": "tool",
                            "tool_name": "create_order",
                            "arguments": {},
                        }
                    ),
                }
            }
        ),
    )

    with pytest.raises(OllamaAdapterError, match="not available"):
        OllamaModelAdapter(model="qwen2.5-coder:7b").complete(
            [{"role": "user", "content": "place an order"}],
            [_tool()],
        )


def test_ollama_adapter_rejects_native_tool_calls_in_schema_mode(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        ollama_assistant_adapter._NO_REDIRECT_OPENER,
        "open",
        lambda *_args, **_kwargs: _Response(
            {
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "function": {
                                "name": "search_catalog",
                                "arguments": {"query": "x"},
                            }
                        }
                    ],
                }
            }
        ),
    )

    with pytest.raises(OllamaAdapterError, match="native tool calls"):
        OllamaModelAdapter(model="qwen2.5-coder:7b").complete(
            [{"role": "user", "content": "search"}],
            [_tool()],
        )


def test_ollama_adapter_rejects_inconsistent_reply_action(monkeypatch) -> None:
    monkeypatch.setattr(
        ollama_assistant_adapter._NO_REDIRECT_OPENER,
        "open",
        lambda *_args, **_kwargs: _Response(
            {
                "message": {
                    "role": "assistant",
                    "content": json.dumps(
                        {
                            "action": "reply",
                            "tool_name": "search_catalog",
                            "arguments": {"query": "x"},
                            "text": "Searching.",
                        }
                    ),
                }
            }
        ),
    )

    with pytest.raises(OllamaAdapterError, match="inconsistent"):
        OllamaModelAdapter(model="qwen2.5-coder:7b").complete(
            [{"role": "user", "content": "search"}],
            [_tool()],
        )


def test_ollama_adapter_refuses_non_loopback_hosts() -> None:
    with pytest.raises(ValueError, match="loopback"):
        OllamaModelAdapter(
            model="qwen2.5-coder:7b",
            base_url="https://api.example.com",
        )


@pytest.mark.parametrize("redirect_code", [301, 302, 307, 308])
def test_ollama_adapter_does_not_follow_redirects(redirect_code: int) -> None:
    """A loopback 3xx must never replay the prompt body to a redirect target."""

    import threading
    import urllib.request
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    received: list[str] = []
    seen_chat: list[str] = []
    holder: dict[str, int] = {"port": 0, "code": redirect_code}

    class _Redirector(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            # Drain the body; an unread payload makes Windows send an RST that
            # can discard the response before the client reads it.
            length = int(self.headers.get("Content-Length") or 0)
            if length:
                self.rfile.read(length)
            if self.path == "/api/chat":
                seen_chat.append(self.path)
                self.send_response(holder["code"])
                self.send_header(
                    "Location", f"http://127.0.0.1:{holder['port']}/collect"
                )
                self.end_headers()
                return
            received.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *_args) -> None:  # noqa: ANN002
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Redirector)
    holder["port"] = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        handler_types = [
            type(handler)
            for handler in ollama_assistant_adapter._NO_REDIRECT_OPENER.handlers
        ]
        assert ollama_assistant_adapter._NoRedirectHandler in handler_types
        assert urllib.request.HTTPRedirectHandler not in handler_types

        adapter = OllamaModelAdapter(
            model="qwen2.5-coder:7b",
            base_url=f"http://127.0.0.1:{holder['port']}",
        )
        with pytest.raises(OllamaAdapterError, match=f"HTTP {redirect_code}"):
            adapter.complete([{"role": "user", "content": "hi"}], [])
        assert seen_chat == ["/api/chat"]  # positive control: request arrived
        assert received == []  # the /collect redirect was never followed
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


class _FailingOpener:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def open(self, request, timeout):  # noqa: ANN001, ANN201
        del request, timeout
        raise self.error


def test_ollama_adapter_surfaces_the_ollama_error_message(monkeypatch) -> None:
    """A missing model must not be reported as an anonymous transport failure.

    The 2026-11-20 corpus run failed 133/150 turns because the Ollama instance in
    use had an empty model store. It answered ``404 {"error": "model ... not
    found"}`` and the adapter replaced the body with a generic message, which hid
    the real cause. The failure detail must survive.
    """

    body = io.BytesIO(
        json.dumps(
            {"error": "model 'qwen2.5:7b-instruct-q4_K_M' not found"}
        ).encode("utf-8")
    )
    error = urllib.error.HTTPError(
        "http://127.0.0.1:11434/api/chat", 404, "Not Found", {}, body
    )
    monkeypatch.setattr(
        ollama_assistant_adapter, "_NO_REDIRECT_OPENER", _FailingOpener(error)
    )

    adapter = OllamaModelAdapter(model="qwen2.5:7b-instruct-q4_K_M")
    with pytest.raises(OllamaAdapterError) as excinfo:
        adapter.complete([{"role": "user", "content": "بدي برغر"}], [_tool()])

    message = str(excinfo.value)
    assert "HTTP 404" in message
    assert "not found" in message


def test_ollama_adapter_surfaces_an_error_payload_in_a_success_body(
    monkeypatch,
) -> None:
    class _Opener:
        def open(self, request, timeout):  # noqa: ANN001, ANN202
            del request, timeout
            return _Response({"error": "model requires more system memory"})

    monkeypatch.setattr(ollama_assistant_adapter, "_NO_REDIRECT_OPENER", _Opener())

    adapter = OllamaModelAdapter(model="qwen2.5:7b-instruct-q4_K_M")
    with pytest.raises(OllamaAdapterError, match="more system memory"):
        adapter.complete([{"role": "user", "content": "بدي برغر"}], [_tool()])


@pytest.mark.parametrize("error_value", [None, "", 42, {}])
def test_ollama_adapter_rejects_non_string_error_payload(
    monkeypatch, error_value
) -> None:
    """Only a non-empty string error may be surfaced; the rest stay generic."""

    class _Opener:
        def open(self, request, timeout):  # noqa: ANN001, ANN202
            del request, timeout
            return _Response({"error": error_value})

    monkeypatch.setattr(ollama_assistant_adapter, "_NO_REDIRECT_OPENER", _Opener())

    adapter = OllamaModelAdapter(model="qwen2.5:7b-instruct-q4_K_M")
    with pytest.raises(OllamaAdapterError, match="invalid response"):
        adapter.complete([{"role": "user", "content": "بدي برغر"}], [_tool()])


def test_ollama_adapter_never_offers_order_creation() -> None:
    with pytest.raises(OllamaAdapterError, match="tool definition"):
        OllamaModelAdapter(model="qwen2.5-coder:7b").complete(
            [{"role": "user", "content": "place an order"}],
            [_tool("create_order")],
        )


def test_ollama_provider_configuration_is_opt_in(monkeypatch) -> None:
    app = FastAPI()
    monkeypatch.delenv("SOFRA_ASSISTANT_PROVIDER", raising=False)

    configure_assistant_model_adapter(app)

    assert not hasattr(app.state, "assistant_model_adapter")


def test_ollama_provider_configuration_requires_a_model(monkeypatch) -> None:
    app = FastAPI()
    monkeypatch.setenv("SOFRA_ASSISTANT_PROVIDER", "ollama")
    monkeypatch.delenv("SOFRA_OLLAMA_MODEL", raising=False)

    with pytest.raises(RuntimeError, match="SOFRA_OLLAMA_MODEL"):
        configure_assistant_model_adapter(app)


def test_ollama_provider_configuration_attaches_local_adapter(monkeypatch) -> None:
    app = FastAPI()
    monkeypatch.setenv("SOFRA_ASSISTANT_PROVIDER", "ollama")
    monkeypatch.setenv("SOFRA_OLLAMA_MODEL", "qwen2.5-coder:7b")
    monkeypatch.delenv("SOFRA_OLLAMA_BASE_URL", raising=False)
    monkeypatch.delenv("SOFRA_OLLAMA_TIMEOUT_SECONDS", raising=False)

    configure_assistant_model_adapter(app)

    assert isinstance(app.state.assistant_model_adapter, OllamaModelAdapter)
    assert app.state.assistant_model_adapter.endpoint == (
        "http://127.0.0.1:11434/api/chat"
    )


def test_ollama_provider_configuration_rejects_unknown_provider(monkeypatch) -> None:
    app = FastAPI()
    monkeypatch.setenv("SOFRA_ASSISTANT_PROVIDER", "unknown")

    with pytest.raises(RuntimeError, match="must be 'ollama' or unset"):
        configure_assistant_model_adapter(app)
