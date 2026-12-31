"""Twilio X-Twilio-Signature validation for the Conversation Relay socket.

Stdlib-only mirror of Twilio's documented RequestValidator algorithm
(HMAC-SHA1 over the full request URL plus any POST params sorted by name,
auth token as the key, base64 digest). For the WebSocket upgrade there are
no POST params, so Twilio signs the URL itself -- the same URL written in
the <ConversationRelay url="wss://..."> TwiML.

Following Twilio's own validator, the URL is tried with and without an
explicit default port. One extra variant is tried for the root path
(with vs without the trailing slash), which is the documented Relay
footgun when the TwiML url and the server's view of the request differ
by that slash. None of this weakens the check: every candidate is still
an exact HMAC of a URL for this host/path under the account auth token.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from urllib.parse import urlparse

_DEFAULT_PORTS = {"http": 80, "ws": 80, "https": 443, "wss": 443}
_SCHEME_ALIASES = {"wss": "https", "https": "wss", "ws": "http", "http": "ws"}


def compute_signature(token: str, uri: str, params: dict | None = None) -> str:
    """Twilio signature for `uri` (+ sorted params) under `token`."""
    data = uri
    if params:
        for name in sorted(params):
            values = params[name]
            if isinstance(values, str):
                values = [values]
            for value in sorted(set(values)):
                data += name + value
    mac = hmac.new(token.encode("utf-8"), data.encode("utf-8"), hashlib.sha1)
    return base64.b64encode(mac.digest()).decode("utf-8")


def url_variants(uri: str) -> list[str]:
    """URL spellings Twilio's validator (and the Relay root-path case) accept."""
    variants: list[str] = []

    def add(candidate: str) -> None:
        if candidate and candidate not in variants:
            variants.append(candidate)

    def add_with_aliases(base: str) -> None:
        add(base)
        parsed = urlparse(base)
        alias = _SCHEME_ALIASES.get(parsed.scheme)
        if alias:
            add(parsed._replace(scheme=alias).geturl())

    add(uri)
    parsed = urlparse(uri)
    if not parsed.netloc:
        return variants

    # With / without an explicit default port (official validator behaviour).
    if parsed.port:
        bare = parsed._replace(netloc=parsed.hostname or parsed.netloc)
        add_with_aliases(bare.geturl())
    elif parsed.scheme in _DEFAULT_PORTS:
        ported = parsed._replace(
            netloc=f"{parsed.netloc}:{_DEFAULT_PORTS[parsed.scheme]}"
        )
        add_with_aliases(ported.geturl())

    # Root path: "..." vs ".../" -- try both for every variant so far.
    for variant in list(variants):
        p = urlparse(variant)
        if p.path in ("", "/"):
            toggled = "/" if p.path == "" else ""
            add(p._replace(path=toggled).geturl())
    return variants


def validate_signature(
    token: str,
    uri: str,
    signature: str | None,
    params: dict | None = None,
) -> bool:
    if not token or not signature:
        return False
    signature = signature.strip()
    return any(
        hmac.compare_digest(compute_signature(token, candidate, params), signature)
        for candidate in url_variants(uri)
    )


def validate_any(
    token: str,
    uris: list[str],
    signature: str | None,
    params: dict | None = None,
) -> bool:
    """True if `signature` is valid for any candidate request URL."""
    if not token or not signature:
        return False
    return any(validate_signature(token, uri, signature, params) for uri in uris if uri)
