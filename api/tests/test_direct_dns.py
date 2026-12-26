"""The outputs are what unbound-host 1.26.3 prints."""

from __future__ import annotations

import subprocess
from unittest.mock import patch

import pytest

from app.services.direct_dns import LookupFailed, resolve


def _resolve(stdout: str, rdtype: str, *, returncode: int = 0, stderr: str = ""):
    completed = subprocess.CompletedProcess([], returncode, stdout, stderr)
    with patch("app.services.direct_dns.subprocess.run", return_value=completed):
        return resolve("www.example.com", rdtype)


@pytest.mark.parametrize(
    ("rdtype", "stdout", "records"),
    [
        ("CNAME", "www.example.com has CNAME record freepod.app.\n", ["freepod.app."]),
        (
            "A",
            "www.example.com is an alias for x.example.net.\n"
            "x.example.net has address 9.0.0.1\nx.example.net has address 9.0.0.2\n",
            ["9.0.0.1", "9.0.0.2"],
        ),
        ("AAAA", "www.example.com has IPv6 address 2001:db8::1\n", ["2001:db8::1"]),
        ("TXT", 'www.example.com has TXT record "one" "two"\n', ['"one" "two"']),
    ],
)
def test_records(rdtype, stdout, records):
    assert _resolve(stdout, rdtype) == records


@pytest.mark.parametrize("stdout", ["", "Host www.example.com not found: 3(NXDOMAIN).\n"])
def test_absence_is_empty(stdout):
    assert _resolve(stdout, "A") == []


@pytest.mark.parametrize("rcode", ["2(SERVFAIL)", "5(REFUSED)"])
def test_an_error_is_not_absence(rcode):
    with pytest.raises(LookupFailed):
        _resolve(f"Host www.example.com not found: {rcode}.\n", "A")


def test_a_failed_run_is_not_absence():
    with pytest.raises(LookupFailed, match="boom"):
        _resolve("", "A", returncode=1, stderr="boom")


def test_timeout_fails():
    with patch(
        "app.services.direct_dns.subprocess.run",
        side_effect=subprocess.TimeoutExpired("unbound-host", 5),
    ), pytest.raises(LookupFailed):
        resolve("www.example.com", "A")


def test_never_reads_the_system_resolver_configuration():
    completed = subprocess.CompletedProcess([], 0, "", "")
    with patch("app.services.direct_dns.subprocess.run", return_value=completed) as run:
        resolve("www.example.com", "A")
    assert "-r" not in run.call_args.args[0]
