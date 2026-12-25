"""Fetch a backup zip from a link a member's AI gave (`migrate_upload(url=...)`).

The worker must not become a way into its own network: the link is https
only, its host must resolve to public addresses only (no private, loopback,
link-local, reserved, multicast or unspecified address), and the connection
goes to the address that was checked, so a second DNS answer cannot swap
it. Redirects are followed here, at most three, each checked the same way.

Refusals: `bad_url` (not https, or a host that is not public) and
`fetch_failed` (anything else: DNS, TLS, a broken connection, a timeout, a
status other than 200, too many redirects, a download that takes longer
than `DEADLINE` from the first request), each with a sentence. A zip
larger than the upload cap is `too_big` from its Content-Length, and the
pipeline counts the bytes while they stream as well.
"""

import http.client
import ipaddress
import socket
import ssl
import time
from collections.abc import Callable
from pathlib import PurePosixPath
from urllib.parse import unquote, urljoin, urlparse

from ..job import PipelineError
from ..uploadsteps import TOO_BIG

TIMEOUT = 60  # seconds per connect and per read
DEADLINE = 2 * 3600  # seconds for the whole download, redirects included
# NAT64 prefixes (RFC 6052, RFC 8215): the last 32 bits are an IPv4 address a gateway reaches.
NAT64 = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"))
MAX_REDIRECTS = 3
REDIRECTS = (301, 302, 303, 307, 308)
ERRORS = (OSError, http.client.HTTPException, ValueError, UnicodeError)


def failed(sentence: str) -> PipelineError:
    return PipelineError("fetch_failed", sentence, 422)


def _bad(sentence: str) -> PipelineError:
    return PipelineError("bad_url", sentence, 422)


# Global by the letter of the registry, and not a server of anybody's: the anycast relay of
# 6to4 (RFC 7526 took it back), 6to4 itself, whose address holds an IPv4 one that can be
# private, and the site-local range, which older networks still use inside (RFC 3879).
RETIRED = [ipaddress.ip_network(n) for n in ("192.88.99.0/24", "2002::/16", "fec0::/10")]


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    elif ip.version == 6 and any(ip in net for net in NAT64):
        ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip.is_global and not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
        or any(ip in net for net in RETIRED if net.version == ip.version)
    )


def public_address(host: str, port: int, resolve: Callable = socket.getaddrinfo) -> str:
    """An address of `host` to connect to; refused unless every address is public."""
    try:
        infos = resolve(host, port, type=socket.SOCK_STREAM)
    except ERRORS as exc:
        raise failed(f"The host {host} of the link could not be found ({exc}).") from None
    addresses = sorted({info[4][0] for info in infos})
    if not addresses:
        raise failed(f"The host {host} of the link has no address.")
    for address in addresses:
        try:
            public = is_public(address)
        except ValueError:
            public = False
        if not public:
            raise _bad(f"The link points to {host}, which is not a public address.")
    return addresses[0]


class _Pinned(http.client.HTTPSConnection):
    """HTTPS to a checked address, with the certificate checked for the host name."""

    def __init__(self, host: str, address: str, port: int):
        super().__init__(host, port, timeout=TIMEOUT, context=ssl.create_default_context())
        self._address = address

    def connect(self) -> None:
        sock = socket.create_connection((self._address, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class Stream:
    """The response body, closing its connection with it; reading stops at `deadline`."""

    def __init__(self, response, conn=None, deadline: float | None = None):
        self.response = response
        self.conn = conn
        self.status = response.status
        self.deadline = deadline

    def getheader(self, name: str, default=None):
        return self.response.getheader(name, default)

    def read(self, n: int = -1) -> bytes:
        if self.deadline is not None and time.monotonic() > self.deadline:
            self.close()
            raise failed(f"The download took longer than {DEADLINE // 3600} hours.")
        return self.response.read(n)

    def close(self) -> None:
        self.response.close()
        if self.conn is not None:
            self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()


def open_pinned(host: str, address: str, port: int, target: str) -> Stream:
    conn = _Pinned(host, address, port)
    try:
        conn.request("GET", target, headers={"User-Agent": "odoo-open-migrate"})
        return Stream(conn.getresponse(), conn)
    except BaseException:
        conn.close()
        raise


def fetch(
    url: str,
    max_bytes: int,
    *,
    resolve: Callable = socket.getaddrinfo,
    open_: Callable[[str, str, int, str], Stream] = open_pinned,
) -> tuple[str, Stream]:
    """(file name, the open body) of the zip behind `url`. Raises PipelineError."""
    deadline = time.monotonic() + DEADLINE
    for _ in range(MAX_REDIRECTS + 1):
        parsed = urlparse(url)
        if parsed.scheme != "https":
            raise _bad("The backup link must be an https URL.")
        try:
            host, port = parsed.hostname, parsed.port or 443
        except ValueError:
            raise _bad("The backup link has a port that is not a number.") from None
        if not host:
            raise _bad("The backup link names no host.")
        address = public_address(host, port, resolve)
        target = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
        try:
            response = open_(host, address, port, target)
        except ERRORS as exc:
            raise failed(f"The link did not give a file ({type(exc).__name__}: {exc}).") from None
        if response.status in REDIRECTS:
            location = response.getheader("Location")
            response.close()
            if not location:
                raise failed(f"The link answered {response.status} without saying where to.")
            url = urljoin(url, location)
            continue
        if response.status != 200:
            response.close()
            raise failed(f"The link answered {response.status}, not the file.")
        length = response.getheader("Content-Length")
        if length and length.isdigit() and int(length) > max_bytes:
            response.close()
            raise PipelineError("too_big", TOO_BIG, 413)
        stream = response if isinstance(response, Stream) else Stream(response)
        stream.deadline = deadline
        return PurePosixPath(unquote(parsed.path)).name or "backup.zip", stream
    raise failed(f"The link redirected more than {MAX_REDIRECTS} times.")
