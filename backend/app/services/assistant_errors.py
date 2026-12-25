"""Provider-neutral assistant failure categories.

Adapters translate transport-specific exceptions into these categories.  The
runtime retries only a clearly transient failure, once; timeouts are not
retried because a second 20-second wait would turn a slow answer into a bad
user experience.
"""

from __future__ import annotations


class AssistantProviderError(RuntimeError):
    """The configured model provider could not complete a turn."""


class AssistantProviderTimeout(AssistantProviderError):
    """The provider did not answer inside the bounded model timeout."""


class AssistantProviderTransientError(AssistantProviderError):
    """A retryable provider/network failure (at most one retry is attempted)."""


class AssistantProviderRateLimited(AssistantProviderError):
    """The provider refused the request because a quota or rate limit was hit.

    Retrying immediately cannot help, so this is never retried and never routed
    to another provider automatically: the turn fails closed with a safe answer.
    """
