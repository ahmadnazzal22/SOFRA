"""PayTabs sandbox harness: guards, no-secret output and probe assertions.

Nothing here talks to PayTabs. The harness is exercised with a local stub, which
proves the orchestration and the refusal rules — not the provider contract.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "scripts"
    / "verify_paytabs_refund_sandbox.py"
)

FAKE_SECRET = "sk_FAKE_sandbox_secret_value_1234567890"
FAKE_PROFILE = "998877"


def _load_module():
    name = "sandbox_harness_under_test"
    spec = importlib.util.spec_from_file_location(name, SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolves string annotations through sys.modules.
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(name, None)
    return module


def _base_env(**overrides: str) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("PAYTABS_") and not key.startswith("SOFRA_PAYTABS")
    }
    env.pop("SOFRA_ENVIRONMENT", None)
    env.update(
        {
            "PAYTABS_ENABLED": "true",
            "PAYTABS_PROFILE_ID": FAKE_PROFILE,
            "PAYTABS_SERVER_KEY": FAKE_SECRET,
            "PAYTABS_REGION": "jordan",
            "PAYTABS_MODE": "sandbox",
        }
    )
    env.update(overrides)
    return env


def _run(args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=180,
        env=env,
    )


# ------------------------------------------------------------------ readiness
def test_check_reports_missing_variables_without_sending_anything() -> None:
    env = _base_env()
    for name in (
        "PAYTABS_ENABLED",
        "PAYTABS_PROFILE_ID",
        "PAYTABS_SERVER_KEY",
        "PAYTABS_REGION",
        "PAYTABS_MODE",
    ):
        env.pop(name, None)
    completed = _run(["--check"], env)
    assert completed.returncode == 2
    payload = json.loads(completed.stdout)
    assert payload["variables"]["PAYTABS_SERVER_KEY"] == "missing"
    assert payload["variables"]["PAYTABS_MODE"] == "missing"


def test_check_never_prints_a_secret_or_profile_value() -> None:
    completed = _run(["--check"], _base_env())
    assert completed.returncode == 0
    combined = completed.stdout + completed.stderr
    assert FAKE_SECRET not in combined
    assert FAKE_PROFILE not in combined
    payload = json.loads(completed.stdout)
    assert payload["variables"]["PAYTABS_SERVER_KEY"] == "set"


# -------------------------------------------------------------------- refusals
def test_refuses_without_an_explicit_sandbox_confirmation() -> None:
    completed = _run(
        ["--sale-reference", "TST-SALE-0001"], _base_env()
    )
    assert completed.returncode == 2
    assert "confirm-sandbox" in completed.stderr


def test_refuses_a_non_sandbox_mode() -> None:
    completed = _run(
        ["--confirm-sandbox", "--sale-reference", "TST-SALE-0001"],
        _base_env(PAYTABS_MODE="live"),
    )
    assert completed.returncode == 2
    assert "PAYTABS_MODE" in completed.stderr


def test_refuses_in_a_production_environment() -> None:
    completed = _run(
        ["--confirm-sandbox", "--sale-reference", "TST-SALE-0001"],
        _base_env(SOFRA_ENVIRONMENT="production"),
    )
    assert completed.returncode == 2
    assert "sandbox-only" in completed.stderr


def test_refuses_without_a_sale_reference() -> None:
    completed = _run(["--confirm-sandbox"], _base_env())
    assert completed.returncode == 2
    assert "sale-reference" in completed.stderr


def test_refuses_an_amount_above_the_sandbox_ceiling() -> None:
    completed = _run(
        [
            "--confirm-sandbox",
            "--sale-reference",
            "TST-SALE-0001",
            "--amount",
            "250.000",
        ],
        _base_env(),
    )
    assert completed.returncode == 2
    assert "between" in completed.stderr


def test_refuses_a_non_iso_currency() -> None:
    completed = _run(
        [
            "--confirm-sandbox",
            "--sale-reference",
            "TST-SALE-0001",
            "--currency",
            "DINARS",
        ],
        _base_env(),
    )
    assert completed.returncode == 2
    assert "three-letter" in completed.stderr


def test_refuses_an_unparseable_amount() -> None:
    completed = _run(
        [
            "--confirm-sandbox",
            "--sale-reference",
            "TST-SALE-0001",
            "--amount",
            "not-a-number",
        ],
        _base_env(),
    )
    assert completed.returncode == 2
    assert "invalid --amount" in completed.stderr


# ------------------------------------------------------------------ self-test
def test_self_test_runs_the_harness_offline() -> None:
    completed = _run(["--self-test"], _base_env())
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["passed"] is True
    assert payload["query_status"] == "succeeded"
    names = {check["name"] for check in payload["checks"]}
    assert {
        "create_returns_reference",
        "create_reference_differs_from_sale",
        "create_echoes_cart_id",
        "create_amount_matches",
        "create_currency_matches",
        "query_returns_same_reference",
        "query_echoes_cart_id",
        "query_status_definitive",
    } <= names
    assert FAKE_SECRET not in completed.stdout


# --------------------------------------------------------------- probe details
class _Provider:
    def __init__(self, **overrides) -> None:
        self.overrides = overrides
        self.calls: list[dict] = []
        self._cart_id = ""

    def refund_intent(
        self, *, provider_reference, amount, currency, reason="", cart_id=""
    ):
        from decimal import Decimal

        from app.services.payments import ProviderRefund

        self.calls.append({"sale": provider_reference, "cart_id": cart_id})
        self._cart_id = cart_id
        payload = {
            "provider_reference": "refund-ref-1",
            "status": "succeeded",
            "amount": Decimal(amount),
            "currency": currency,
            "original_reference": provider_reference,
            "cart_id": cart_id,
        }
        payload.update(self.overrides)
        return ProviderRefund(**payload)

    def get_refund(self, provider_reference: str):
        from app.services.payments import ProviderRefund

        payload = {
            "provider_reference": provider_reference,
            "status": self.overrides.get("status", "succeeded"),
            "amount": self.overrides.get("amount"),
            "currency": self.overrides.get("currency", "JOD"),
            "original_reference": "",
            "cart_id": self.overrides.get("cart_id", self._cart_id),
        }
        return ProviderRefund(**payload)


def test_probe_binds_the_cart_id_and_never_reports_the_key() -> None:
    from decimal import Decimal

    module = _load_module()
    provider = _Provider()
    result = module._probe(
        provider,
        sale_reference="TST-SALE-0001",
        amount=Decimal("1.000"),
        currency="JOD",
        reason="unit",
    )
    assert result["passed"] is True
    assert provider.calls[0]["cart_id"] == result["cart_id"]
    rendered = json.dumps(result)
    assert FAKE_SECRET not in rendered
    assert FAKE_PROFILE not in rendered


def test_probe_detects_a_cart_id_mismatch() -> None:
    from decimal import Decimal

    module = _load_module()
    provider = _Provider(cart_id="someone-elses-cart")
    result = module._probe(
        provider,
        sale_reference="TST-SALE-0001",
        amount=Decimal("1.000"),
        currency="JOD",
        reason="unit",
    )
    assert result["passed"] is False
    failed = {check["name"] for check in result["checks"] if not check["passed"]}
    assert failed == {"create_echoes_cart_id", "query_echoes_cart_id"}


def test_probe_rejects_a_pending_status_as_unproven() -> None:
    from decimal import Decimal

    module = _load_module()
    provider = _Provider(status="pending")
    result = module._probe(
        provider,
        sale_reference="TST-SALE-0001",
        amount=Decimal("1.000"),
        currency="JOD",
        reason="unit",
    )
    assert result["passed"] is False
    failed = {check["name"] for check in result["checks"] if not check["passed"]}
    assert failed == {"query_status_definitive"}


def test_probe_detects_a_reference_that_repeats_the_sale() -> None:
    from decimal import Decimal

    module = _load_module()
    provider = _Provider(provider_reference="TST-SALE-0001")
    result = module._probe(
        provider,
        sale_reference="TST-SALE-0001",
        amount=Decimal("0.500"),
        currency="JOD",
        reason="partial",
    )
    assert result["passed"] is False
    failed = {check["name"] for check in result["checks"] if not check["passed"]}
    assert "create_reference_differs_from_sale" in failed


def test_required_variables_include_the_declared_mode() -> None:
    module = _load_module()
    assert "PAYTABS_MODE" in module.REQUIRED_VARIABLES
    assert module.SANDBOX_MAX_AMOUNT == __import__("decimal").Decimal("5.000")


def test_script_does_not_reference_a_database() -> None:
    """The harness must not open a session: it proves the provider only."""
    source = SCRIPT.read_text(encoding="utf-8")
    for forbidden in ("create_engine", "sessionmaker", "get_db", "Session("):
        assert forbidden not in source


def test_script_is_importable_without_network() -> None:
    # Importing must not construct a provider or read a secret value.
    module = _load_module()
    assert module.DEFINITIVE_STATUSES == {"succeeded", "failed"}
    assert str(SCRIPT).endswith("verify_paytabs_refund_sandbox.py")


@pytest.mark.parametrize("environment", ["production", "prod", "PRODUCTION"])
def test_production_environments_are_always_refused(environment: str) -> None:
    completed = _run(
        ["--confirm-sandbox", "--sale-reference", "TST-SALE-0001"],
        _base_env(SOFRA_ENVIRONMENT=environment),
    )
    assert completed.returncode == 2


def test_probe_does_not_expose_database_handles() -> None:
    """Guard against a future edit that quietly gives the harness DB access."""
    module = _load_module()
    assert not hasattr(module, "create_engine")
    assert not hasattr(module, "Session")
    assert not hasattr(module, "get_session_factory")
