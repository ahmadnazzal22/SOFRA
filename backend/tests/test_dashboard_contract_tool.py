"""Tests for ``scripts/verify_dashboard_contract.py``.

The tool exists to catch a dashboard call that the backend does not serve, so
the tests feed it deliberately broken calls (wrong method, unknown path, typo in
a query parameter, parameter in a static segment) and assert each one is
reported. A final check runs the tool against the repository itself.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1] / "scripts" / "verify_dashboard_contract.py"
)


@pytest.fixture(scope="module")
def contract():
    spec = importlib.util.spec_from_file_location("verify_dashboard_contract", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolve their module through sys.modules during exec.
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return module


def _routes(contract) -> list:
    return [
        contract.Route(
            method="GET", path="/admin/brands", query_params=frozenset()
        ),
        contract.Route(
            method="POST", path="/admin/brands", query_params=frozenset()
        ),
        contract.Route(
            method="PATCH",
            path="/admin/brands/{brand_id}",
            query_params=frozenset(),
        ),
        contract.Route(
            method="GET",
            path="/admin/source-imports/{batch_id}/items",
            query_params=frozenset({"restaurant_id", "limit", "offset"}),
        ),
        contract.Route(
            method="GET",
            path="/finance/reports/restaurant/{store_id}",
            query_params=frozenset(),
        ),
    ]


def _call(contract, **overrides):
    values = {
        "file": "test.tsx",
        "line": 1,
        "method": "GET",
        "path": "/admin/brands",
        "query_keys": (),
        "query_dynamic": False,
        "raw": "",
    }
    values.update(overrides)
    return contract.Call(**values)


def test_matching_call_has_no_problem(contract) -> None:
    problems, dynamic = contract.verify(
        [_call(contract)], _routes(contract)
    )
    assert problems == []
    assert dynamic == []


def test_wrong_method_is_reported(contract) -> None:
    problems, _ = contract.verify(
        [_call(contract, method="PUT")], _routes(contract)
    )
    assert [problem.kind for problem in problems] == ["missing_method"]
    assert "GET, POST" in problems[0].detail


def test_unknown_path_is_reported(contract) -> None:
    problems, _ = contract.verify(
        [_call(contract, path="/admin/brandz")], _routes(contract)
    )
    assert [problem.kind for problem in problems] == ["missing_route"]


def test_unknown_query_parameter_is_reported(contract) -> None:
    problems, _ = contract.verify(
        [
            _call(
                contract,
                path="/admin/source-imports/{p}/items",
                query_keys=("limit", "limt"),
            )
        ],
        _routes(contract),
    )
    assert [problem.kind for problem in problems] == ["unknown_query_param"]
    assert "'limt'" in problems[0].detail


def test_parameter_in_static_segment_is_dynamic_not_a_failure(contract) -> None:
    problems, dynamic = contract.verify(
        [
            _call(
                contract,
                path="/finance/reports/{p}/{p}",
            )
        ],
        _routes(contract),
    )
    assert problems == []
    assert len(dynamic) == 1
    assert "runtime route family" in dynamic[0].raw


def test_extracts_method_parameters_and_query_keys(contract, tmp_path) -> None:
    console = tmp_path / "manage"
    console.mkdir()
    (console / "screen.tsx").write_text(
        """
const API = "/api/console/finance";
async function api<T>(path: string, options: ApiOptions = {}): Promise<T> {}
export function Screen() {
  api<Brand[]>("/admin/brands");
  api<Brand>("/admin/brands", { method: "POST", body });
  requestJson<Collection>(`${API}/journal?limit=50`);
  requestJson<Statement>(`${API}/reports/overview${query}`);
  requestJson<void>(`${API}${path}`, { method: "PATCH" });
  api(`/admin/brands/${brand.id}/review?x=1`);
}
""",
        encoding="utf-8",
    )

    calls, unresolved = contract.extract_calls(console)
    by_method = {(call.path, call.method): call for call in calls}

    assert (call.path for call in calls)
    assert by_method[("/admin/brands", "GET")].query_keys == ()
    assert by_method[("/admin/brands", "POST")].query_keys == ()
    assert by_method[("/finance/journal", "GET")].query_keys == ("limit",)
    assert by_method[("/finance/reports/overview", "GET")].query_dynamic is True
    assert by_method[("/admin/brands/{p}/review", "GET")].query_keys == ("x",)

    methods = sorted(call.method for call in calls if call.path == "/admin/brands")
    assert methods == ["GET", "POST"]

    # `${API}${path}` cannot be resolved and must be surfaced, not dropped.
    assert [entry.raw for entry in unresolved] == ["`${API}${path}`"]


def test_repository_calls_all_match_backend_routes(contract) -> None:
    calls, unresolved = contract.extract_calls()
    problems, dynamic = contract.verify(calls, contract.route_table())

    assert problems == [], "\n".join(problem.render() for problem in problems)
    # Guard against the extractor silently matching nothing.
    assert len(calls) >= 55

    # Calls assembled at runtime are allowed, but only at these known sites.
    # The contract is keyed by the call expression, not its line number, so
    # unrelated UI edits cannot turn a valid dynamic call into a false failure.
    known = {
        ("admin-console.tsx", "path"),
        ("finance-command-center.tsx", "`${API}${path}`"),
        (
            "finance-command-center.tsx",
            "GET /finance/reports/{p}/{p} -> runtime route family "
            "(/finance/reports/courier/{courier_id}, "
            "/finance/reports/customer/{customer_id}, "
            "/finance/reports/restaurant/{store_id})",
        ),
    }
    seen = {(entry.file, entry.raw) for entry in [*unresolved, *dynamic]}
    assert seen == known
