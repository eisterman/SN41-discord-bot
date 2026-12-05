"""Role assignment: clan role-set buttons and /cambiaruolo."""
import re
from collections import OrderedDict
from typing import Any

import discord
from discord import app_commands
from discord.ui import Button, View

from . import config
from .core import bot, gen_event_id, get_text_channel, is_admin, logger, send_admin_log

MAX_BUTTONS = 25  # Discord limit: 5 rows x 5 buttons


class RolesetError(Exception):
    """The server's roles don't match what the role-set logic expects."""


def build_rolesets(role_names: list[str]) -> OrderedDict[str, list[str]]:
    """Map each button label to the role names it assigns.

    role_names is the server's role list from bottom to top. Raises RolesetError if anchor roles are missing.
    """
    missing = [n for n in (config.CLAN_ANCHOR_LOW, config.CLAN_ANCHOR_HIGH) if n not in role_names]
    if missing:
        raise RolesetError(f"Ruoli mancanti nel server: {', '.join(missing)}")
    low_i, high_i = sorted((role_names.index(config.CLAN_ANCHOR_LOW), role_names.index(config.CLAN_ANCHOR_HIGH)))
    clans_name = [config.MAIN_CLAN] + list(reversed(role_names[low_i + 1:high_i]))  # From older to newer
    out = OrderedDict()
    for clan_name in clans_name:
        out[clan_name] = [clan_name, config.CLAN_ANCHOR_LOW]
    out[config.GUEST_ROLE] = [config.GUEST_ROLE]
    if len(out) > MAX_BUTTONS:
        logger.warning(f"Rolesets - {len(out)} role sets, only the first {MAX_BUTTONS} get a button")
        out = OrderedDict(list(out.items())[:MAX_BUTTONS])
    return out


def get_rolesets(guild: discord.Guild) -> OrderedDict[str, list[str]]:
    return build_rolesets([role.name for role in guild.roles])


def clan_role_names(rolesets: OrderedDict[str, list[str]]) -> set[str]:
    """Every role managed by the role-set buttons. Other roles a member has are never touched."""
    return {name for rolenames in rolesets.values() for name in rolenames}


async def warn_illegal_attempt(user: discord.User | discord.Member, event_id: str, admin_msg: str):
    try:
        await user.send(
            "**ATTENZIONE!** E' stato rilevato un tentativo illegale di cambio utente.\n"
            "Tale azione e' stata reportata agli amministratori."
        )
    except discord.HTTPException:
        logger.error(f"[{event_id}] Error sending msg to {user.name}")
    await send_admin_log(admin_msg)


class RolesetButton(discord.ui.DynamicItem[Button], template=r'roleset:(?P<member_id>\d+):(?P<clan>.+)'):
    """Persistent button: member and clan live in the custom_id, so it keeps working after a restart."""

    def __init__(self, member_id: int, clan: str):
        self.member_id = member_id
        self.clan = clan
        super().__init__(Button(label=clan[:80], custom_id=f"roleset:{member_id}:{clan}"[:100]))

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Item[Any], match: re.Match[str], /):
        return cls(int(match['member_id']), match['clan'])

    async def _finish(self, interaction: discord.Interaction):
        """Remove the buttons once the assignment is done (or can't ever be done)."""
        if interaction.message is not None and interaction.message.flags.ephemeral:
            await interaction.edit_original_response(view=None)
        elif interaction.message is not None:
            try:
                await interaction.message.delete()
            except discord.NotFound:
                pass

    async def callback(self, interaction: discord.Interaction):
        event_id = gen_event_id(interaction.user)
        guild = interaction.guild
        if guild is None:  # Role buttons are only ever posted in the server
            return
        target_mention = f"<@{self.member_id}>"

        if not isinstance(interaction.user, discord.Member) or not is_admin(interaction.user):
            logger.warning(f"[{event_id}] Roleset - User {interaction.user.display_name} ILLEGALLY tried to set the role {self.clan} to {target_mention}")
            await interaction.response.send_message("Non hai i permessi per assegnare ruoli.", ephemeral=True)
            await warn_illegal_attempt(
                interaction.user, event_id,
                f"**ATTENZIONE!** UTENTE {interaction.user.mention} HA TENTATO DI CAMBIARE I RUOLI "
                f"(set to {self.clan}) ALL'UTENTE {target_mention} IN MANIERA ILLEGALE!"
            )
            return

        # Deferred update: the original response stays the message holding the buttons, so _finish can edit it.
        await interaction.response.defer()

        member = guild.get_member(self.member_id)
        if member is None:
            try:
                member = await guild.fetch_member(self.member_id)
            except discord.NotFound:
                logger.info(f"[{event_id}] Roleset - Member {self.member_id} is no longer in the server")
                await interaction.followup.send(f"L'utente {target_mention} non è più nel server.", ephemeral=True)
                await self._finish(interaction)
                return

        if is_admin(member):
            logger.warning(f"[{event_id}] Roleset - User {interaction.user.display_name} tried to change roles of the Administrator {member.display_name}")
            await interaction.followup.send("Non puoi cambiare i ruoli di un amministratore.", ephemeral=True)
            await send_admin_log(
                f"**ATTENZIONE!** UTENTE {interaction.user.mention} HA TENTATO DI CAMBIARE I RUOLI "
                f"ALL'UTENTE {member.mention} NONOSTANTE SIA IN UN GRUPPO AMMINISTRATORE!"
            )
            return

        try:
            rolesets = get_rolesets(guild)
        except RolesetError as e:
            logger.error(f"[{event_id}] Roleset - {e}")
            await interaction.followup.send(f"Configurazione ruoli non valida: {e}", ephemeral=True)
            await send_admin_log(f"Assegnazione ruoli fallita: {e}")
            return
        rolenames = rolesets.get(self.clan)
        if rolenames is None:
            await interaction.followup.send(f"Il gruppo {self.clan} non esiste più. Usa /cambiaruolo.", ephemeral=True)
            return
        found = {name: discord.utils.get(guild.roles, name=name) for name in rolenames}
        target_roles = [role for role in found.values() if role is not None]
        missing = [name for name, role in found.items() if role is None]
        if missing:
            await interaction.followup.send(f"Ruoli mancanti: {', '.join(missing)}", ephemeral=True)
            await send_admin_log(f"Assegnazione ruoli fallita, ruoli mancanti: {', '.join(missing)}")
            return

        managed_names = clan_role_names(rolesets)
        to_remove = [r for r in member.roles if r.name in managed_names and r not in target_roles]
        to_add = [r for r in target_roles if r not in member.roles]
        reason = f"Role set {self.clan} by {interaction.user.display_name}"
        try:
            if to_remove:
                await member.remove_roles(*to_remove, reason=reason)
            if to_add:
                await member.add_roles(*to_add, reason=reason)
        except discord.HTTPException as e:
            logger.error(f"[{event_id}] Roleset - Failed to set {self.clan} to {member.display_name}: {e}")
            await interaction.followup.send(
                f"Non sono riuscito a cambiare i ruoli ({e.text or e.status}). "
                "Controlla che il ruolo del bot sia sopra i ruoli dei clan.", ephemeral=True)
            return

        logger.info(f"[{event_id}] Roleset - User {interaction.user.display_name} set role {self.clan} to {member.display_name}")
        await interaction.followup.send(f"Fatto: {member.display_name} → {self.clan}", ephemeral=True)
        await self._finish(interaction)
        channel = get_text_channel(config.ASSIGNROLE_TEXT_CHANNEL_ID)
        if channel is not None:
            await channel.send(
                f"L'utente {member.mention} è stato assegnato da {interaction.user.mention} al gruppo {self.clan}!")


bot.add_dynamic_items(RolesetButton)


def ac_check_if_admin(interaction: discord.Interaction) -> bool:
    return is_admin(interaction.user)


async def send_changerole_msg_with(awaitable_func, user: discord.Member, **kwargs):
    try:
        rolesets = get_rolesets(user.guild)
    except RolesetError as e:
        logger.error(f"Rolesets - Cannot build role buttons for {user.display_name}: {e}")
        await send_admin_log(f"Impossibile creare i pulsanti ruolo per {user.mention}: {e}")
        return
    view = View(timeout=None)
    for clanname in rolesets:
        view.add_item(RolesetButton(user.id, clanname))
    msg = (
        f"E' entrato il nuovo utente {user.mention} ! Che ruolo dobbiamo assegnargli?"
    )
    await awaitable_func(msg, view=view, **kwargs)


@bot.tree.command(description="Apre un messaggio di selezione ruolo per l'utente scelto")
@app_commands.describe(user="L'utente di cui modificare il ruolo")
@app_commands.check(ac_check_if_admin)
@app_commands.default_permissions(move_members=True)
@app_commands.guild_only()
async def cambiaruolo(interaction: discord.Interaction, user: discord.Member):
    target_user = user  # The decorators expect explicitly a user argument.
    event_id = gen_event_id(interaction.user)
    channel = get_text_channel(config.ASSIGNROLE_TEXT_CHANNEL_ID)
    if channel is None:
        await interaction.response.send_message("Canale assegnazione ruoli non trovato, avvisa un admin.", ephemeral=True)
        return
    if interaction.channel != channel:
        wrong_channel = getattr(interaction.channel, 'name', 'unknown')
        logger.info(f"[{event_id}] /cambiaruolo - Member {interaction.user.display_name} used /cambiaruolo in the wrong channel {wrong_channel}")
        # noinspection PyUnresolvedReferences
        await interaction.response.send_message(f"Non puoi usare /cambiaruolo fuori da {channel.name}!", ephemeral=True)
        return
    if is_admin(target_user):
        logger.warning(f"[{event_id}] /cambiaruolo - Member {interaction.user.display_name} tried to change role to the Administrator {target_user.display_name}")
        await interaction.response.send_message("Non puoi cambiare i ruoli di un amministratore.", ephemeral=True)
        await warn_illegal_attempt(
            interaction.user, event_id,
            f"**ATTENZIONE!** UTENTE {interaction.user.mention} HA TENTATO DI CAMBIARE I RUOLI "
            f"ALL'UTENTE {target_user.mention} NONOSTANTE SIA IN UN GRUPPO AMMINISTRATORE!"
        )
        return
    logger.info(f"[{event_id}] /cambiaruolo - Member {interaction.user.display_name} asked a change role message for {target_user.display_name}")
    # noinspection PyUnresolvedReferences
    await send_changerole_msg_with(interaction.response.send_message, target_user, ephemeral=True)
