"""SN41 Discord bot: welcome and clan roles, numbered voice rooms, anti-spam."""

import asyncio
import logging
import os
import random
import re
from contextlib import suppress
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, assert_never, override

import discord
from discord.ext import commands

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
log = logging.getLogger("SN41-Bot")

# Read at import: a missing or non-numeric variable stops the bot before it connects.
TOKEN = os.environ["DISCORD_BOT_SECRET_KEY"]
VOICE_HUB_ID, GENERAL_ID, ROLES_ID, ADMIN_LOG_ID = (
    int(os.environ[f"DISCORD_{name}"])
    for name in ("DUPLICATE_VOICE_CHANNEL", "GENERAL_TEXT_CHANNEL", "ASSIGNROLE_TEXT_CHANNEL", "ADMIN_LOG_CHANNEL")
)

ADMIN_ROLES = frozenset({"ADEPTUS MECHANICUS", "AMMIRAGLIO", "RECLUTATORE [SN41]", "BOT"})
COMMUNITY, AMBASSADOR, MAIN_CLAN, GUEST = "SN41 COMMUNITY", "AMBASCIATORE", "[SN41]", "OSPITI"
MAX_BUTTONS, MAX_ROOMS = 25, 50
SPAM_MIN_CHARS, SPAM_WINDOW, SPAM_TIMEOUT = 10, timedelta(minutes=1), timedelta(minutes=5)
SPAM_FIRST_HIT = 2  # The 2nd identical message deletes both; later ones also time out

WELCOME = (
    "Benvenuto in **SN41 COMMUNITY** {}!\n"
    "Modifica il tuo soprannome nel nostro discord in modo che coincida con il tuo nickname in gioco e "
    "se vuoi metti il tuo nome tra parentesi.\n"
    "Se sei interessato ad entrare nel clan, non esitare a contattare uno degli admin.\n"
    "Buona permanenza !"
)
SPAM_WARNING = (
    "Rilevati messaggi ripetuti.\nMessaggi precedenti cancellati.\n"
    "Ulteriori invii dello stesso messaggio di seguito risulteranno in un timeout di 5 minuti.\n\n"
    "In caso di domande o falsi positivi, contattare @eisterman"
)
GOODBYES = [line.strip() for line in Path("goodbye_phrases.txt").read_text().splitlines() if line.strip()]

bot = commands.Bot(
    command_prefix="!",
    intents=discord.Intents(guilds=True, members=True, voice_states=True, guild_messages=True, message_content=True),
    # Never ping @everyone or roles, even when echoing names or quoted spam.
    allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True),
)


def channel[T](channel_id: int, kind: type[T]) -> T:
    found = bot.get_channel(channel_id)
    if not isinstance(found, kind):
        msg = f"Channel {channel_id} is not a {kind.__name__} the bot can see"
        raise TypeError(msg)
    return found


def is_admin(user: discord.Member | discord.User) -> bool:
    return isinstance(user, discord.Member) and any(role.name in ADMIN_ROLES for role in user.roles)


# --- Clan roles -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Clan:
    name: str


@dataclass(frozen=True)
class Guest:
    pass


RoleSet = Clan | Guest


def role_sets(role_names: list[str]) -> list[RoleSet]:
    """Clans are the roles between COMMUNITY and AMBASSADOR (bottom to top). Raises ValueError if either is missing."""
    low, high = sorted((role_names.index(COMMUNITY), role_names.index(AMBASSADOR)))
    clans = [MAIN_CLAN, *reversed(role_names[low + 1 : high])]
    return [*(Clan(name) for name in clans), Guest()][:MAX_BUTTONS]


def label(role_set: RoleSet) -> str:
    match role_set:
        case Clan(name):
            return name
        case Guest():
            return GUEST
        case _:
            assert_never(role_set)


def role_names_of(role_set: RoleSet) -> set[str]:
    match role_set:
        case Clan(name):
            return {name, COMMUNITY}
        case Guest():
            return {GUEST}
        case _:
            assert_never(role_set)


def role_prompt(member: discord.Member) -> tuple[str, discord.ui.View]:
    view = discord.ui.View(timeout=None)
    for role_set in role_sets([role.name for role in member.guild.roles]):
        view.add_item(RoleButton(member.id, label(role_set)))
    return f"E' entrato il nuovo utente {member.mention} ! Che ruolo dobbiamo assegnargli?", view


async def assign(member: discord.Member, choice: str) -> None:
    """Swap the member's clan roles for `choice`; every other role is kept."""
    sets = {label(role_set): role_set for role_set in role_sets([role.name for role in member.guild.roles])}
    wanted = role_names_of(sets[choice])
    managed = set[str]().union(*map(role_names_of, sets.values()))
    await member.remove_roles(*(role for role in member.roles if role.name in managed - wanted))
    await member.add_roles(*(role for role in member.guild.roles if role.name in wanted))


class RoleButton(discord.ui.DynamicItem[discord.ui.Button[discord.ui.View]], template=r"roleset:(?P<member>\d+):(?P<label>.+)"):
    """Persistent: member and clan live in the custom_id, so buttons survive restarts."""

    def __init__(self, member_id: int, choice: str) -> None:
        super().__init__(discord.ui.Button(label=choice, custom_id=f"roleset:{member_id}:{choice}"))
        self.member_id, self.choice = member_id, choice

    @classmethod
    @override
    async def from_custom_id(cls, _interaction: discord.Interaction, _item: discord.ui.Item[Any], match: re.Match[str], /) -> "RoleButton":
        return cls(int(match["member"]), match["label"])

    @override
    async def callback(self, interaction: discord.Interaction) -> None:
        actor = interaction.user
        member = interaction.guild.get_member(self.member_id) if interaction.guild else None
        if not is_admin(actor) or (member is not None and is_admin(member)):
            await interaction.response.send_message("Non hai i permessi per questa assegnazione.", ephemeral=True)
            await channel(ADMIN_LOG_ID, discord.TextChannel).send(
                f"**ATTENZIONE!** {actor.mention} ha tentato di assegnare {self.choice} a <@{self.member_id}>."
            )
            return
        await interaction.response.defer()
        try:
            if member is None:
                await interaction.edit_original_response(content=f"<@{self.member_id}> non è più nel server.", view=None)
                return
            await assign(member, self.choice)
        except (KeyError, ValueError, discord.HTTPException) as error:
            log.exception("Role assignment failed")
            await interaction.followup.send(f"Assegnazione fallita: {error}", ephemeral=True)
            return
        log.info("%s set %s to %s", actor, self.choice, member)
        await interaction.edit_original_response(
            content=f"L'utente {member.mention} è stato assegnato da {actor.mention} al gruppo {self.choice}!", view=None
        )


bot.add_dynamic_items(RoleButton)


@bot.tree.command(description="Apre un messaggio di selezione ruolo per l'utente scelto")
@discord.app_commands.default_permissions(move_members=True)
@discord.app_commands.guild_only()
async def cambiaruolo(interaction: discord.Interaction, user: discord.Member) -> None:
    if interaction.channel_id != ROLES_ID:  # One place for every role change
        await interaction.response.send_message(f"Usa /cambiaruolo solo in <#{ROLES_ID}>!", ephemeral=True)
        return
    if not is_admin(interaction.user) or is_admin(user):
        await interaction.response.send_message("Non hai i permessi per questa assegnazione.", ephemeral=True)
        return
    text, view = role_prompt(user)
    await interaction.response.send_message(text, view=view)


@bot.listen()
async def on_member_join(member: discord.Member) -> None:
    embed = discord.Embed(description=WELCOME.format(member.display_name), colour=discord.Colour.gold())
    embed.set_image(url="attachment://image.png")
    with suppress(discord.HTTPException):  # Members can block DMs
        await member.send(file=discord.File("discord_msg_img.png", filename="image.png"), embed=embed)
    try:
        text, view = role_prompt(member)
    except ValueError:
        await channel(ADMIN_LOG_ID, discord.TextChannel).send(
            f"Ruoli {COMMUNITY} o {AMBASSADOR} mancanti: nessun pulsante per {member.mention}."
        )
        return
    await channel(ROLES_ID, discord.TextChannel).send(text, view=view)


@bot.listen()
async def on_member_remove(member: discord.Member) -> None:
    await channel(GENERAL_ID, discord.TextChannel).send(random.choice(GOODBYES).format(member.display_name))


# --- Voice rooms: derived from channel names, so there is no state to lose on restart ---------

voice_lock = asyncio.Lock()


def room_number(channel_name: str, hub_name: str) -> int | None:
    match = re.fullmatch(rf"(\d+) {re.escape(hub_name)}", channel_name)
    return int(match[1]) if match else None


def rooms(hub: discord.VoiceChannel) -> dict[int, discord.VoiceChannel]:
    siblings = hub.category.voice_channels if hub.category else hub.guild.voice_channels
    return {n: c for c in siblings if (n := room_number(c.name, hub.name)) is not None}


@bot.listen()
async def on_ready() -> None:
    log.info("Logged in as %s", bot.user)
    async with voice_lock:
        for room in rooms(channel(VOICE_HUB_ID, discord.VoiceChannel)).values():
            if not room.members:
                await room.delete(reason="Empty room left from before a restart")


@bot.listen()
async def on_voice_state_update(member: discord.Member, before: discord.VoiceState, after: discord.VoiceState) -> None:
    if before.channel == after.channel:  # Mute, deafen, stream...
        return
    hub = channel(VOICE_HUB_ID, discord.VoiceChannel)
    async with voice_lock:
        existing = rooms(hub)
        left = before.channel
        if left is not None and left in existing.values() and not left.members:
            with suppress(discord.NotFound):
                await left.delete(reason="Room empty")
        if after.channel != hub:
            return
        if len(existing) >= MAX_ROOMS:
            await member.move_to(None)
            with suppress(discord.HTTPException):
                await member.send(f"Vile marrano! Limite stanze a {MAX_ROOMS}! 🗿🗿🗿")
            return
        number = next(n for n in range(1, MAX_ROOMS + 2) if n not in existing)
        room = await hub.guild.create_voice_channel(
            f"{number} {hub.name}", category=hub.category, overwrites=hub.overwrites, position=hub.position + number
        )
        try:
            await member.move_to(room)
        except discord.HTTPException:  # They left voice before the room was ready
            await room.delete(reason="Member left before being moved")


# --- Anti-spam -------------------------------------------------------------------------------

spam_runs: dict[int, list[discord.Message]] = {}  # author id -> current run of identical messages


def fingerprint(message: discord.Message) -> str | None:
    """What makes two messages 'the same'. None if the message is too small to count."""
    text = message.content.strip()
    if len(text) < SPAM_MIN_CHARS and "http" not in text:
        text = ""
    files = sorted(f"{a.filename}:{a.size}" for a in message.attachments)
    return "\n".join([text, *files]) if text or files else None


@bot.listen("on_message")
async def anti_spam(message: discord.Message) -> None:
    author = message.author
    if not isinstance(author, discord.Member) or author.bot or is_admin(author):
        return
    run = spam_runs.get(author.id, [])
    key = fingerprint(message)
    if key is None or not run or fingerprint(run[0]) != key or message.created_at - run[0].created_at > SPAM_WINDOW:
        spam_runs[author.id] = [message] if key is not None else []
        return
    run.append(message)
    log.warning("Spam from %s (n=%d)", author, len(run))
    for spam in run if len(run) == SPAM_FIRST_HIT else run[-1:]:  # Earlier ones are already gone
        with suppress(discord.NotFound):
            await spam.delete()
    with suppress(discord.HTTPException):
        await author.send(SPAM_WARNING)
    if len(run) > SPAM_FIRST_HIT:
        try:
            await author.timeout(SPAM_TIMEOUT, reason="Spamming")
            outcome = "timeouted"
        except discord.HTTPException as error:
            outcome = f"could not be timed out ({error.text})"
        await channel(ADMIN_LOG_ID, discord.TextChannel).send(f"User {author.mention} {outcome} for repeated msg:\n{key[:1500]}")


@bot.command()
@commands.has_role("ADEPTUS MECHANICUS")
async def sync_commands_here(ctx: commands.Context[commands.Bot]) -> None:
    if ctx.guild:
        bot.tree.copy_global_to(guild=ctx.guild)
        await bot.tree.sync(guild=ctx.guild)
        await ctx.send("Commands sync with this server")


if __name__ == "__main__":
    bot.run(TOKEN, log_handler=None)
