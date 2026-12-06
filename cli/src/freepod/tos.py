"""Terms of Service acceptance.

The platform refuses to create or update a deployment for an owner who has not
accepted the current terms: it answers **400** with the detail `Terms of
Service must be accepted before deploying`. An acceptance of an older version
does not count once the terms change. That refusal arrives at the very end of a
deploy — after the archive has been packed, uploaded, and built — so `init` and
`deploy` settle it in preflight instead, where the answer costs one question
rather than a spent build.

The current version comes from `current_version` on the acceptance document,
and the client never carries its own copy: it is a release constant of the API
image, the client ships on its own cadence, and a stale copy would 409 every
user of that client until they upgraded — locking them out of deploying
entirely. Same reasoning as design D12. An API too old to report it is taken
at its old rule, where any acceptance counts.
"""

from __future__ import annotations

import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

import click

from . import FreepodError
from .api import ApiClient
from .config import Environment

ACCEPTANCE_PATH = "/api/me/tos-acceptance"

#: Where a person accepts the terms in the web UI, for when the CLI cannot ask.
ACCEPTANCE_PAGE = "/settings/terms"

#: The detail a create or update is refused with when the current terms are
#: unaccepted. Matched as a backstop for a request that preflight did not
#: settle, such as `apply`, or the terms changing in between.
DEPLOY_REFUSAL = "Terms of Service must be accepted before deploying"

#: The documents, in the order the web UI names them. Slugs resolve under the
#: platform's own origin (`/legal/{slug}`), which is where the UI links too.
DOCUMENTS: Tuple[Tuple[str, str], ...] = (
    ("Terms of Service", "terms"),
    ("Acceptable Use Policy", "aup"),
    ("Privacy Policy", "privacy"),
)

#: Verbatim from the web UI's deploy dialog (`ui/src/components/TosAgreement.tsx`).
#: The wording is the consent record, so it is copied rather than paraphrased:
#: two documents are actively agreed to and the third is acknowledged, and that
#: distinction is not the client's to restate.
AGREEMENT = (
    "I agree to the Freepod Terms of Service and Acceptable Use Policy, and "
    "acknowledge the Privacy Policy."
)


def _log(message: str) -> None:
    print(message, file=sys.stderr)


def _ask(question: str) -> bool:
    return click.confirm(question, default=False, err=True)


# --------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------


def read(api: ApiClient) -> Dict[str, Any]:
    """`GET /api/me/tos-acceptance` — always 200, even when nothing is accepted.

    The platform models "not accepted" as a document with null fields rather
    than a 404, so an unaccepted account is a normal state to read, not an
    error to handle.
    """
    body = api.get_json(ACCEPTANCE_PATH)
    if not isinstance(body, dict):
        raise FreepodError(f"unexpected {ACCEPTANCE_PATH} response: {body!r}")
    return body


def accepted(record: Dict[str, Any]) -> bool:
    """Whether the current terms are accepted."""
    version = record.get("version")
    if not version:
        return False
    current = current_version(record)
    return current is None or version == current


def changed(record: Dict[str, Any]) -> bool:
    """Whether older terms were accepted, and have since changed."""
    return bool(record.get("version")) and not accepted(record)


def current_version(record: Dict[str, Any]) -> Optional[str]:
    """The version the platform currently requires, if it says.

    `None` means the API predates exposing it. The client cannot then record an
    acceptance — submitting a guessed version is exactly the 409 this field
    exists to prevent — so it points at the web UI instead.
    """
    version = record.get("current_version")
    return version if isinstance(version, str) and version else None


def document_urls(env: Environment) -> List[Tuple[str, str]]:
    return [(title, f"{env.api_base}/legal/{slug}") for title, slug in DOCUMENTS]


# --------------------------------------------------------------------------
# Recording
# --------------------------------------------------------------------------


def record_acceptance(api: ApiClient, version: str) -> Dict[str, Any]:
    """`POST /api/me/tos-acceptance`. Idempotent for the current version."""
    response = api.post(ACCEPTANCE_PATH, json={"version": version})
    if response.status_code == 409:
        raise FreepodError(
            f"the platform refused version {version!r}: the terms changed between "
            f"reading them and accepting them. Re-run and review the current terms."
        )
    if not response.is_success:
        raise FreepodError(
            f"could not record the acceptance: HTTP {response.status_code} "
            f"{response.text.strip()[:300]}"
        )
    return response.json()


def present(env: Environment, echo: Callable[[str], None], *, changed: bool = False) -> None:
    """Show what is being agreed to, with somewhere to read it.

    Links rather than the text itself: a terminal is a poor reader for a legal
    document, and the web UI links rather than inlining for the same reason.
    """
    echo("")
    if changed:
        echo("Freepod's terms have changed since you accepted them. Please review and accept them.")
    else:
        echo("Before your first deployment, Freepod needs you to accept its terms.")
    width = max(len(title) for title, _ in DOCUMENTS)
    for title, url in document_urls(env):
        echo(f"  {title.ljust(width)}  {url}")
    echo("")


# --------------------------------------------------------------------------
# The two entry points
# --------------------------------------------------------------------------


#: Why settling ended the way it did. These are kept distinct because they are
#: different facts with different remedies, and collapsing them to a bool
#: reports "you declined" to someone who agreed — blaming the user for a gap in
#: the platform they are talking to.
ACCEPTED = "accepted"
DECLINED = "declined"
NO_TERMINAL = "no-terminal"
VERSION_UNKNOWN = "version-unknown"


def settle(
    api: ApiClient,
    *,
    record: Optional[Dict[str, Any]] = None,
    interactive: bool = True,
    echo: Callable[[str], None] = _log,
    ask: Callable[[str], bool] = _ask,
) -> str:
    """Offer the terms and record acceptance. Returns one of the outcomes above.

    Never raises for a decline — refusing is a legitimate answer, and it is the
    caller that knows whether the answer is fatal.
    """
    record = read(api) if record is None else record
    if accepted(record):
        return ACCEPTED
    if not interactive:
        return NO_TERMINAL

    version = current_version(record)
    if version is None:
        # Offering an agreement whose version we would then have to guess is
        # precisely the 409 this indirection exists to prevent, so nothing is
        # shown and nothing is asked.
        return VERSION_UNKNOWN

    present(api.env, echo, changed=changed(record))
    if not ask(AGREEMENT):
        return DECLINED

    record_acceptance(api, version)
    echo(f"Accepted version {version}. This is recorded once, not per deployment.")
    return ACCEPTED


def acceptance_url(env: Environment) -> str:
    """The signed-in web page where the terms are accepted."""
    return f"{env.api_base}{ACCEPTANCE_PAGE}"


def unaccepted(env: Environment, *, changed: bool) -> str:
    """The terms need agreeing to in the browser: first ones, or changed ones."""
    situation = (
        "the Freepod terms of service have changed since you agreed to them."
        if changed
        else "you have not yet agreed to the Freepod terms of service."
    )
    return (
        f"{situation}\n"
        f"  Open this link to agree to them, then run the command again:\n"
        f"    {acceptance_url(env)}"
    )


def refusal(api: ApiClient) -> FreepodError:
    """The platform refused a deploy over the terms, which no file change fixes."""
    try:
        was_changed = changed(read(api))
    except Exception:  # the refusal stands whatever the follow-up read does
        was_changed = False
    return FreepodError(unaccepted(api.env, changed=was_changed))


def explain(status: str, env: Environment, *, changed: bool = False) -> str:
    """Why the deploy cannot proceed, and what would fix it."""
    url = acceptance_url(env)
    if status == VERSION_UNKNOWN:
        return (
            f"this platform does not report which version of its terms is current, "
            f"so they cannot be accepted from the command line.\n"
            f"  Accept them at {url} and run the command again. Nothing has been "
            f"built or deployed."
        )
    if status == NO_TERMINAL:
        return unaccepted(env, changed=changed)
    return (
        "the terms were not accepted, so nothing can be deployed. Nothing has "
        "been built or deployed.\n"
        f"  You can also accept them in the browser: {url}"
    )


def require(
    api: ApiClient,
    *,
    interactive: bool = True,
    echo: Callable[[str], None] = _log,
    ask: Callable[[str], bool] = _ask,
) -> None:
    """Settle the terms, or refuse the deploy before anything is spent."""
    record = read(api)
    status = settle(api, record=record, interactive=interactive, echo=echo, ask=ask)
    if status == ACCEPTED:
        return
    raise FreepodError(explain(status, api.env, changed=changed(record)))
