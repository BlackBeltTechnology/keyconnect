"""Account names (subscription-accounts "Account names", "Several accounts of one provider"): default names
"Claude", "Claude 2", a name chosen at connect, rename rules, `kc_label` on the deployment, and the
same-identity answer for the owner's own account."""

import pytest
from keyconnect_api.accounts import definitions, logins, naming
from keyconnect_api.db.models import Account, AuditEvent
from keyconnect_api.errors import KeyConnectError
from sqlalchemy import func, select

OWN_CLAUDE = (
    "This Claude account (acct-1@example.com) is already connected as 'Work'. To add another one, sign out of "
    "claude.ai in your "
    "browser first, or use another browser profile."
)


async def connect(deps, fake, user="ben", provider="claude", account="acct-1", group="g-platform", label=None):
    st = await logins.start(deps, user, group, provider, label=label)
    return await logins.finish_redirect(deps, user, st.login_id, fake.approve(st.authorize_url, account))


async def _label(deps, aid) -> str:
    async with deps.sessions() as s:
        return (await s.get(Account, aid)).label


async def test_default_names_number_per_owner(deps, fake_oauth):
    a = await connect(deps, fake_oauth, account="acct-1")
    b = await connect(deps, fake_oauth, account="acct-2")
    c = await connect(deps, fake_oauth, "priya", account="acct-3")
    assert (a.status, b.status, c.status) == ("done", "done", "done")
    assert [await _label(deps, x.account_id) for x in (a, b, c)] == ["Claude", "Claude 2", "Claude"]


async def test_default_name_takes_the_first_free_number(deps, fake_oauth):
    a = await connect(deps, fake_oauth, account="acct-1")
    await connect(deps, fake_oauth, account="acct-2")  # Claude 2
    await naming.rename(deps, "ben", a.account_id, "Work")  # "Claude" is free again
    c = await connect(deps, fake_oauth, account="acct-3")
    assert await _label(deps, c.account_id) == "Claude"


async def test_name_chosen_at_connect_reaches_the_deployment(deps, fake_oauth, fake_litellm):
    done = await connect(deps, fake_oauth, label="  Work  ")
    assert await _label(deps, done.account_id) == "Work"
    dep = next(iter(fake_litellm.deployments.values()))
    assert dep["model_info"]["kc_label"] == "Work"


@pytest.mark.parametrize(
    ("raw", "status"),
    [("", 400), ("   ", 400), ("x" * 41, 400), ("Wo\x07rk", 400), ("Wo\u202erk", 400), ("Line\nbreak", 400)],
)
async def test_name_at_connect_checked_before_the_login(deps, fake_oauth, raw, status):
    with pytest.raises(KeyConnectError) as e:
        await logins.start(deps, "ben", "g-platform", "claude", label=raw)
    assert e.value.status == status


async def test_name_at_connect_must_be_free(deps, fake_oauth):
    await connect(deps, fake_oauth, label="Work")
    with pytest.raises(KeyConnectError) as e:
        await logins.start(deps, "ben", "g-platform", "chatgpt", label="work")
    assert e.value.status == 409 and e.value.message == "You already have an account named 'Work'."
    st = await logins.start(deps, "priya", "g-platform", "chatgpt", label="Work")  # per owner only
    assert st.login_id


async def test_name_taken_while_signing_in_gets_a_number(deps, fake_oauth):
    st = await logins.start(deps, "ben", "g-platform", "claude", label="Work")
    await connect(deps, fake_oauth, account="acct-9", label="Work")
    done = await logins.finish_redirect(deps, "ben", st.login_id, fake_oauth.approve(st.authorize_url, "acct-1"))
    assert await _label(deps, done.account_id) == "Work 2"


async def test_rename_rules(deps, fake_oauth, fake_litellm):
    a = await connect(deps, fake_oauth, account="acct-1")
    b = await connect(deps, fake_oauth, account="acct-2")
    acc = await naming.rename(deps, "ben", a.account_id, "  Work  ")
    assert acc.label == "Work" and await _label(deps, a.account_id) == "Work"
    dep = fake_litellm.deployments[f"kc-acct-{a.account_id}"]
    assert dep["model_info"]["kc_label"] == "Work"
    assert (await naming.rename(deps, "ben", a.account_id, "work")).label == "work"  # its own name, other case
    for raw in ("", " ", "x" * 41, "a\tb", "a\x00b", "a\u200fb"):
        with pytest.raises(KeyConnectError) as e:
            await naming.rename(deps, "ben", b.account_id, raw)
        assert e.value.status == 400, raw
    assert (await naming.rename(deps, "ben", b.account_id, "x" * 40)).label == "x" * 40
    with pytest.raises(KeyConnectError) as e:
        await naming.rename(deps, "ben", b.account_id, "WORK")
    assert e.value.status == 409 and e.value.message == "You already have an account named 'work'."
    with pytest.raises(KeyConnectError) as e:
        await naming.rename(deps, "priya", b.account_id, "Mine")
    assert e.value.status == 404
    async with deps.sessions() as s:
        n = (await s.execute(select(func.count()).where(AuditEvent.action == "account.rename"))).scalar_one()
    assert n == 3


async def test_rename_survives_a_litellm_failure(deps, fake_oauth, fake_litellm):
    a = await connect(deps, fake_oauth)
    fake_litellm.fail["/model/update"] = [500]
    assert (await naming.rename(deps, "ben", a.account_id, "Work")).label == "Work"


async def test_same_identity_names_the_owners_account(deps, fake_oauth):
    await connect(deps, fake_oauth, account="acct-1", label="Work")
    dup = await connect(deps, fake_oauth, account="acct-1")
    assert dup.status == "failed" and dup.message == OWN_CLAUDE
    other = await connect(deps, fake_oauth, "priya", account="acct-1")
    assert other.message == "This account can't be connected here"  # someone else's: generic, names nothing
    async with deps.sessions() as s:
        assert (await s.execute(select(func.count()).select_from(Account))).scalar_one() == 1
        dups = (await s.execute(select(func.count()).where(AuditEvent.action == "account.duplicate"))).scalar_one()
    assert dups == 2


@pytest.mark.parametrize(
    ("pid", "hint"),
    [
        ("chatgpt", "sign out of chatgpt.com in your browser first, or use another browser profile."),
        ("gemini", "choose a different account when you sign in."),  # Google's account chooser
    ],
)
async def test_same_identity_message_per_provider(deps, fake_oauth, pid, hint):
    await connect(deps, fake_oauth, provider=pid, account="p-1", label="Work")
    dup = await connect(deps, fake_oauth, provider=pid, account="p-1")
    name = {"chatgpt": "ChatGPT", "gemini": "Gemini"}[pid]
    assert (
        dup.message
        == f"This {name} account (p-1@example.com) is already connected as 'Work'. To add another one, {hint}"
    )


async def test_pasted_key_connected_twice_by_its_owner(deps):
    await logins.connect_api_key(deps, "ben", "g-platform", "deepseek", {"api_key": "sk-ds-1"}, 50, None, label="Team")
    with pytest.raises(KeyConnectError) as e:
        await logins.connect_api_key(deps, "ben", "g-platform", "deepseek", {"api_key": "sk-ds-1"}, 50, None)
    assert e.value.status == 409 and e.value.message == "This key is already connected as 'Team'."


async def test_pasted_key_default_names(deps):
    a = await logins.connect_api_key(deps, "ben", "g-platform", "deepseek", {"api_key": "sk-ds-1"}, 50, None)
    b = await logins.connect_api_key(deps, "ben", "g-platform", "deepseek", {"api_key": "sk-ds-2"}, 50, None)
    assert (a.label, b.label) == ("DeepSeek", "DeepSeek 2")


def test_clean_and_shown():
    assert naming.clean("  Work ") == "Work"
    assert naming.clean("Über Team 🚀") == "Über Team 🚀"
    for bad in ("", "\u00a0", "x" * 41, "a\x1bb", "a\u2028b", "a\u200bb"):
        with pytest.raises(KeyConnectError):
            naming.clean(bad)
    assert naming.numbered("Claude", 2) == "Claude 2"
    assert len(naming.numbered("x" * 40, 12)) == 40
    assert naming.shown("Claude", "Claude") == "Claude"
    assert naming.shown("Claude 2", "Claude") == "Claude 2"
    assert naming.shown("Work", "Claude") == "'Work' (Claude)"


def test_same_identity_with_an_account_chooser_needs_no_sign_out():
    shipped = definitions.shipped()
    assert naming.same_identity(shipped["gemini"], "Gemini") == (
        "This Gemini account is already connected as 'Gemini'. To add another one, choose a different account "
        "when you sign in."
    )
    assert naming.same_identity(shipped["claude"], "Work").startswith(
        "This Claude account is already connected as 'Work'. To add another one, sign out of claude.ai"
    )
