"""DNS lookups that bypass the cluster's resolver.

Asking a caching resolver for a name that does not exist yet makes it remember the absence
for the zone's negative TTL, often an hour. Everything else behind that resolver, such as
cert-manager's self-check, then keeps missing the record after its owner creates it.

``unbound-host`` recurses from the root servers itself, ignores ``/etc/resolv.conf`` and
starts every run with an empty cache.
"""

from __future__ import annotations

import re
import subprocess

TIMEOUT_SECONDS = 5

_RECORD_RE = {
    "A": re.compile(r"^\S+ has address (\S+)$", re.MULTILINE),
    "AAAA": re.compile(r"^\S+ has IPv6 address (\S+)$", re.MULTILINE),
    "CNAME": re.compile(r"^\S+ has CNAME record (\S+)$", re.MULTILINE),
    "TXT": re.compile(r"^\S+ has TXT record (.+)$", re.MULTILINE),
}
# It exits 0 whatever the outcome.
_ERROR_RE = re.compile(r"^Host \S+ not found: \d+\((?!NXDOMAIN\))(\w+)\)", re.MULTILINE)


class LookupFailed(Exception):
    """Nothing gave a usable answer, so whether the record exists is unknown."""


def resolve(name: str, rdtype: str) -> list[str]:
    """The *rdtype* records at *name* in presentation format, following CNAMEs
    unless they are what is asked for. Empty when there are none."""
    # -4: pods have no IPv6.
    command = ["unbound-host", "-4", "-t", rdtype, "--", name]
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, errors="replace", timeout=TIMEOUT_SECONDS
        )
    except subprocess.TimeoutExpired as exc:
        raise LookupFailed(f"{rdtype} lookup of {name} timed out") from exc
    if completed.returncode != 0:
        raise LookupFailed(f"{rdtype} lookup of {name}: {completed.stderr.strip()}")
    if error := _ERROR_RE.search(completed.stdout):
        raise LookupFailed(f"{rdtype} lookup of {name}: {error[1]}")
    return _RECORD_RE[rdtype].findall(completed.stdout)
