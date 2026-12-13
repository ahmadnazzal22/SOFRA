"""Regression guards for runtime-resolvable finance type annotations."""

from typing import get_type_hints

from app.services.finance.service import FinanceService


def test_handle_webhook_annotations_are_resolvable() -> None:
    """A missing typing import used to make get_type_hints raise NameError."""
    hints = get_type_hints(FinanceService.handle_webhook)
    assert "handler" in hints
    assert "adapter" in hints
    assert "provider_code" in hints
