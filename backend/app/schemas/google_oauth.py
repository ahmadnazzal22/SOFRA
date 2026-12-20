from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class GoogleExchangeRequest(BaseModel):
    """The BFF's callback payload.

    ``state`` is validated by the BFF against its HttpOnly cookie; it is echoed
    here only so a mismatch is visible in server logs and never silently
    ignored.
    """

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=2048)
    code_verifier: str = Field(min_length=43, max_length=128)
    redirect_uri: str = Field(min_length=1, max_length=512)
    nonce: str = Field(min_length=16, max_length=128)
    state: str = Field(default="", max_length=256)


class GoogleRegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    link_ticket: str = Field(min_length=32, max_length=4096)
    phone: str = Field(min_length=8, max_length=24)
    password: str = Field(min_length=12, max_length=256)


class GoogleLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    link_ticket: str = Field(min_length=32, max_length=4096)


class GoogleConfigResponse(BaseModel):
    enabled: bool
    client_id: str = ""
    redirect_uri: str = ""
    scopes: str = ""


class GoogleLinkRequiredResponse(BaseModel):
    """409 body for a verified Google account with no SOFRA user."""

    code: str = "google_account_not_linked"
    detail: str = "This Google account is not linked to a SOFRA account yet."
    link_ticket: str


class GoogleLinkedResponse(BaseModel):
    linked: bool = True
    provider: str = "google"
    email: str
