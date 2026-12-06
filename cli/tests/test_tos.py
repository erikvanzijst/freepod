"""Terms of Service acceptance, in `login` and in deploy preflight."""

from __future__ import annotations

import pytest

from freepod import FreepodError
from freepod.tos import (
    ACCEPTED,
    AGREEMENT,
    DECLINED,
    DOCUMENTS,
    NO_TERMINAL,
    VERSION_UNKNOWN,
    accepted,
    current_version,
    document_urls,
    read,
    refusal,
    require,
    settle,
)

from test_deploy import TOS_VERSION, Platform, project_at, run

UI_COPY = (
    "I agree to the Freepod Terms of Service and Acceptable Use Policy, and "
    "acknowledge the Privacy Policy."
)


def unaccepted(**kwargs):
    return Platform(tos_version=None, **kwargs)


class Asker:
    """Stands in for the confirmation prompt, recording what it was shown."""

    def __init__(self, answer=True):
        self.answer = answer
        self.questions = []

    def __call__(self, question):
        self.questions.append(question)
        return self.answer


# --------------------------------------------------------------------------
# The document
# --------------------------------------------------------------------------


def test_the_prompt_is_the_web_uis_copy_verbatim():
    """The wording is the consent record. Paraphrasing it in a second client
    would mean two users agreed to two different sentences."""
    assert AGREEMENT == UI_COPY


def test_all_three_documents_are_named_and_linked(env):
    urls = document_urls(env)

    assert [title for title, _ in urls] == [
        "Terms of Service",
        "Acceptable Use Policy",
        "Privacy Policy",
    ]
    assert [url for _, url in urls] == [
        "https://freepod.eu/legal/terms",
        "https://freepod.eu/legal/aup",
        "https://freepod.eu/legal/privacy",
    ]


def test_the_documents_are_linked_on_the_environment_being_deployed_to(dev_env):
    """A dev deploy must not point at production's terms."""
    assert all("dev.freepod.eu" in url for _, url in document_urls(dev_env))


def test_an_unaccepted_account_is_a_document_not_an_error(make_api):
    """The platform models 'not accepted' as a 200 with null fields."""
    api, _, _ = make_api(unaccepted())

    record = read(api)

    assert record["version"] is None
    assert accepted(record) is False
    assert current_version(record) == TOS_VERSION


# --------------------------------------------------------------------------
# The version is learned, never carried
# --------------------------------------------------------------------------


def test_the_accepted_version_is_whatever_the_platform_reports(make_api):
    """Never a constant in this client: it is a release constant of the *API*
    image, and a stale copy would 409 every user until they upgraded."""
    api, _, _ = make_api(unaccepted(tos_current="2031-12-25"))
    asker = Asker(answer=True)

    assert settle(api, echo=lambda _m: None, ask=asker) == ACCEPTED


def test_no_terms_version_is_hardcoded_in_the_client():
    """The counterpart of `test_no_other_platform_bound_is_hardcoded`: a date
    literal here is the bug this whole indirection exists to prevent."""
    import re
    from pathlib import Path

    import freepod

    root = Path(freepod.__file__).parent
    for module in root.glob("*.py"):
        found = re.findall(r"\b(20\d\d-\d\d-\d\d)\b", module.read_text(encoding="utf-8"))
        assert not found, f"{module.name} carries a hardcoded date: {found}"


def test_an_api_that_does_not_report_the_version_offers_nothing(make_api, env):
    """Submitting a guessed version is precisely the 409 being guarded against,
    so nothing is shown and nothing is asked."""
    api, recorder, _ = make_api(unaccepted(tos_current=None))
    said = []
    asker = Asker(answer=True)

    assert settle(api, echo=said.append, ask=asker) == VERSION_UNKNOWN

    assert asker.questions == []
    assert said == []
    assert "POST" not in [r.method for r in recorder.requests]


def test_an_unreported_version_is_not_blamed_on_the_user(env):
    """The user may well have agreed. Reporting a platform gap as a decline
    tells them to change an answer that was never the problem."""
    from freepod.tos import explain

    message = explain(VERSION_UNKNOWN, env)

    assert "does not report which version" in message
    assert f"{env.api_base}/settings/terms" in message
    assert "not accepted" not in message


def test_a_changed_version_between_reading_and_accepting_is_reported(make_api):
    api, _, _ = make_api(unaccepted(tos_post_status=409))

    with pytest.raises(FreepodError) as raised:
        settle(api, echo=lambda _m: None, ask=Asker(answer=True))

    assert "the terms changed" in str(raised.value)


# --------------------------------------------------------------------------
# Accepting
# --------------------------------------------------------------------------


def test_accepting_records_the_version_the_platform_reported(make_api):
    platform = unaccepted()
    api, _, _ = make_api(platform)

    assert settle(api, echo=lambda _m: None, ask=Asker(answer=True)) == ACCEPTED
    assert platform.bodies["tos"] == {"version": TOS_VERSION}


def test_an_account_on_an_older_version_is_asked_again(make_api):
    """An older acceptance does not count once the terms change: the platform
    refuses a deploy until the current version is accepted."""
    platform = Platform(tos_version="2026-01-01", tos_current="2026-07-01")
    api, _, _ = make_api(platform)
    said = []
    asker = Asker()

    assert settle(api, echo=said.append, ask=asker) == ACCEPTED

    assert asker.questions == [AGREEMENT]
    assert any("have changed since you accepted them" in line for line in said)
    assert platform.bodies["tos"] == {"version": "2026-07-01"}


def test_changed_terms_without_a_terminal_say_they_changed(make_api):
    api, _, _ = make_api(Platform(tos_version="2026-01-01", tos_current="2026-07-01"))

    with pytest.raises(FreepodError) as raised:
        require(api, interactive=False, echo=lambda _m: None)

    assert "have changed since you agreed to them" in str(raised.value)
    assert f"{api.env.api_base}/settings/terms" in str(raised.value)


def test_an_already_accepted_account_is_never_asked(make_api):
    platform = Platform()
    api, _, _ = make_api(platform)
    asker = Asker()

    assert settle(api, echo=lambda _m: None, ask=asker) == ACCEPTED
    assert asker.questions == []
    assert "tos" not in platform.bodies


def test_declining_records_nothing(make_api):
    platform = unaccepted()
    api, _, _ = make_api(platform)

    assert settle(api, echo=lambda _m: None, ask=Asker(answer=False)) == DECLINED
    assert "tos" not in platform.bodies


def test_the_documents_are_shown_before_the_question(make_api):
    """Nobody can agree to something they were not offered."""
    api, _, _ = make_api(unaccepted())
    said = []

    settle(api, echo=said.append, ask=Asker(answer=True))

    shown = "\n".join(said)
    for title, _ in DOCUMENTS:
        assert title in shown


def test_a_non_interactive_run_neither_asks_nor_accepts(make_api):
    platform = unaccepted()
    api, _, _ = make_api(platform)
    asker = Asker()

    assert settle(api, interactive=False, echo=lambda _m: None, ask=asker) == NO_TERMINAL
    assert asker.questions == []
    assert "tos" not in platform.bodies


# --------------------------------------------------------------------------
# `require` — the deploy gate
# --------------------------------------------------------------------------


def test_require_passes_once_accepted(make_api):
    api, _, _ = make_api(unaccepted())
    require(api, echo=lambda _m: None, ask=Asker(answer=True))


def test_require_refuses_a_decline_and_says_nothing_was_built(make_api):
    api, _, _ = make_api(unaccepted())

    with pytest.raises(FreepodError) as raised:
        require(api, echo=lambda _m: None, ask=Asker(answer=False))

    assert "nothing" in str(raised.value).lower()
    assert f"{api.env.api_base}/settings/terms" in str(raised.value)


def test_require_without_a_terminal_names_how_to_accept(make_api):
    api, _, _ = make_api(unaccepted())

    with pytest.raises(FreepodError) as raised:
        require(api, interactive=False, echo=lambda _m: None)

    assert f"{api.env.api_base}/settings/terms" in str(raised.value)


# --------------------------------------------------------------------------
# Preflight integration
# --------------------------------------------------------------------------


def test_no_flag_accepts_the_terms_on_the_operators_behalf(make_api, tmp_path):
    """The counterpart of the test above, stated as a property of the surface:
    consent is only ever recorded from an affirmative answer to the prompt.
    """
    from freepod.cli import cli

    flags = []
    for command in cli.commands.values():
        flags.extend(option.name for option in command.params)
    assert not any("accept" in name or "tos" in name or "terms" in name for name in flags)


def test_a_deploy_to_an_existing_deployment_settles_the_terms_before_building(
    make_api, tmp_path
):
    """Every deploy needs the current terms, not only the first. Preflight
    settles them, so a refusal costs one read rather than a spent build."""
    from test_deploy import deployment

    platform = Platform(
        tos_version="2026-01-01",
        tos_current=TOS_VERSION,
        reads=[deployment(status="ready", generation=3)],
    )
    project_at(tmp_path, pointer={"id": deployment()["id"], "name": "custom-d8dtx4"})

    with pytest.raises(FreepodError) as raised:
        run(make_api, platform, tmp_path, interactive=False)

    assert "have changed since you agreed to them" in str(raised.value)
    assert not any("/builds" in path for path in platform.paths())


def test_a_deploy_with_the_current_terms_accepted_asks_nothing(make_api, tmp_path):
    from test_deploy import deployment

    platform = Platform(
        reads=[
            deployment(status="ready", generation=3),
            deployment(status="ready", generation=4),
        ],
        update=deployment(status="provisioning", generation=4),
    )
    project_at(tmp_path, pointer={"id": deployment()["id"], "name": "custom-d8dtx4"})

    run(make_api, platform, tmp_path, interactive=False)

    assert "tos" not in platform.bodies


@pytest.mark.parametrize(
    "platform, expected",
    [
        (Platform(tos_version=None), "you have not yet agreed"),
        (Platform(tos_version="2026-01-01", tos_current="2026-07-01"), "have changed since you agreed"),
    ],
)
def test_a_refused_deploy_says_whether_the_terms_are_new_or_changed(make_api, platform, expected):
    api, _, _ = make_api(platform)

    message = str(refusal(api))

    assert expected in message
    assert f"{api.env.api_base}/settings/terms" in message
