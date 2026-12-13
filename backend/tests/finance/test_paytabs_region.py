"""PayTabs region resolution: explicit hosts only, no automatic fallback.

A wrong region would send payments and refunds to the wrong gateway profile, so
an empty or unrecognised ``PAYTABS_REGION`` must fail closed. These tests need no
network: they only resolve configuration.
"""

from __future__ import annotations

import pytest

from app.services import payments

SUPPORTED = {
    "jordan": "https://secure-jordan.paytabs.com",
    "sa": "https://secure.paytabs.sa",
    "uae": "https://secure.paytabs.com",
    "egypt": "https://secure-egypt.paytabs.com",
    "global": "https://secure-global.paytabs.com",
}


def _configure(monkeypatch: pytest.MonkeyPatch, region: str | None) -> None:
    monkeypatch.setenv("PAYTABS_ENABLED", "true")
    monkeypatch.setenv("PAYTABS_PROFILE_ID", "123456")
    monkeypatch.setenv("PAYTABS_SERVER_KEY", "local-server-key")
    if region is None:
        monkeypatch.delenv("PAYTABS_REGION", raising=False)
    else:
        monkeypatch.setenv("PAYTABS_REGION", region)


@pytest.mark.parametrize(("region", "host"), sorted(SUPPORTED.items()))
def test_each_supported_region_has_its_own_host(
    monkeypatch: pytest.MonkeyPatch, region: str, host: str
) -> None:
    _configure(monkeypatch, region)
    assert payments._paytabs_host() == host


def test_region_is_normalised_for_case_and_whitespace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure(monkeypatch, "  Jordan \n")
    assert payments._paytabs_host() == SUPPORTED["jordan"]


@pytest.mark.parametrize(
    "region",
    ["", "   ", "jo", "amman", "jordanx", "jordan-sandbox", "مصر", "2026"],
)
def test_unknown_or_unset_region_fails_closed(
    monkeypatch: pytest.MonkeyPatch, region: str
) -> None:
    """No fallback to ``jordan``: the value is rejected instead."""
    _configure(monkeypatch, region)
    with pytest.raises(payments.PaymentProviderNotConfigured) as error:
        payments._paytabs_host()
    message = str(error.value)
    assert "PAYTABS_REGION" in message
    # The rejection lists the supported values rather than echoing configuration.
    for name in SUPPORTED:
        assert name in message
    assert "jordanx" not in message


def test_missing_region_is_rejected_not_defaulted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure(monkeypatch, None)
    with pytest.raises(payments.PaymentProviderNotConfigured):
        payments._paytabs_host()


def test_provider_uses_the_configured_region(monkeypatch: pytest.MonkeyPatch) -> None:
    _configure(monkeypatch, "sa")
    provider = payments.PayTabsPaymentProvider()
    assert provider.host == SUPPORTED["sa"]
    assert provider.server_key == "local-server-key"


@pytest.mark.parametrize("region", ["", "mars", "jordan1"])
def test_provider_construction_refuses_an_unusable_region(
    monkeypatch: pytest.MonkeyPatch, region: str
) -> None:
    _configure(monkeypatch, region)
    with pytest.raises(payments.PaymentProviderNotConfigured):
        payments.PayTabsPaymentProvider()


@pytest.mark.parametrize("region", ["", "mars"])
def test_get_payment_provider_refuses_an_unusable_region(
    monkeypatch: pytest.MonkeyPatch, region: str
) -> None:
    _configure(monkeypatch, region)
    with pytest.raises(payments.PaymentProviderNotConfigured):
        payments.get_payment_provider()


def test_region_map_has_no_implicit_default_entry() -> None:
    """The mapping only holds explicit regions; there is no ``default`` key."""
    assert set(payments.PAYTABS_REGION_HOSTS) == set(SUPPORTED)
    assert "default" not in payments.PAYTABS_REGION_HOSTS
