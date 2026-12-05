import asyncio
import types
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from sn41bot import voice


def test_next_room_number():
    assert voice.next_room_number(set()) == 1
    assert voice.next_room_number({1, 2, 4}) == 3
    assert voice.next_room_number({2}) == 1


def test_room_name_pattern():
    pattern = voice.room_name_pattern('Stanza (Gioco)')
    assert pattern.match('3 Stanza (Gioco)')[1] == '3'
    assert pattern.match('Stanza (Gioco)') is None
    assert pattern.match('3 Altro') is None


def _vc(id, name, members):
    c = MagicMock(spec=discord.VoiceChannel)
    c.id, c.name, c.members, c.delete = id, name, members, AsyncMock()
    return c


@pytest.fixture
def base(monkeypatch):
    voice.created_channels.clear()
    voice.voice_lock = asyncio.Lock()
    b = _vc(100, 'Stanza', [])
    b.position = 0
    counter = iter(range(500, 600))

    async def create_vc(**kw):
        await asyncio.sleep(0.01)
        return _vc(next(counter), kw['name'], [])
    b.guild.create_voice_channel = create_vc
    monkeypatch.setattr(voice.bot, 'get_channel', lambda _id: b)
    return b


def _member(fail=False):
    exc = discord.HTTPException(MagicMock(status=400), 'not connected') if fail else None
    return MagicMock(display_name='m', move_to=AsyncMock(side_effect=exc))


JOIN = types.SimpleNamespace
NONE = types.SimpleNamespace(channel=None)


async def test_adopt_existing_rooms(base):
    occupied, empty, other = _vc(201, '1 Stanza', ['a']), _vc(202, '2 Stanza', []), _vc(300, 'Altro', [])
    base.category.voice_channels = [base, occupied, empty, other]
    await voice.adopt_existing_rooms()
    assert voice.created_channels == {1: 201}
    empty.delete.assert_awaited()
    other.delete.assert_not_awaited()


async def test_concurrent_joins_get_distinct_numbers(base):
    join = JOIN(channel=base)
    await asyncio.gather(voice.on_voice_state_update(_member(), NONE, join),
                         voice.on_voice_state_update(_member(), NONE, join))
    assert sorted(voice.created_channels) == [1, 2]


async def test_failed_move_removes_room(base):
    await voice.on_voice_state_update(_member(fail=True), NONE, JOIN(channel=base))
    assert voice.created_channels == {}


async def test_room_deleted_by_hand_frees_number(base):
    room = _vc(201, '1 Stanza', [])
    room.delete = AsyncMock(side_effect=discord.NotFound(MagicMock(status=404), 'gone'))
    voice.created_channels[1] = 201
    await voice.on_voice_state_update(_member(), JOIN(channel=room), NONE)
    assert voice.created_channels == {}
