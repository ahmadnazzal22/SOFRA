"""Client IP resolution with an explicit trusted-proxy boundary (M2).

``X-Forwarded-For`` is a client-controlled header: it is only honoured when the
immediate peer (``request.client.host``) is a configured trusted proxy. Any
other peer is reported by its socket address, so an attacker cannot escape the
per-IP login limit by rotating a spoofed header value.
"""

from __future__ import annotations

import ipaddress


def resolve_client_ip(
    peer_ip: str | None,
    forwarded_for: str | None,
    trusted_proxies: frozenset[str] | set[str] | tuple[str, ...] = frozenset(),
) -> str:
    """Return the effective client address for rate-limiting/audit purposes.

    When the peer is a trusted proxy, the right-most address in
    ``X-Forwarded-For`` that is not itself a trusted proxy is the closest
    untrusted hop (the real client). Malformed values fall back to the peer
    address rather than trusting unparsable input.
    """
    peer = (peer_ip or "").strip() or "unknown"
    if not forwarded_for or peer not in trusted_proxies:
        return peer
    candidates = [item.strip() for item in forwarded_for.split(",") if item.strip()]
    for candidate in reversed(candidates):
        if candidate in trusted_proxies:
            continue
        try:
            return str(ipaddress.ip_address(candidate))
        except ValueError:
            return peer
    return peer
