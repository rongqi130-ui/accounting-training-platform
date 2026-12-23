"""Optional, configurable client-IP access restriction.

By default **no** IP restriction is active: the platform is not bound to any
particular network (campus or otherwise), so it can be deployed behind any
reverse proxy or exposed on any interface chosen by the operator.

Operators who want to limit access to known client networks opt in explicitly
with one or both environment variables (read into settings at startup):

  * ``ACCOUNTING_ALLOWED_CLIENT_IPS`` - comma-separated IP addresses / CIDR
    networks. When non-empty, only listed clients are admitted; everyone else
    receives ``403 Forbidden``.
  * ``ACCOUNTING_DENIED_CLIENT_IPS`` - comma-separated IP addresses / CIDR
    networks. Listed clients are always rejected with ``403 Forbidden``.
  * ``ACCOUNTING_TRUSTED_CLIENT_PROXIES`` - comma-separated proxy IPs / CIDR
    networks whose ``X-Forwarded-For`` header may be consulted (default:
    ``127.0.0.1,::1``). Untrusted peers cannot forge their address via that
    header.

Health probes (``/healthz``, ``/readyz``) are always exempt so load balancers
and orchestrators can still reach them when an allow-list is configured.
"""
import ipaddress

from django.conf import settings
from django.http import HttpResponse

from .proxy_trust import is_trusted_proxy, parse_trusted_proxies

HEALTH_PATHS = frozenset({"/healthz", "/healthz/", "/readyz", "/readyz/"})
DEFAULT_TRUSTED_PROXIES = "127.0.0.1,::1"


def parse_ip_networks(value):
    """Parse a comma-separated IP/CIDR list; an empty value means 'not configured'."""
    if value is None:
        return ()
    text = str(value).strip()
    if not text:
        return ()
    entries = [item.strip() for item in text.split(",")]
    if any(not item for item in entries):
        raise ValueError("IP list contains an empty entry")
    networks = []
    for entry in entries:
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError as exc:
            raise ValueError(f"invalid IP address or network: {entry}") from exc
    return tuple(networks)


def _normalise(address):
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return None
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        return parsed.ipv4_mapped
    return parsed


def client_ip_from_environ(environ, trusted_networks):
    """Resolve the effective client IP, honouring X-Forwarded-For from trusted peers only."""
    peer = _normalise(environ.get("REMOTE_ADDR", ""))
    if peer is None:
        return None
    if not is_trusted_proxy(peer, trusted_networks):
        return peer
    forwarded = environ.get("HTTP_X_FORWARDED_FOR", "")
    if not forwarded:
        return peer
    hops = [_normalise(item.strip().strip('"')) for item in forwarded.split(",")]
    hops = [hop for hop in hops if hop is not None]
    if not hops:
        return None
    # Walk from right to left, discarding hops that are themselves trusted
    # proxies; the right-most remaining address is the attributed client.
    for hop in reversed(hops):
        if not is_trusted_proxy(hop, trusted_networks):
            return hop
    # Every hop was a trusted proxy; fall back to the left-most trusted hop.
    return hops[0]


def matches_networks(address, networks):
    """Return True when ``address`` belongs to one of ``networks``."""
    if address is None:
        return False
    return any(address.version == network.version and address in network for network in networks)


def _forbidden():
    response = HttpResponse("Forbidden\n", status=403, content_type="text/plain; charset=utf-8")
    response["Cache-Control"] = "no-store"
    return response


def ip_access_middleware(get_response):
    """Django middleware enforcing the configured IP allow/deny lists."""
    allowed = parse_ip_networks(getattr(settings, "IP_ALLOWED_CLIENTS", ""))
    denied = parse_ip_networks(getattr(settings, "IP_DENIED_CLIENTS", ""))
    trusted = parse_trusted_proxies(
        getattr(settings, "IP_TRUSTED_PROXIES", DEFAULT_TRUSTED_PROXIES) or DEFAULT_TRUSTED_PROXIES
    )

    def middleware(request):
        if request.path in HEALTH_PATHS or (not allowed and not denied):
            return get_response(request)
        client = client_ip_from_environ(request.META, trusted)
        if matches_networks(client, denied):
            return _forbidden()
        if allowed and not matches_networks(client, allowed):
            return _forbidden()
        return get_response(request)

    return middleware
