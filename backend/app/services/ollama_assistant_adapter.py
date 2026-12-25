from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any, Literal
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.services.assistant_runtime import (
    AssistantModelToolCall,
    AssistantModelTurn,
)
from app.services.assistant_errors import (
    AssistantProviderError,
    AssistantProviderTransientError,
)

_ALLOWED_TOOL_NAMES = frozenset(
    {"search_catalog", "search_restaurants", "check_delivery", "track_order"}
)
_MODEL_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024


class _StructuredTurn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal["tool", "reply"]
    tool_name: str = Field(min_length=1, max_length=64)
    arguments: dict[str, Any]
    text: str = Field(max_length=4000)


class OllamaAdapterError(AssistantProviderError):
    pass


class OllamaModelAdapter:
    def __init__(
        self,
        *,
        model: str,
        base_url: str = "http://127.0.0.1:11434",
        timeout_seconds: float = 90,
    ) -> None:
        if not _MODEL_PATTERN.fullmatch(model):
            raise ValueError("SOFRA_OLLAMA_MODEL must be a valid model tag.")
        if not 1 <= timeout_seconds <= 180:
            raise ValueError("Ollama timeout must be between 1 and 180 seconds.")

        parsed_url = urlsplit(base_url)
        if (
            parsed_url.scheme != "http"
            or parsed_url.hostname not in {"localhost", "127.0.0.1", "::1"}
            or parsed_url.username is not None
            or parsed_url.password is not None
            or parsed_url.path not in {"", "/"}
            or parsed_url.query
            or parsed_url.fragment
        ):
            raise ValueError("Ollama must use a loopback HTTP address.")
        try:
            port = parsed_url.port
        except ValueError as error:
            raise ValueError("Ollama base URL has an invalid port.") from error
        if port == 0:
            raise ValueError("Ollama base URL has an invalid port.")

        self.model = model
        self.model_name = model
        self.provider_name = "ollama"
        self.timeout_seconds = timeout_seconds
        self.endpoint = f"http://{parsed_url.netloc}/api/chat"

    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        context: Any | None = None,
    ) -> AssistantModelTurn:
        del context
        ollama_tools = self._tools_for_ollama(tools)
        request_payload = {
            "model": self.model,
            "messages": self._messages_for_ollama(messages, ollama_tools),
            "format": self._response_schema(ollama_tools),
            "stream": False,
            "keep_alive": "2m",
            "think": False,
            "options": {"temperature": 0, "num_predict": 512},
        }
        request = urllib.request.Request(
            self.endpoint,
            data=json.dumps(request_payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(
                request, timeout=self.timeout_seconds
            ) as response:
                body = response.read(_MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as error:
            error.close()
            if error.code == 429 or error.code >= 500:
                raise AssistantProviderTransientError(
                    f"Ollama returned HTTP {error.code}."
                ) from None
            raise OllamaAdapterError(
                f"Ollama returned HTTP {error.code}."
            ) from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise AssistantProviderTransientError(
                "Ollama could not complete the local model request."
            ) from None

        if len(body) > _MAX_RESPONSE_BYTES:
            raise OllamaAdapterError("Ollama response exceeded the size limit.")
        try:
            payload = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise OllamaAdapterError("Ollama returned invalid JSON.") from None
        if not isinstance(payload, dict) or "error" in payload:
            raise OllamaAdapterError("Ollama returned an invalid response.")
        message = payload.get("message")
        if not isinstance(message, dict):
            raise OllamaAdapterError("Ollama response did not contain a message.")

        content = message.get("content", "")
        if not isinstance(content, str):
            raise OllamaAdapterError("Ollama response content was invalid.")
        if message.get("tool_calls", []):
            raise OllamaAdapterError(
                "Ollama returned native tool calls instead of "
                "schema-constrained output."
            )

        try:
            structured_turn = _StructuredTurn.model_validate_json(content)
        except (ValidationError, ValueError):
            raise OllamaAdapterError(
                "Ollama returned invalid schema-constrained assistant output."
            ) from None

        allowed_tool_names = {tool["function"]["name"] for tool in ollama_tools}
        if structured_turn.action == "reply":
            if (
                structured_turn.tool_name != "none"
                or structured_turn.arguments
                or not structured_turn.text.strip()
            ):
                raise OllamaAdapterError(
                    "Ollama returned an inconsistent assistant action."
                )
            return AssistantModelTurn(text=structured_turn.text)
        if structured_turn.tool_name not in allowed_tool_names:
            raise OllamaAdapterError(
                "Ollama requested a tool that is not available."
            )

        return AssistantModelTurn(
            text=structured_turn.text or None,
            tool_calls=[
                AssistantModelToolCall(
                    call_id=f"ollama-0-{uuid4().hex}",
                    name=structured_turn.tool_name,
                    arguments=structured_turn.arguments,
                )
            ],
        )

    @staticmethod
    def _messages_for_ollama(
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        converted = []
        for message in messages:
            role = message.get("role")
            content = message.get("content", "")
            if role in {"system", "user"}:
                if not isinstance(content, str):
                    raise OllamaAdapterError("Assistant message content was invalid.")
                converted.append({"role": role, "content": content})
            elif role == "assistant":
                if not isinstance(content, str):
                    raise OllamaAdapterError("Assistant message content was invalid.")
                calls = message.get("tool_calls", [])
                if not isinstance(calls, list):
                    raise OllamaAdapterError("Assistant tool history was invalid.")
                converted_calls = []
                for call in calls:
                    name = call.get("name") if isinstance(call, dict) else None
                    arguments = (
                        call.get("arguments") if isinstance(call, dict) else None
                    )
                    if name not in _ALLOWED_TOOL_NAMES or not isinstance(
                        arguments, dict
                    ):
                        raise OllamaAdapterError(
                            "Assistant tool history contained an invalid call."
                        )
                    converted_calls.append(
                        {
                            "type": "function",
                            "function": {"name": name, "arguments": arguments},
                        }
                    )
                converted.append(
                    {
                        "role": role,
                        "content": content,
                        "tool_calls": converted_calls,
                    }
                )
            elif role == "tool":
                name = message.get("name")
                if (
                    name not in _ALLOWED_TOOL_NAMES
                    or not isinstance(content, str)
                ):
                    raise OllamaAdapterError("Assistant tool result was invalid.")
                converted.append(
                    {"role": "tool", "tool_name": name, "content": content}
                )
            else:
                raise OllamaAdapterError("Assistant message role was invalid.")
        tool_guidance = (
            "Return exactly one JSON object with the fields `action`, `tool_name`, "
            "`arguments`, and `text`. For a tool call, set action to `tool`, select "
            "one listed name, and put the validated input fields in arguments. "
            "For a normal answer or clarification, set action to `reply`, "
            "tool_name to `none`, and arguments to an empty object. For a menu-item "
            "request, including an intent to order, call search_catalog before "
            "answering and preserve the item in the user's original script. "
            "If the user has not identified any food item or category, do not "
            "search for generic words such as 'one'; ask what item they mean. "
            "For a delivery check, ask for missing branch or location data instead "
            "of guessing. Never create or claim to have created an order. "
            "Available read-only tools and input schemas: "
            + json.dumps(tools, ensure_ascii=False, separators=(",", ":"))
        )
        if converted and converted[0]["role"] == "system":
            converted[0]["content"] += "\n\n" + tool_guidance
        else:
            converted.insert(0, {"role": "system", "content": tool_guidance})
        return converted

    @staticmethod
    def _tools_for_ollama(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        converted = []
        for tool in tools:
            name = tool.get("name")
            description = tool.get("description")
            schema = tool.get("input_schema")
            if (
                name not in _ALLOWED_TOOL_NAMES
                or not isinstance(description, str)
                or not isinstance(schema, dict)
            ):
                raise OllamaAdapterError("Assistant tool definition was invalid.")
            converted.append(
                {
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": description,
                        "parameters": schema,
                    },
                }
            )
        return converted

    @staticmethod
    def _response_schema(tools: list[dict[str, Any]]) -> dict[str, Any]:
        tool_names = [tool["function"]["name"] for tool in tools]
        return {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["tool", "reply"]},
                "tool_name": {
                    "type": "string",
                    "enum": [*tool_names, "none"],
                },
                "arguments": {
                    "type": "object",
                    "additionalProperties": True,
                },
                "text": {"type": "string"},
            },
            "required": ["action", "tool_name", "arguments", "text"],
            "additionalProperties": False,
        }
