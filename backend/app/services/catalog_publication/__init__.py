"""Read-only publication diagnostics for the customer-facing catalog.

A row being imported is not the same as a row being publishable. The public
catalog gates on brand and branch approval, brand activation, a stored branch
location, at least one confirmed opening-hours interval, an active menu chain
and an available branch price. When any of those is missing the customer sees an
empty result and nothing in the catalog explains why.

This package answers *why*: it reports, per branch, which publication
requirements are met and which are blocking, without writing anything. It is the
diagnostic counterpart to the review endpoints, which enforce the same rules.

* :func:`evaluate_branch` is a pure function over plain facts, so the rules can
  be tested exhaustively without a database.
* :func:`collect_readiness` reads the facts with `SELECT`s only.
"""

from app.services.catalog_publication.readiness import (
    BLOCKER_CODES,
    BranchPublicationFacts,
    BranchReadiness,
    CatalogReadiness,
    collect_readiness,
    evaluate_branch,
)

__all__ = [
    "BLOCKER_CODES",
    "BranchPublicationFacts",
    "BranchReadiness",
    "CatalogReadiness",
    "collect_readiness",
    "evaluate_branch",
]
