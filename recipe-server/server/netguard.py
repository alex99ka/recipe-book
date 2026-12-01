"""Which links the server may open for a caller from the internet.

"New recipe from a link" has Mealie or our own Chromium fetch whatever URL the
app sends. Chromium runs in this container, so http://localhost:8000/... would
reach the LAN-only pages (no login of their own) and 192.168.x.x the home
network. Only addresses on the public internet are allowed.
shortcut: the host is resolved again when it is fetched, so a DNS name that
changes its answer in between (DNS rebinding) slips through; pin the resolved
address if anyone ever tries that.
"""
import ipaddress
import socket
from urllib.parse import urlparse


def public_url(url: str, resolve=socket.getaddrinfo) -> bool:
    """True when every address of [url]'s host is public: not this server, the
    home LAN, Docker, Tailscale (100.64/10) or link-local."""
    host = urlparse(url).hostname
    if not host:
        return False
    try:
        addrs = {a[4][0].split("%")[0] for a in resolve(host, None)}
        return bool(addrs) and all(ipaddress.ip_address(a).is_global for a in addrs)
    except (OSError, UnicodeError, ValueError):
        return False
