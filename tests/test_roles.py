import types
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from sn41bot import roles

ROLE_NAMES = ['@everyone', 'OSPITI', 'SN41 COMMUNITY', 'CLAN_B', 'CLAN_A', 'AMBASCIATORE', '[SN41]',
              'ADEPTUS MECHANICUS', 'Server Booster']


def test_build_rolesets_orders_clans_oldest_first():
    rolesets = roles.build_rolesets(ROLE_NAMES)
    assert list(rolesets) == ['[SN41]', 'CLAN_A', 'CLAN_B', 'OSPITI']
    assert rolesets['CLAN_A'] == ['CLAN_A', 'SN41 COMMUNITY']
    assert rolesets['OSPITI'] == ['OSPITI']


def test_build_rolesets_works_with_anchors_swapped():
    names = ['@everyone', 'AMBASCIATORE', 'CLAN_A', 'SN41 COMMUNITY']
    assert list(roles.build_rolesets(names)) == ['[SN41]', 'CLAN_A', 'OSPITI']


def test_build_rolesets_missing_anchor():
    with pytest.raises(roles.RolesetError, match='AMBASCIATORE'):
        roles.build_rolesets(['@everyone', 'SN41 COMMUNITY', 'OSPITI'])


def test_build_rolesets_caps_buttons():
    names = ['SN41 COMMUNITY'] + [f'CLAN_{i}' for i in range(40)] + ['AMBASCIATORE']
    assert len(roles.build_rolesets(names)) == roles.MAX_BUTTONS


def test_clan_role_names():
    assert roles.clan_role_names(roles.build_rolesets(ROLE_NAMES)) == {
        '[SN41]', 'CLAN_A', 'CLAN_B', 'OSPITI', 'SN41 COMMUNITY'}


def test_custom_id_round_trip():
    button = roles.RolesetButton(1234, 'CLAN_A')
    assert button.item.custom_id is not None
    match = roles.RolesetButton.__discord_ui_compiled_template__.fullmatch(button.item.custom_id)
    assert match is not None
    assert match.groupdict() == {'member_id': '1234', 'clan': 'CLAN_A'}


def _guild(member):
    role_objs = {n: types.SimpleNamespace(name=n) for n in ROLE_NAMES}
    guild = types.SimpleNamespace(roles=list(role_objs.values()), get_member=lambda _id: member)
    return guild, role_objs


@pytest.fixture(autouse=True)
def admin_log(monkeypatch):
    log = AsyncMock()
    monkeypatch.setattr(roles, 'send_admin_log', log)
    monkeypatch.setattr(roles.bot, 'get_channel', lambda _id: None)
    monkeypatch.setattr(discord.utils, 'get', lambda it, name: next((r for r in it if r.name == name), None))
    return log


async def test_admin_press_swaps_only_clan_roles():
    member = MagicMock(display_name='m', mention='<@1234>', remove_roles=AsyncMock(), add_roles=AsyncMock())
    guild, r = _guild(member)
    member.roles = [r['OSPITI'], r['Server Booster']]
    admin = MagicMock(spec=discord.Member, roles=[r['ADEPTUS MECHANICUS']], display_name='admin', mention='<@9>', id=9)
    inter = MagicMock(user=admin, guild=guild)
    inter.response.defer = AsyncMock()
    inter.followup.send = AsyncMock()
    inter.message.flags.ephemeral = False
    inter.message.delete = AsyncMock()

    await roles.RolesetButton(1234, 'CLAN_A').callback(inter)

    assert [x.name for x in member.remove_roles.call_args.args] == ['OSPITI']
    assert [x.name for x in member.add_roles.call_args.args] == ['CLAN_A', 'SN41 COMMUNITY']
    inter.message.delete.assert_awaited()


async def test_non_admin_press_is_refused_and_message_kept(admin_log):
    guild, _ = _guild(None)
    user = MagicMock(spec=discord.Member, roles=[], display_name='u', mention='<@5>', id=5, send=AsyncMock())
    inter = MagicMock(user=user, guild=guild)
    inter.response.send_message = AsyncMock()
    inter.message.delete = AsyncMock()

    await roles.RolesetButton(1234, 'CLAN_A').callback(inter)

    inter.response.send_message.assert_awaited()
    inter.message.delete.assert_not_awaited()
    admin_log.assert_awaited()
