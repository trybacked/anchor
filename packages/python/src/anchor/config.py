import os
import re
from ipaddress import IPv4Address, IPv6Address
from math import isfinite
from urllib.parse import urlsplit

from .errors import ConfigurationError

PRODUCTION = "api.backed.app"
LOCAL_URL = "http://localhost:8000"
DEFAULT_TIMEOUT = 915.0
LOOPBACK = {"localhost", "127.0.0.1", "::1"}
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def _key_kind(key: str) -> str:
    if not isinstance(key, str) or not re.fullmatch(r"[!-~]+", key):
        raise ConfigurationError("Set a valid ANCHOR_API_KEY without whitespace.")
    # Historical token_urlsafe(32) values can start with any reserved prefix.
    if re.fullmatch(r"anchor_[A-Za-z0-9_-]{43}", key):
        return "legacy"
    for kind in ("live", "test", "local"):
        prefix = f"anchor_{kind}_"
        if key.startswith(prefix):
            if not re.fullmatch(r"[A-Za-z0-9_-]+", key[len(prefix) :]):
                raise ConfigurationError("Check the ANCHOR_API_KEY format.")
            return kind
    if re.match(r"^anchor_(?:(?:live|test|local)(?:_|$)|$)", key, re.IGNORECASE):
        raise ConfigurationError("Check the ANCHOR_API_KEY format.")
    return "legacy"


def _valid_host(host: str) -> bool:
    if ":" in host:
        return "%" not in host and not IPv6Address(host).is_unspecified
    if len(host) > 253 or not all(LABEL.fullmatch(s) for s in host.split(".")):
        return False
    if re.fullmatch(r"(?:[0-9]+|0x[a-f0-9]+)", host.split(".")[-1]):
        return not IPv4Address(host).is_unspecified
    return True


def _endpoint(value: str, kind: str) -> str:
    try:
        if not isinstance(value, str) or not re.fullmatch(
            r"(?i:https?)://(?:\[[0-9A-Fa-f:.]+\]|[a-zA-Z0-9.-]+)(?::[0-9]{1,5})?(?:/v1)?/?",
            value,
        ):
            raise ValueError
        url = urlsplit(value)
        host = url.hostname
        if not host or not _valid_host(host) or url.port == 0:
            raise ValueError
    except ValueError:
        raise ConfigurationError(
            "Set ANCHOR_BASE_URL to a valid HTTPS origin, optionally ending in /v1."
        ) from None
    if url.scheme != "https" and (kind == "live" or host not in LOOPBACK):
        raise ConfigurationError("Use HTTPS for live keys and non-loopback endpoints.")
    if kind in ("legacy", "local") and (
        host == "backed.app" or host.endswith(".backed.app")
    ):
        raise ConfigurationError("Local and legacy keys require a non-Backed endpoint.")
    if kind == "test" and host in ("backed.app", PRODUCTION):
        raise ConfigurationError("Use a non-production ANCHOR_BASE_URL for test keys.")
    return f"{url.scheme}://{url.netloc.lower()}/v1/"


def resolve(api_key: str | None, base_url: str | None) -> tuple[str, str]:
    key = os.getenv("ANCHOR_API_KEY", "") if api_key is None else api_key
    kind = _key_kind(key)
    endpoint = os.getenv("ANCHOR_BASE_URL") if base_url is None else base_url
    if endpoint is None:
        if kind == "test":
            raise ConfigurationError("Set ANCHOR_BASE_URL explicitly for test keys.")
        endpoint = f"https://{PRODUCTION}" if kind == "live" else LOCAL_URL
    return key, _endpoint(endpoint, kind)


def timeout_seconds(timeout: float | None) -> float:
    try:
        if timeout is None:
            timeout = float(os.getenv("ANCHOR_TIMEOUT", str(DEFAULT_TIMEOUT)))
        if isinstance(timeout, bool) or not isfinite(timeout) or timeout <= 0:
            raise ValueError
        return float(timeout)
    except (ValueError, TypeError, OverflowError):
        raise ConfigurationError("Set a positive finite timeout in seconds.") from None
