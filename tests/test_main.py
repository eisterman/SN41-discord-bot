import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

import main

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

ROLE_NAMES = ["@everyone", "OSPITI", "SN41 COMMUNITY", "CLAN_B", "CLAN_A", "AMBASCIATORE", "[SN41]", "AMMIRAGLIO", "Booster"]


def named(name: str) -> SimpleNamespace:
    return SimpleNamespace(name=name)


def test_role_sets() -> None:
    sets = main.role_sets(ROLE_NAMES)
    assert [main.label(s) for s in sets] == ["[SN41]", "CLAN_A", "CLAN_B", "OSPITI"]
    assert main.role_names_of(sets[1]) == {"CLAN_A", "SN41 COMMUNITY"}
    assert main.role_names_of(main.Guest()) == {"OSPITI"}
    assert len(main.role_sets(["SN41 COMMUNITY", *(f"C{i}" for i in range(40)), "AMBASCIATORE"])) == main.MAX_BUTTONS
    with pytest.raises(ValueError, match="not in list"):
        main.role_sets(["SN41 COMMUNITY"])


def test_button_custom_id_round_trip() -> None:
    custom_id = main.RoleButton(1234, "CLAN_A").item.custom_id
    assert custom_id is not None
    match = main.RoleButton.__discord_ui_compiled_template__.fullmatch(custom_id)
    assert match is not None
    assert (match["member"], match["label"]) == ("1234", "CLAN_A")


async def test_assign_swaps_only_clan_roles() -> None:
    roles = {n: named(n) for n in ROLE_NAMES}
    member = MagicMock(roles=[roles["OSPITI"], roles["Booster"]], remove_roles=AsyncMock(), add_roles=AsyncMock())
    member.guild.roles = list(roles.values())
    await main.assign(member, "CLAN_A")
    assert [r.name for r in member.remove_roles.call_args.args] == ["OSPITI"]
    assert {r.name for r in member.add_roles.call_args.args} == {"CLAN_A", "SN41 COMMUNITY"}


async def test_non_admin_press_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    admin_log = MagicMock(send=AsyncMock())
    monkeypatch.setattr(main, "channel", lambda *_: admin_log)
    actor = MagicMock(spec=discord.Member, roles=[], mention="<@5>")
    interaction = MagicMock(user=actor)
    interaction.response.send_message = AsyncMock()
    await main.RoleButton(1234, "CLAN_A").callback(interaction)
    interaction.response.send_message.assert_awaited()
    admin_log.send.assert_awaited()


async def test_cambiaruolo_only_in_role_channel() -> None:
    interaction = MagicMock(channel_id=999)
    interaction.response.send_message = AsyncMock()
    callback = cast("Callable[[MagicMock, MagicMock], Awaitable[None]]", main.cambiaruolo.callback)
    await callback(interaction, MagicMock(spec=discord.Member))
    assert f"<#{main.ROLES_ID}>" in interaction.response.send_message.call_args.args[0]


def test_room_number() -> None:
    assert main.room_number("3 Stanza (Gioco)", "Stanza (Gioco)") == 3
    assert main.room_number("Stanza (Gioco)", "Stanza (Gioco)") is None
    assert main.room_number("3 Altro", "Stanza (Gioco)") is None


def voice_channel(name: str, members: list[str]) -> MagicMock:
    return MagicMock(spec=discord.VoiceChannel, name=name, members=members, delete=AsyncMock())


@pytest.fixture
def hub(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    hub = voice_channel("Stanza", [])
    hub.name, hub.position, hub.category = "Stanza", 0, None
    hub.guild.voice_channels = [hub]

    async def create(name: str, **_: object) -> MagicMock:
        await asyncio.sleep(0.01)
        room = voice_channel(name, [])
        room.name = name
        hub.guild.voice_channels.append(room)
        return room

    hub.guild.create_voice_channel = create
    monkeypatch.setattr(main, "channel", lambda *_: hub)
    monkeypatch.setattr(main, "voice_lock", asyncio.Lock())
    return hub


def state(channel: MagicMock | None) -> MagicMock:
    return MagicMock(spec=discord.VoiceState, channel=channel)


def member(*, can_move: bool = True) -> MagicMock:
    error = None if can_move else discord.HTTPException(MagicMock(status=400), "not connected")
    return MagicMock(move_to=AsyncMock(side_effect=error))


async def test_concurrent_joins_get_distinct_rooms(hub: MagicMock) -> None:
    idle, join = state(None), state(hub)
    await asyncio.gather(main.on_voice_state_update(member(), idle, join), main.on_voice_state_update(member(), idle, join))
    assert sorted(main.rooms(hub)) == [1, 2]


async def test_room_limit_sends_easter_egg(hub: MagicMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "MAX_ROOMS", 0)
    joiner = member()
    joiner.send = AsyncMock()
    await main.on_voice_state_update(joiner, state(None), state(hub))
    joiner.move_to.assert_awaited_with(None)
    assert "Vile marrano" in joiner.send.call_args.args[0]


async def test_failed_move_deletes_room(hub: MagicMock) -> None:
    await main.on_voice_state_update(member(can_move=False), state(None), state(hub))
    hub.guild.voice_channels[-1].delete.assert_awaited()


async def test_empty_room_is_deleted(hub: MagicMock) -> None:
    room = voice_channel("1 Stanza", [])
    room.name = "1 Stanza"
    hub.guild.voice_channels.append(room)
    await main.on_voice_state_update(member(), state(room), state(None))
    room.delete.assert_awaited()


def message(author: MagicMock, content: str = "", files: tuple[tuple[str, int], ...] = (), at: int = 0) -> MagicMock:
    msg = MagicMock(author=author, content=content, delete=AsyncMock(side_effect=discord.NotFound(MagicMock(status=404), "gone")))
    msg.attachments = [SimpleNamespace(filename=name, size=size) for name, size in files]
    msg.created_at = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=at)
    return msg


def test_fingerprint() -> None:
    author = MagicMock()
    assert main.fingerprint(message(author, "ciao")) is None
    assert main.fingerprint(message(author, "x http://a.b")) is not None
    assert main.fingerprint(message(author, files=(("a.png", 10),))) != main.fingerprint(message(author, files=(("a.png", 11),)))


async def test_image_spam_is_purged_and_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    admin_log = MagicMock(send=AsyncMock())
    monkeypatch.setattr(main, "channel", lambda *_: admin_log)
    author = MagicMock(spec=discord.Member, id=7, bot=False, roles=[], mention="<@7>", send=AsyncMock())
    author.timeout = AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403), "Missing Permissions"))
    spam = [message(author, files=(("scam.png", 999),), at=i) for i in range(3)]
    for msg in spam:
        await main.anti_spam(msg)
    assert all(msg.delete.await_count == 1 for msg in spam)
    assert "could not be timed out" in admin_log.send.call_args.args[0]


async def test_spam_window_and_admins() -> None:
    author = MagicMock(spec=discord.Member, id=8, bot=False, roles=[], send=AsyncMock())
    first, late = message(author, "same text again", at=0), message(author, "same text again", at=120)
    await main.anti_spam(first)
    await main.anti_spam(late)
    late.delete.assert_not_awaited()
    author.roles = [named("AMMIRAGLIO")]
    repeat = message(author, "same text again", at=121)
    await main.anti_spam(repeat)
    repeat.delete.assert_not_awaited()
