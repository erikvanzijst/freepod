from __future__ import annotations

from fastapi import APIRouter

from app.config import get_settings
from app.models import SshEdgeRead

router = APIRouter(tags=["ssh"])


def _host_key_dict(openssh_public_keys: str) -> dict[str, str]:
    """Split OpenSSH public key lines into ``{key type: base64 body}``.

    One key per line, the edge's preferred first, and the mapping keeps that
    order: ``ecdsa-sha2-nistp384 AAAA…`` then ``ssh-ed25519 BBBB…`` becomes
    ``{"ecdsa-sha2-nistp384": "AAAA…", "ssh-ed25519": "BBBB…"}``. A client pins
    the first, so the first must be a type every supported client can verify.
    Blank and malformed lines are skipped, and a second key of a type already
    seen is ignored; nothing usable yields an empty mapping, which a client
    treats as "nothing to verify against" -- never as "trust on first use".
    """
    keys: dict[str, str] = {}
    for line in openssh_public_keys.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2:
            keys.setdefault(parts[0], parts[1])
    return keys


@router.get(
    "/ssh",
    response_model=SshEdgeRead,
    summary="Get the SSH edge's address and host keys",
    response_description=(
        "The edge's host, port, and host public keys keyed by OpenSSH key "
        "type, preferred first."
    ),
    responses={
        200: {"description": "The edge's address and host keys for this environment."},
    },
)
def get_ssh_edge() -> SshEdgeRead:
    """Return how to reach this environment's SSH edge, and how to verify it.

    ## Behavior
    `host` and `port` are the user-facing edge values from per-environment
    configuration, the same ones the SFTP credentials endpoint reports.
    `host_key` carries the edge's host public keys, keyed by OpenSSH key type
    in the edge's order of preference, so a client can pin them in its own
    known_hosts rather than trusting whatever answers on first use. The first
    is the one a client should pin: a type every supported SSH client can
    verify. The rest are offered for clients that already know them. An environment that has not configured the key reports
    an empty `host_key`; a client must treat that as "cannot verify" and refuse,
    never as "trust on first use".
    """
    settings = get_settings()
    return SshEdgeRead(
        host_key=_host_key_dict(settings.ssh_edge_host_public_key),
        host=settings.sftp_host,
        port=settings.sftp_port,
    )
