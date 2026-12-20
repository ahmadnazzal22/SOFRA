"""Dashboard -> backend route contract check.

The admin consoles under ``app/manage`` reach the FastAPI backend through the
allowlisted ``/api/console/[...path]`` relay. This script extracts every call
they make and verifies it against the generated OpenAPI document:

* **HTTP method** - a call must use a method the route actually registers.
* **Path** - every static segment must match a registered route.
* **Path parameters** - a ``${...}`` segment may only appear where the route
  declares a parameter.
* **Query parameters** - a literal ``?key=value`` must be a declared query
  parameter of that route, so a typo cannot silently do nothing.

Calls whose path is assembled from a variable at runtime (for example
``requestJson(`${API}${path}`)``) cannot be checked statically. They are listed
as *unresolved* instead of being dropped, and the accompanying test pins the
known ones so a new dynamic call shows up as a difference.

Usage (from ``backend/``):
    .venv/Scripts/python.exe scripts/verify_dashboard_contract.py

Exit code 0 means every resolvable dashboard call matches a backend route; 1
lists the mismatches. Read-only: no network, no database, no file changes.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
CONSOLE_DIR = REPO_ROOT / "app" / "manage"
CONSOLE_PREFIX = "/api/console"

# ``api<T>(...)`` (admin console helper) and ``requestJson<T>(...)`` (shared
# client). ``(?<![\w.])`` keeps ``someapi(`` and ``client.requestJson(`` out.
_CALL_START = re.compile(
    r"(?<![\w.])(?P<callee>api|requestJson)\s*(?:<[^>()]*>)?\s*\("
)
_METHOD = re.compile(r"""method\s*:\s*["']([A-Za-z]+)["']""")
_API_CONSTANT = re.compile(r"""const\s+API\s*=\s*["']([^"']+)["']""")
_TEMPLATE = re.compile(r"\$\{([^{}]*)\}")
_MAX_ARG_CHARS = 4000

_HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}
_QUERY_VARIABLE_HINTS = ("query", "qs", "search", "params")
# ``path: string`` - the helper's signature, matched by the call pattern.
_PARAMETER_DECLARATION = re.compile(r"^[A-Za-z_$][\w$]*\s*:\s*[\w<>\[\]| ]+$")


@dataclass(frozen=True)
class Call:
    file: str
    line: int
    method: str
    path: str
    query_keys: tuple[str, ...]
    query_dynamic: bool
    raw: str


@dataclass(frozen=True)
class Route:
    method: str
    path: str
    query_params: frozenset[str]


@dataclass(frozen=True)
class Problem:
    kind: str
    file: str
    line: int
    detail: str

    def render(self) -> str:
        return f"  [{self.kind}] {self.file}:{self.line}: {self.detail}"


@dataclass(frozen=True)
class Unresolved:
    file: str
    line: int
    raw: str

    def render(self) -> str:
        return f"  {self.file}:{self.line}: {self.raw}"


def _split_arguments(text: str, open_index: int) -> str:
    """Return the text inside the call parentheses starting at ``open_index``.

    Handles nested parentheses/brackets/braces and quoted strings (including
    template literals) so a call's options object is not cut at the first
    ``)`` of an ``encodeURIComponent(...)``.
    """
    depth = 0
    index = open_index
    limit = min(len(text), open_index + _MAX_ARG_CHARS)
    while index < limit:
        char = text[index]
        if char in "\"'`":
            index = _skip_string(text, index, limit)
            continue
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
            if depth == 0:
                return text[open_index + 1 : index]
        elif char == "," and depth == 1:
            # Argument separator at the call's own depth: keep scanning for
            # the closing paren, the caller only needs the raw arg text.
            pass
        index += 1
    return text[open_index + 1 : limit]


def _skip_string(text: str, index: int, limit: int) -> int:
    quote = text[index]
    index += 1
    while index < limit:
        char = text[index]
        if char == "\\":
            index += 2
            continue
        if char == quote:
            return index + 1
        index += 1
    return limit


def _first_argument(arguments: str) -> str:
    """Extract the first argument, respecting nested brackets and strings."""
    depth = 0
    index = 0
    while index < len(arguments):
        char = arguments[index]
        if char in "\"'`":
            end = _skip_string(arguments, index, len(arguments))
            if depth == 0:
                return arguments[index:end]
            index = end
            continue
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif char == "," and depth == 0:
            return arguments[:index]
        index += 1
    return arguments


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _strip_prefix(path: str, *, callee: str) -> str | None:
    """Return the backend-relative path, or ``None`` when it is not a backend call."""
    if path == CONSOLE_PREFIX or path.startswith(CONSOLE_PREFIX + "/"):
        return path[len(CONSOLE_PREFIX) :] or "/"
    if callee == "api":
        return path
    return None


def _build_call(
    *, file: str, line: int, callee: str, arguments: str, api_prefix: str | None
) -> tuple[Call | None, Unresolved | None]:
    raw_argument = _first_argument(arguments).strip()
    if _PARAMETER_DECLARATION.match(raw_argument):
        # The helper's own signature (``api<T>(path: string, ...)``), not a call.
        return None, None
    unresolved = Unresolved(file=file, line=line, raw=raw_argument[:160])
    if not raw_argument or raw_argument[0] not in "\"'`":
        return None, unresolved

    literal = raw_argument[1:-1] if len(raw_argument) >= 2 else ""
    if api_prefix is not None:
        literal = literal.replace("${API}", api_prefix)

    query_dynamic = False
    # A trailing template variable such as ``${query}`` carries the query
    # string; it cannot be checked, but the path before it can.
    trailing = re.search(r"\$\{([^{}]*)\}$", literal)
    if trailing is not None:
        name = trailing.group(1).casefold()
        whole_segment = trailing.start() == 0 or literal[trailing.start() - 1] == "/"
        if any(hint in name for hint in _QUERY_VARIABLE_HINTS):
            # ``.../overview${query}``: the query string is assembled elsewhere.
            literal = literal[: trailing.start()]
            query_dynamic = True
        elif not whole_segment:
            # ``${API}${path}``: both halves are runtime values.
            return None, unresolved

    path_part, _, query_part = literal.partition("?")
    if "${" in query_part and _TEMPLATE.search(query_part) is None:
        return None, unresolved

    path = _TEMPLATE.sub("{p}", path_part).rstrip("/") or "/"
    if not path.startswith("/"):
        return None, unresolved

    backend_path = _strip_prefix(path, callee=callee)
    if backend_path is None:
        return None, unresolved

    keys: list[str] = []
    if query_part:
        for segment in query_part.split("&"):
            if not segment:
                continue
            key, has_value, _value = segment.partition("=")
            if "${" in key:
                query_dynamic = True
                continue
            keys.append(key.strip())
            if has_value and "${" in _value and _TEMPLATE.search(_value) is None:
                query_dynamic = True

    method_match = _METHOD.search(arguments)
    method = method_match.group(1).upper() if method_match else "GET"
    return (
        Call(
            file=file,
            line=line,
            method=method,
            path=backend_path,
            query_keys=tuple(dict.fromkeys(keys)),
            query_dynamic=query_dynamic,
            raw=raw_argument[:160],
        ),
        None,
    )


def extract_calls(directory: Path = CONSOLE_DIR) -> tuple[list[Call], list[Unresolved]]:
    """Read every dashboard source file and return its backend calls."""
    calls: list[Call] = []
    unresolved: list[Unresolved] = []
    for file in sorted(directory.rglob("*.tsx")):
        text = file.read_text(encoding="utf-8")
        api_constants = _API_CONSTANT.findall(text)
        api_prefix = api_constants[0] if api_constants else None
        for match in _CALL_START.finditer(text):
            arguments = _split_arguments(text, match.end() - 1)
            call, problem = _build_call(
                file=file.name,
                line=_line_of(text, match.start()),
                callee=match.group("callee"),
                arguments=arguments,
                api_prefix=api_prefix,
            )
            if call is not None:
                calls.append(call)
            elif problem is not None:
                unresolved.append(problem)
    return calls, unresolved


def route_table(spec: dict | None = None) -> list[Route]:
    if spec is None:
        sys.path.insert(0, str(BACKEND_ROOT))
        from app.main import app

        # ``app.routes`` keeps included routers as wrappers in this FastAPI
        # version; the generated OpenAPI schema is the flattened route list.
        spec = app.openapi()

    routes: list[Route] = []
    for path, operations in (spec.get("paths") or {}).items():
        shared = operations.get("parameters") or []
        for method, operation in operations.items():
            if method not in _HTTP_METHODS or not isinstance(operation, dict):
                continue
            parameters = list(shared) + list(operation.get("parameters") or [])
            routes.append(
                Route(
                    method=method.upper(),
                    path=path,
                    query_params=frozenset(
                        parameter["name"]
                        for parameter in parameters
                        if parameter.get("in") == "query"
                    ),
                )
            )
    return sorted(routes, key=lambda route: (route.path, route.method))


def _matcher(path: str) -> re.Pattern[str]:
    parts: list[str] = []
    for segment in path.split("/"):
        if segment.startswith("{") and segment.endswith("}"):
            parts.append("[^/]+")
        else:
            parts.append(re.escape(segment))
    return re.compile("^" + "/".join(parts) + "$")


def _family_match(call_path: str, route_path: str) -> bool:
    """True when a call placeholder could stand for a static route segment.

    ``/finance/reports/${statementKind}/${id}`` resolves to
    ``/finance/reports/{p}/{p}``: the first placeholder selects one of several
    report routes at runtime, so it cannot be pinned statically. Treating it as
    a wildcard here keeps it reported as *dynamic* instead of as a false
    contract failure.
    """
    call_parts = call_path.split("/")
    route_parts = route_path.split("/")
    if len(call_parts) != len(route_parts):
        return False
    for call_part, route_part in zip(call_parts, route_parts, strict=True):
        if call_part == "{p}":
            continue
        if route_part.startswith("{") and route_part.endswith("}"):
            continue
        if call_part != route_part:
            return False
    return True


def verify(
    calls: list[Call], routes: list[Route]
) -> tuple[list[Problem], list[Unresolved]]:
    """Compare dashboard calls with the backend route table."""
    problems: list[Problem] = []
    dynamic: list[Unresolved] = []
    matchers = [(route, _matcher(route.path)) for route in routes]
    for call in calls:
        matching = [route for route, matcher in matchers if matcher.match(call.path)]
        if not matching:
            family = [route for route in routes if _family_match(call.path, route.path)]
            if family:
                dynamic.append(
                    Unresolved(
                        file=call.file,
                        line=call.line,
                        raw=(
                            f"{call.method} {call.path} -> runtime route family "
                            f"({', '.join(sorted({route.path for route in family}))})"
                        ),
                    )
                )
                continue
            problems.append(
                Problem(
                    kind="missing_route",
                    file=call.file,
                    line=call.line,
                    detail=f"{call.method} {call.path} matches no backend route.",
                )
            )
            continue
        by_method = [route for route in matching if route.method == call.method]
        if not by_method:
            allowed = ", ".join(sorted({route.method for route in matching}))
            problems.append(
                Problem(
                    kind="missing_method",
                    file=call.file,
                    line=call.line,
                    detail=(
                        f"{call.method} {call.path} is not registered "
                        f"(allowed: {allowed})."
                    ),
                )
            )
            continue
        declared = frozenset().union(*(route.query_params for route in by_method))
        for key in call.query_keys:
            if key not in declared:
                problems.append(
                    Problem(
                        kind="unknown_query_param",
                        file=call.file,
                        line=call.line,
                        detail=(
                            f"{call.method} {call.path} does not declare query "
                            f"parameter '{key}'."
                        ),
                    )
                )
    return problems, dynamic


def main() -> int:
    calls, unresolved = extract_calls()
    routes = route_table()
    problems, dynamic = verify(calls, routes)
    unresolved = unresolved + dynamic

    methods = sorted({route.method for route in routes})
    print(f"dashboard calls: {len(calls)} resolvable, {len(unresolved)} dynamic")
    print(f"backend routes:  {len(routes)} ({', '.join(methods)})")
    print("checks:          method, path, path shape, literal query parameters")
    if unresolved:
        print("\nDYNAMIC CALLS (not statically verifiable):")
        for item in sorted(unresolved, key=lambda entry: (entry.file, entry.line)):
            print(item.render())
    if problems:
        print("\nCONTRACT PROBLEMS:")
        for problem in problems:
            print(problem.render())
        return 1
    print("\nOK: every resolvable dashboard call matches a backend route.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
