"""Validation of the admin-supplied welcome card template URL.

The bot downloads this URL from inside its own network, so without checks a
guild admin could point it at the metadata service of the host, a database
on localhost or anything else reachable only from the server (SSRF). Two
layers guard against that: a syntactic check when the value is saved, and a
DNS resolution check right before every request (including each redirect).
"""

import asyncio
import ipaddress
import socket
from typing import Any
from urllib.parse import urlsplit

URL_HINT = "Use a public https:// URL that points to a PNG or JPG image."

# Hostnames (or suffixes) that only ever resolve inside the server's network.
LOCAL_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa", ".lan")

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


def validate_template_url(value: Any) -> str | None:
    """Validate the template URL option as typed in the dashboard.

    An empty value is accepted and disables the welcome card.

    Args:
        value (Any): Value entered in the dashboard.

    Returns:
        str | None: Error message, or None when the URL is acceptable.
    """
    if not isinstance(value, str):
        return URL_HINT
    url = value.strip()
    if not url:
        return None
    return describe_url_problem(url)


def describe_url_problem(url: str) -> str | None:
    """Check the shape of a template URL without touching the network.

    Args:
        url (str): URL to check.

    Returns:
        str | None: Why the URL is refused, or None when it looks public.
    """
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return f"Invalid URL. {URL_HINT}"
    if parts.scheme.lower() != "https":
        return f"The template URL must start with https://. {URL_HINT}"
    host = parts.hostname
    if not host:
        return f"The template URL has no host. {URL_HINT}"
    if parts.username is not None or parts.password is not None:
        return "The template URL must not contain credentials."
    if port not in (None, 443):
        return "The template URL must use the standard https port."
    return _describe_host_problem(host)


def _describe_host_problem(host: str) -> str | None:
    """Refuse hosts that are IP literals or can only resolve locally.

    Args:
        host (str): Hostname from the URL, lowercased by urlsplit.

    Returns:
        str | None: Why the host is refused, or None.
    """
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return "The template URL must use a hostname, not an IP address."
    if host == "localhost" or host.endswith(LOCAL_HOST_SUFFIXES) or "." not in host:
        return "The template URL must point to a public host."
    return None


async def resolve_host_addresses(host: str) -> list[IPAddress]:
    """Resolve a hostname to every address it currently points at.

    Args:
        host (str): Hostname to resolve.

    Returns:
        list[IPAddress]: Resolved addresses, empty when resolution fails.
    """
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError:
        return []
    return [ipaddress.ip_address(info[4][0]) for info in infos]


async def resolve_public_url(url: str) -> str | None:
    """Check a URL's shape and make sure its host resolves only to public addresses.

    Called right before every request so a hostname that later starts pointing
    at a private range (or a redirect to one) is refused at fetch time too.

    Args:
        url (str): URL about to be requested.

    Returns:
        str | None: Why the request is refused, or None when it may proceed.
    """
    problem = describe_url_problem(url)
    if problem:
        return problem
    host = urlsplit(url).hostname or ""
    addresses = await resolve_host_addresses(host)
    if not addresses:
        return f"The template host {host} could not be resolved."
    if any(not address.is_global for address in addresses):
        return f"The template host {host} resolves to a non-public address."
    return None
