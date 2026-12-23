"""Trusted reverse-proxy handling for the Linux Waitress backend.

Waitress 3.0.2 only accepts a single exact peer address (or ``*``) for its
``trusted_proxy`` option.  Deployments behind Nginx or a Kubernetes Ingress
controller need to trust a loopback address, a pod network CIDR or a short list
of proxies, so this module applies the same proxy-header semantics with
CIDR-aware matching.

Only the headers explicitly listed in ``trusted_proxy_headers`` are honoured
from a trusted peer (``X-Forwarded-Proto`` by default).  Every other proxy
header is stripped, and all proxy headers are stripped from untrusted peers,
mirroring Waitress' own behaviour.
"""
import ipaddress

from waitress.proxy_headers import (
    MalformedProxyHeader,
    PROXY_HEADERS,
    clear_untrusted_headers,
    parse_proxy_headers,
)
from waitress.utilities import BadRequest, logger as waitress_logger


def parse_trusted_proxies(value):
    """Parse a comma-separated list of IP addresses or CIDR networks."""
    if value is None:
        raise ValueError("trusted proxy list is required")
    entries = [item.strip() for item in str(value).split(",")]
    if not entries or any(not item for item in entries):
        raise ValueError("trusted proxy list contains an empty entry")
    networks = []
    for entry in entries:
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError as exc:
            raise ValueError(f"invalid trusted proxy address or network: {entry}") from exc
    return tuple(networks)


def _normalise(address):
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return None
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        return parsed.ipv4_mapped
    return parsed


def is_trusted_proxy(remote_address, networks):
    """Return True when ``remote_address`` belongs to one of ``networks``."""
    parsed = _normalise(remote_address or "")
    if parsed is None:
        return False
    return any(parsed.version == network.version and parsed in network for network in networks)


def trusted_proxy_middleware(
    app,
    networks,
    trusted_proxy_headers=("x-forwarded-proto",),
    trusted_proxy_count=1,
    clear_untrusted=True,
    logger=None,
):
    """Wrap a WSGI app with CIDR-aware trusted-proxy header handling."""
    headers = {header.lower() for header in trusted_proxy_headers}
    log = logger or waitress_logger

    def middleware(environ, start_response):
        untrusted_headers = PROXY_HEADERS
        remote_peer = environ.get("REMOTE_ADDR", "")
        if is_trusted_proxy(remote_peer, networks):
            try:
                untrusted_headers = parse_proxy_headers(
                    environ,
                    trusted_proxy_count=trusted_proxy_count,
                    trusted_proxy_headers=headers,
                    logger=log,
                )
            except MalformedProxyHeader as exc:
                log.warning(
                    'Malformed proxy header "%s" from "%s": %s value: %s',
                    exc.header,
                    remote_peer,
                    exc.reason,
                    exc.value,
                )
                error = BadRequest(f'Header "{exc.header}" malformed.')
                return error.wsgi_response(environ, start_response)
        if clear_untrusted:
            clear_untrusted_headers(
                environ, untrusted_headers, log_warning=False, logger=log
            )
        return app(environ, start_response)

    return middleware
