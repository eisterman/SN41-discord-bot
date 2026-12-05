from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import discord

from sn41bot import antispam

fp = antispam.spam_fingerprint


def test_fingerprint_rules():
    assert fp('ciao', []) is None
    assert fp('x http://a.b', []) is not None
    assert fp('', [('a.png', 10)]) == fp('', [('a.png', 10)])
    assert fp('', [('a.png', 10)]) != fp('', [('a.png', 11)])
    assert fp('same text here!', []) == fp('  same text here!  ', [])


def test_tracker_counts_and_resets():
    t = antispam.SpamTracker()
    now = datetime.now(UTC)
    assert [t.check(1, 'f', now), t.check(1, 'f', now), t.check(1, 'f', now)] == [1, 2, 3]
    assert t.check(1, 'g', now) == 1
    assert t.check(1, 'g', now + timedelta(minutes=2)) == 1
    assert t.check(1, None, now) == 0
    assert t.check(2, 'f', now) == 1  # Users are tracked separately


async def test_repeated_image_spam_survives_failures(monkeypatch):
    log = AsyncMock()
    monkeypatch.setattr(antispam, 'send_admin_log', log)
    monkeypatch.setattr(antispam, 'spam_tracker', antispam.SpamTracker())
    author = MagicMock(spec=discord.Member, id=7, bot=False, roles=[], mention='<@7>')
    author.name = 'spammer'
    author.send = AsyncMock()
    author.timeout = AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403), 'Missing Permissions'))

    def msg():
        m = MagicMock(guild=object(), webhook_id=None, author=author, content='')
        m.attachments = [MagicMock(filename='scam.png', size=999)]
        m.delete = AsyncMock(side_effect=discord.NotFound(MagicMock(status=404), 'gone'))
        return m

    messages = [msg() for _ in range(3)]
    for m in messages:
        await antispam.on_message_antispam(m)

    assert all(m.delete.await_count == 1 for m in messages)
    author.timeout.assert_awaited()
    assert 'could not be timed out' in log.call_args.args[0]


async def test_admins_are_exempt(monkeypatch):
    monkeypatch.setattr(antispam, 'spam_tracker', antispam.SpamTracker())
    admin_role = MagicMock()
    admin_role.name = 'AMMIRAGLIO'
    author = MagicMock(spec=discord.Member, id=8, bot=False, roles=[admin_role])
    for _ in range(3):
        m = MagicMock(guild=object(), webhook_id=None, author=author, content='same text again and again', attachments=[])
        m.delete = AsyncMock()
        await antispam.on_message_antispam(m)
        m.delete.assert_not_awaited()
