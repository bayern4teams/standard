"""The web gate of std-api (P3-S13 rulings (a)+(e)) — pure checks, no framework imports.

Two refusals live here because they must hold BEFORE anything can serve:

* `assert_bind`: the API may bind only localhost or the RFC1918 private ranges — a LAN tool
  from ruling (a); `0.0.0.0`, any public IP and the IPv6 any-address are refused outright.
* `authorized`: every /api/* request carries the single installation token (the compose
  `STD_WEB_TOKEN`, printed by the owner-only `std console token`); no token configured means
  nothing is served. Plain HTTP on the isolated network is the owner's explicit choice.
"""

from __future__ import annotations

import hmac
import ipaddress

# Ruling (a), literally: localhost or the three RFC1918 ranges. No IPv6 range is listed, so
# only ::1 (loopback) binds; the any-address ("::") and every global IPv6 refuse.
_ALLOWED_NETS: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)


class BindRefused(Exception):
    """The bind address is outside localhost/RFC1918 — the server refuses to start (a)."""


def assert_bind(addr: str) -> None:
    """Refuse every bind address that is not localhost or an RFC1918 address (ruling (a)).

    `localhost` is the one accepted name (it resolves to loopback); anything else must be a
    literal IP — names are not resolved, so an /etc/hosts trick cannot smuggle a public
    address in behind a friendly name.
    """
    if addr.strip().lower() == "localhost":
        return
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        raise BindRefused(
            f"STD_WEB_BIND {addr!r} is not a literal IP and not 'localhost'. Fix: bind "
            "127.0.0.1, localhost or an RFC1918 address (10/8, 172.16/12, 192.168/16)"
        ) from None
    if ip.is_loopback or any(ip in net for net in _ALLOWED_NETS):
        return
    raise BindRefused(
        f"the server refuses to bind {ip} — only localhost or RFC1918 addresses serve the "
        "console (ruling 2026-12-19 (a)). Fix: set STD_WEB_BIND to 127.0.0.1, localhost or a "
        "private 10/172.16/192.168 address"
    )


def authorized(token: str | None, authorization: str | None) -> bool:
    """True iff the request carries `Authorization: Bearer <token>` with the installation
    token. A server without a configured token authorizes nothing (no default, no off)."""
    if not token:
        return False
    prefix = "Bearer "
    if not authorization or not authorization.startswith(prefix):
        return False
    return hmac.compare_digest(authorization[len(prefix) :].strip(), token)
