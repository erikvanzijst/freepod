"""Credential helpers and the token request records they exchange.

A credential is a token request record: the environment it is for, the token
endpoint that redeems it, and `request`, the form fields of an OAuth 2.0 token
request. Helpers are commands the client asks to `get`, `store` and `erase`
records, one JSON object on standard input and, for `get`, one on standard
output. The built-in helper `store` keeps records in `tokens.json`.

See the `cli-credential-helpers` spec.
"""

from __future__ import annotations

import ipaddress
import json
import ntpath
import os
import posixpath
import shlex
import shutil
import subprocess
import sys
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import FreepodError
from .config import ENVIRONMENTS, config_dir, ensure_config_dir, token_cache_path

BUILTIN = "store"
HELPER_VAR = "FREEPOD_CREDENTIAL_HELPER"
SYSTEM_CONFIG = Path("/etc/freepod/config.json")
CONFIG_FILE = "config.json"
CACHE_VERSION = 2


def log(message: str) -> None:
    print(message, file=sys.stderr)


def warn(helper: str, reason: str) -> None:
    log(f"Warning: credential helper `{helper}` {reason}")


# --------------------------------------------------------------------------
# Records
# --------------------------------------------------------------------------


class RecordError(FreepodError):
    """A record that is incomplete or names an insecure endpoint. The message
    is the reason only and never holds the record's contents."""


@dataclass(frozen=True)
class Record:
    environment: str
    token_endpoint: str
    request: Dict[str, str] = field(default_factory=dict)

    @property
    def grant_type(self) -> str:
        return self.request["grant_type"]

    def with_request(self, **fields: str) -> "Record":
        return Record(self.environment, self.token_endpoint, {**self.request, **fields})

    def to_json(self) -> Dict[str, Any]:
        return {
            "environment": self.environment,
            "token_endpoint": self.token_endpoint,
            "request": dict(self.request),
        }


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def parse_record(data: Any) -> Record:
    if not isinstance(data, dict):
        raise RecordError("it is not a JSON object")
    environment = data.get("environment")
    if not isinstance(environment, str) or not environment:
        raise RecordError("it names no environment")
    endpoint = data.get("token_endpoint")
    if not isinstance(endpoint, str) or not endpoint:
        raise RecordError("it names no token endpoint")
    request = data.get("request")
    if not isinstance(request, dict):
        raise RecordError("it holds no request")
    if not all(isinstance(key, str) and isinstance(value, str) for key, value in request.items()):
        raise RecordError("its request holds a field that is not a string")
    if not request.get("grant_type"):
        raise RecordError("its request holds no grant_type")

    parsed = urllib.parse.urlsplit(endpoint)
    host = parsed.hostname or ""
    if not host:
        raise RecordError("its token endpoint is not an absolute URL")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and _is_loopback(host)):
        raise RecordError("its token endpoint is not https")
    return Record(environment, endpoint, dict(request))


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------


def _config_helpers(path: Path) -> List[str]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise FreepodError(f"cannot read {path}: {exc.strerror or exc}") from None
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise FreepodError(f"{path} is not valid JSON: {exc}") from None
    if not isinstance(data, dict):
        raise FreepodError(f"{path} must hold a JSON object")
    credential = data.get("credential", {})
    if not isinstance(credential, dict):
        raise FreepodError(f"{path}: `credential` must be an object")
    helpers = credential.get("helpers", [])
    if not isinstance(helpers, list) or not all(isinstance(item, str) for item in helpers):
        raise FreepodError(f"{path}: `credential.helpers` must be a list of strings")
    return helpers


def config_files() -> List[Path]:
    files = [] if sys.platform == "win32" else [SYSTEM_CONFIG]
    return files + [config_dir() / CONFIG_FILE]


def configured_helpers() -> List[str]:
    """The helpers to consult, in order."""
    override = os.environ.get(HELPER_VAR)
    if override and override.strip():
        return [override]

    helpers: List[str] = []
    for path in config_files():
        for helper in _config_helpers(path):
            if helper == "":
                helpers = []
            else:
                helpers.append(helper)
    return helpers or [BUILTIN]


# --------------------------------------------------------------------------
# Helper commands
# --------------------------------------------------------------------------


class HelperError(FreepodError):
    """A helper string that cannot be turned into a command."""


def is_builtin(helper: str) -> bool:
    if helper.startswith("!"):
        return False
    try:
        return shlex.split(helper) == [BUILTIN]
    except ValueError:
        return False


def _isabs(path: str) -> bool:
    return (ntpath if sys.platform == "win32" else posixpath).isabs(path)


def command(helper: str, operation: str) -> Optional[List[str]]:
    """The argv that runs `helper` for `operation`; None for the built-in."""
    if helper.startswith("!"):
        if sys.platform == "win32":
            raise HelperError("is a shell snippet, which is unsupported on Windows")
        return ["sh", "-c", helper[1:], "freepod-credential", operation]

    try:
        words = shlex.split(helper)
    except ValueError as exc:
        raise HelperError(f"cannot be parsed: {exc}") from None
    if not words:
        raise HelperError("is empty")

    first, rest = words[0], words[1:]
    if first == BUILTIN:
        if rest:
            raise HelperError("names the built-in helper, which takes no arguments")
        return None
    if _isabs(first):
        return [first, *rest, operation]

    name = f"freepod-credential-{first}"
    found = shutil.which(name)
    if found is None:
        raise HelperError(f"was not found: no {name} on PATH")
    return [found, *rest, operation]


def run(helper: str, operation: str, payload: Dict[str, Any]) -> Optional[str]:
    """Run an external helper. Returns its stdout for `get`, None otherwise
    and on any failure, which is warned about."""
    try:
        argv = command(helper, operation)
    except HelperError as exc:
        warn(helper, f"{exc}; skipped.")
        return None
    assert argv is not None, "the built-in helper is not run as a command"

    try:
        completed = subprocess.run(
            argv,
            input=json.dumps(payload).encode("utf-8"),
            stdout=subprocess.PIPE if operation == "get" else subprocess.DEVNULL,
            check=False,
        )
    except OSError as exc:
        warn(helper, f"cannot be run: {exc.strerror or type(exc).__name__}; skipped.")
        return None

    if completed.returncode != 0:
        warn(helper, f"failed on `{operation}` with exit status {completed.returncode}.")
        return None
    if operation != "get":
        return None
    return completed.stdout.decode("utf-8", errors="replace")


# --------------------------------------------------------------------------
# The operations, across built-in and external helpers
# --------------------------------------------------------------------------


def get(helper: str, environment: str) -> Optional[Record]:
    """Ask one helper for the environment's record. Anything but a usable
    record for that environment is no answer."""
    if is_builtin(helper):
        answer: Any = cache_get(environment)
        if answer is None:
            return None
    else:
        output = run(helper, "get", {"environment": environment})
        if output is None or not output.strip():
            return None
        try:
            answer = json.loads(output)
        except ValueError:
            warn(helper, "answered something that is not a JSON object; skipped.")
            return None
        if not isinstance(answer, dict):
            warn(helper, "answered something that is not a JSON object; skipped.")
            return None

    try:
        record = parse_record(answer)
    except RecordError as exc:
        warn(helper, f"answered a record that was refused: {exc}.")
        return None
    if record.environment != environment:
        warn(
            helper,
            f"answered a credential for '{record.environment}', not '{environment}'; skipped.",
        )
        return None
    return record


def store(helper: str, record: Record) -> None:
    if is_builtin(helper):
        cache_store(record)
    else:
        run(helper, "store", record.to_json())


def erase(helper: str, record: Record) -> bool:
    """True only when the built-in helper removed an entry: an external
    helper's success cannot be observed."""
    if is_builtin(helper):
        return cache_erase(record)
    run(helper, "erase", record.to_json())
    return False


def erase_everywhere(helpers: List[str], record: Record) -> bool:
    removed = False
    for helper in helpers:
        removed = erase(helper, record) or removed
    return removed


def sign_out(environment: str) -> Optional[Tuple[str, bool]]:
    """Erase the environment's credential through every helper.

    Returns None when no helper answered a record, else the helper that did
    and whether the built-in helper removed an entry.
    """
    helpers = configured_helpers()
    for helper in helpers:
        record = get(helper, environment)
        if record is not None:
            return helper, erase_everywhere(helpers, record)
    return None


# --------------------------------------------------------------------------
# The built-in helper: tokens.json
# --------------------------------------------------------------------------
#
# Keyed by environment, because an access token is audience-bound to exactly
# one of them: material obtained for dev must never be presented to prod.


def legacy_token_endpoint(environment: str) -> Optional[str]:
    """The endpoint an entry from before records was redeemed at. Such an
    entry names no endpoint, so this derivation is the one place the issuer's
    path layout survives."""
    env = ENVIRONMENTS.get(environment)
    return f"{env.issuer}/protocol/openid-connect/token" if env else None


def load_cache() -> dict:
    try:
        with open(token_cache_path(), "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_cache(data: dict) -> None:
    """Write the cache atomically at mode 0600, in a 0700 directory.

    Atomic-replace rather than truncate-and-write: an interrupted write must
    not destroy a working credential.
    """
    ensure_config_dir()
    path = token_cache_path()
    temporary = f"{path}.{os.getpid()}.tmp"
    descriptor = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    os.chmod(path, 0o600)


def _entries(data: dict) -> dict:
    entries = data.get("environments")
    return entries if isinstance(entries, dict) else {}


def _as_record(environment: str, entry: Any) -> Optional[dict]:
    """The entry as a record: as stored, or translated from the earlier
    `client_id` + `refresh_token` shape."""
    if not isinstance(entry, dict):
        return None
    if "request" in entry:
        return entry
    client_id = entry.get("client_id")
    refresh_token = entry.get("refresh_token")
    endpoint = legacy_token_endpoint(environment)
    if not (isinstance(client_id, str) and isinstance(refresh_token, str) and refresh_token and endpoint):
        return None
    return {
        "environment": environment,
        "token_endpoint": endpoint,
        "request": {
            "grant_type": "refresh_token",
            "client_id": client_id,
            "refresh_token": refresh_token,
        },
    }


def cache_get(environment: str) -> Optional[dict]:
    return _as_record(environment, _entries(load_cache()).get(environment))


def cache_store(record: Record) -> None:
    data = load_cache()
    entries = _entries(data)
    entries[record.environment] = {**record.to_json(), "stored_at": int(time.time())}
    save_cache({**data, "version": CACHE_VERSION, "environments": entries})


def cache_erase(record: Record) -> bool:
    """Remove the environment's entry only when it holds the same request, so
    an erase for a record that a later login replaced leaves the new one."""
    data = load_cache()
    entries = _entries(data)
    stored = _as_record(record.environment, entries.get(record.environment))
    if stored is None or stored.get("request") != record.request:
        return False
    del entries[record.environment]
    save_cache({**data, "environments": entries})
    return True
