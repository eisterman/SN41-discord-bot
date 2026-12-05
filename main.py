#!/usr/bin/env python3
import os
import re
import sys
import asyncio
import random
import logging
import secrets
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from hashlib import md5
import discord
from discord import app_commands
from discord.ext import commands
from discord.ui import Button, View

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger('SN41-Bot')


def _require_env(name: str) -> str:
    value = os.environ.get(name, '').strip()
    if not value:
        logger.critical(f"Missing required environment variable {name}")
        sys.exit(1)
    return value


def _require_env_id(name: str) -> int:
    value = _require_env(name)
    try:
        return int(value)
    except ValueError:
        logger.critical(f"Environment variable {name} must be a numeric Discord ID, got {value!r}")
        sys.exit(1)


# Configuration: read and validated once at startup, so a missing variable stops the bot immediately.
BOT_SECRET_KEY = _require_env('DISCORD_BOT_SECRET_KEY')
DUPLICATE_VOICE_CHANNEL_ID = _require_env_id('DISCORD_DUPLICATE_VOICE_CHANNEL')
GENERAL_TEXT_CHANNEL_ID = _require_env_id('DISCORD_GENERAL_TEXT_CHANNEL')
ASSIGNROLE_TEXT_CHANNEL_ID = _require_env_id('DISCORD_ASSIGNROLE_TEXT_CHANNEL')
ADMIN_LOG_CHANNEL_ID = _require_env_id('DISCORD_ADMIN_LOG_CHANNEL')

intents = discord.Intents.default()
intents.members = True
intents.voice_states = True
intents.message_content = True

ADMIN_ROLES = ['ADEPTUS MECHANICUS', 'AMMIRAGLIO', 'RECLUTATORE [SN41]', 'BOT']

join_message = \
    ("Benvenuto in **SN41 COMMUNITY** {}!\n"
     "Modifica il tuo soprannome nel nostro discord in modo che coincida con il tuo nickname in gioco e "
     "se vuoi metti il tuo nome tra parentesi.\n"
     "Se sei interessato ad entrare nel clan, non esitare a contattare uno degli admin.\n"
     "Buona permanenza !")

join_image_path = './discord_msg_img.png'

goodbye_phrases_file = './goodbye_phrases.txt'
with open(goodbye_phrases_file) as f:
    goodbye_phrases = [ph.strip() for ph in f.readlines() if len(ph.strip()) > 0]

def gen_event_id(member: discord.Member):
    return f"{member.id}-{secrets.token_hex(4)}"

SPAM_MIN_TEXT_LENGTH = 10
SPAM_WINDOW = timedelta(minutes=1)
SPAM_TIMEOUT = timedelta(minutes=5)
URL_RE = re.compile(r'https?://\S+', re.IGNORECASE)


def spam_fingerprint(content: str, attachments: list[tuple[str, int]]) -> str | None:
    """Fingerprint of what a message carries, or None if it is too small to count as spam.

    Text counts from SPAM_MIN_TEXT_LENGTH characters, or whenever it contains a link.
    Attachments count by (filename, size), so the same image posted again matches.
    """
    text = content.strip()
    countable_text = len(text) >= SPAM_MIN_TEXT_LENGTH or URL_RE.search(text) is not None
    if not countable_text and not attachments:
        return None
    parts = [text if countable_text else ''] + [f"{name}:{size}" for name, size in sorted(attachments)]
    return md5('\n'.join(parts).encode()).hexdigest()


class SpamTracker:
    """Counts how many times in a row each user sent the same fingerprint within SPAM_WINDOW."""

    def __init__(self):
        self._entries: dict[int, tuple[str, datetime, int]] = {}  # user_id -> (fingerprint, first seen, count)

    def check(self, user_id: int, fingerprint: str | None, now: datetime) -> int:
        """Record a message and return how many times in a row it was sent (1 = first time)."""
        if fingerprint is None:
            self._entries.pop(user_id, None)
            return 0
        entry = self._entries.get(user_id)
        if entry is None or entry[0] != fingerprint or now - entry[1] > SPAM_WINDOW:
            self._entries[user_id] = (fingerprint, now, 1)
            return 1
        count = entry[2] + 1
        self._entries[user_id] = (fingerprint, entry[1], count)
        return count


spam_tracker = SpamTracker()
spam_messages: dict[int, list[discord.Message]] = {}  # user_id -> messages of the current repeated run


# Never let the bot ping @everyone/@here or roles, even when echoing user-provided text
# (display names, quoted spam). Direct user mentions stay allowed.
bot = commands.Bot(
    command_prefix="!",
    intents=intents,
    allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True, replied_user=True),
)

max_channels = 50

created_channels: dict[int, int] = {}  # room number -> channel id
voice_lock = asyncio.Lock()  # Serializes room numbering, creation and deletion

delete_msg = """Rilevati messaggi ripetuti.
Messaggi precedenti cancellati.
Ulteriori invii dello stesso messaggio di seguito risulteranno in un timeout di 5 minuti.

In caso di domande o falsi positivi, contattare @eisterman"""


CLAN_ANCHOR_LOW = "SN41 COMMUNITY"  # Clan roles sit between these two roles in the role list
CLAN_ANCHOR_HIGH = "AMBASCIATORE"
MAIN_CLAN = "[SN41]"
GUEST_ROLE = "OSPITI"
MAX_BUTTONS = 25  # Discord limit: 5 rows x 5 buttons


class RolesetError(Exception):
    """The server's roles don't match what the role-set logic expects."""


def get_rolesets(guild: discord.Guild) -> OrderedDict[str, list[str]]:
    """Map each button label to the role names it assigns. Raises RolesetError if anchor roles are missing."""
    names = [role.name for role in guild.roles]  # Bottom to top
    missing = [n for n in (CLAN_ANCHOR_LOW, CLAN_ANCHOR_HIGH) if n not in names]
    if missing:
        raise RolesetError(f"Ruoli mancanti nel server: {', '.join(missing)}")
    low_i, high_i = sorted((names.index(CLAN_ANCHOR_LOW), names.index(CLAN_ANCHOR_HIGH)))
    clans_name = [MAIN_CLAN] + list(reversed(names[low_i + 1:high_i]))  # From older to newer
    out = OrderedDict()
    for clan_name in clans_name:
        out[clan_name] = [clan_name, CLAN_ANCHOR_LOW]
    out[GUEST_ROLE] = [GUEST_ROLE]
    if len(out) > MAX_BUTTONS:
        logger.warning(f"Rolesets - {len(out)} role sets, only the first {MAX_BUTTONS} get a button")
        out = OrderedDict(list(out.items())[:MAX_BUTTONS])
    return out


def clan_role_names(rolesets: OrderedDict[str, list[str]]) -> set[str]:
    """Every role managed by the role-set buttons. Other roles a member has are never touched."""
    return {name for rolenames in rolesets.values() for name in rolenames}


async def send_admin_log(msg: str):
    channel = bot.get_channel(ADMIN_LOG_CHANNEL_ID)
    if channel is None:
        logger.error(f"Admin log channel {ADMIN_LOG_CHANNEL_ID} not found, message lost: {msg}")
        return
    try:
        await channel.send(msg)
    except discord.HTTPException:
        logger.exception("Could not send to the admin log channel")


async def warn_illegal_attempt(user: discord.abc.User, event_id: str, admin_msg: str):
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
    async def from_custom_id(cls, interaction: discord.Interaction, item: Button, match, /):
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
        target_roles = [discord.utils.get(guild.roles, name=name) for name in rolenames]
        if None in target_roles:
            missing = [n for n, r in zip(rolenames, target_roles) if r is None]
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
        channel = bot.get_channel(ASSIGNROLE_TEXT_CHANNEL_ID)
        if channel is not None:
            await channel.send(
                f"L'utente {member.mention} è stato assegnato da {interaction.user.mention} al gruppo {self.clan}!")


bot.add_dynamic_items(RolesetButton)


def is_admin(user: discord.Member) -> bool:
    return any([role.name in ADMIN_ROLES for role in user.roles])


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
    channel = bot.get_channel(ASSIGNROLE_TEXT_CHANNEL_ID)
    if interaction.channel != channel:
        logger.info(f"[{event_id}] /cambiaruolo - Member {interaction.user.display_name} used /cambiaruolo in the wrong channel {interaction.channel.name}")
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


@bot.event
async def on_member_join(member: discord.Member):
    event_id = gen_event_id(member)
    logger.info(f"[{event_id}] on_member_join - Member {member.display_name} joined the server")
    # Invio messaggio di benvenuto
    file = discord.File(join_image_path, filename="image.png")
    embed = discord.Embed(description=join_message.format(member.display_name), colour=discord.Colour.gold())
    embed.set_image(url="attachment://image.png")
    try:
        await member.send(file=file, embed=embed)
    except Exception:
        logger.error(f"[{event_id}] on_member_Join - Error sending message to {member.name}")
    # Apparizione messaggio di selezione ruolo
    channel = bot.get_channel(ASSIGNROLE_TEXT_CHANNEL_ID)
    if channel is None:
        logger.error(f"[{event_id}] on_member_join - Role assignment channel {ASSIGNROLE_TEXT_CHANNEL_ID} not found")
        return
    await send_changerole_msg_with(channel.send, member)


@bot.event
async def on_member_remove(member):
    event_id = gen_event_id(member)
    logger.info(f"[{event_id}] on_member_remove - Member {member.display_name} leaved the server")
    channel = bot.get_channel(GENERAL_TEXT_CHANNEL_ID)
    phrase = random.sample(goodbye_phrases, 1)[0]
    await channel.send(phrase.format(member.display_name))


def next_room_number(used: set[int]) -> int:
    """Lowest positive number not in use."""
    n = 1
    while n in used:
        n += 1
    return n


def room_name_pattern(base_name: str) -> re.Pattern:
    return re.compile(rf'^(\d+) {re.escape(base_name)}$')


async def adopt_existing_rooms():
    """Rebuild the room list from the server, so rooms created before a restart are tracked and cleaned up."""
    base = bot.get_channel(DUPLICATE_VOICE_CHANNEL_ID)
    if not isinstance(base, discord.VoiceChannel):
        logger.error(f"Voice rooms - Duplicate voice channel {DUPLICATE_VOICE_CHANNEL_ID} not found")
        return
    pattern = room_name_pattern(base.name)
    siblings = base.category.voice_channels if base.category else base.guild.voice_channels
    async with voice_lock:
        created_channels.clear()
        for channel in siblings:
            match = pattern.match(channel.name)
            if channel.id == base.id or match is None:
                continue
            if not channel.members:
                logger.info(f"Voice rooms - Deleting leftover empty room {channel.name}")
                try:
                    await channel.delete(reason="Leftover empty room after restart")
                except discord.NotFound:
                    pass
                except discord.HTTPException as e:
                    logger.error(f"Voice rooms - Could not delete leftover room {channel.name}: {e}")
                continue
            created_channels[int(match[1])] = channel.id
    logger.info(f"Voice rooms - Tracking {len(created_channels)} existing room(s): {sorted(created_channels)}")


@bot.event
async def on_ready():
    logger.info(f"Logged in as {bot.user} ({bot.user.id})")
    await adopt_existing_rooms()


@bot.event
async def on_voice_state_update(member, before, after):
    # This check is required because a on_voice_state_update fire even in case of mute/unmute.
    # Some clients enter the channel the first time muted and then unmute immediately after.
    # If this happens fast enough to be done still inside the Dupl Voice Channel, cause a double event fire.
    if before.channel and after.channel and before.channel.id == after.channel.id:
        return

    event_id = gen_event_id(member)

    async with voice_lock:
        # Channel cleanup logic
        if before.channel and before.channel.id in created_channels.values() and not before.channel.members:
            number = next(n for n, chid in created_channels.items() if chid == before.channel.id)
            logger.info(f"[{event_id}] Voice state update - Channel {number} removed")
            try:
                await before.channel.delete(reason="Room empty")
            except discord.NotFound:
                pass  # Already deleted by hand
            except discord.HTTPException as e:
                logger.error(f"[{event_id}] Voice state update - Could not delete channel {number}: {e}")
            created_channels.pop(number, None)

        # Channel creation logic
        if not (after.channel and after.channel.id == DUPLICATE_VOICE_CHANNEL_ID):
            return
        if len(created_channels) >= max_channels:
            logger.info(f"[{event_id}] Voice state update - Reached max channel number with Member {member.display_name} try")
            try:
                await member.move_to(None)
                await member.send(f"Vile marrano! Limite stanze a {max_channels}! 🗿🗿🗿")
            except discord.HTTPException:
                pass
            return

        new_number = next_room_number(set(created_channels))
        logger.info(f"[{event_id}] Voice state update - Member {member.display_name} created Channel {new_number}")
        new_channel = await after.channel.guild.create_voice_channel(
            name=f"{new_number} {after.channel.name}",
            category=after.channel.category,
            overwrites=after.channel.overwrites,
            position=after.channel.position + new_number,
        )
        created_channels[new_number] = new_channel.id
        try:
            await member.move_to(new_channel)
        except discord.HTTPException as e:
            # Typically the member left voice before the room was ready: don't leave an empty room behind.
            logger.info(f"[{event_id}] Voice state update - Could not move {member.display_name} ({e}), removing Channel {new_number}")
            try:
                await new_channel.delete(reason="Member left before being moved")
            except discord.HTTPException:
                pass
            created_channels.pop(new_number, None)


@bot.listen('on_message')
async def on_message_antispam(message):
    # Only guild messages from real members: DMs, webhooks and bots have no roles and can't be timed out.
    if message.guild is None or message.webhook_id is not None or message.author.bot:
        return
    if not isinstance(message.author, discord.Member):
        return
    if is_admin(message.author):
        return
    now = datetime.now(timezone.utc)
    user_id = message.author.id
    fingerprint = spam_fingerprint(message.content, [(a.filename, a.size) for a in message.attachments])
    count = spam_tracker.check(user_id, fingerprint, now)
    if count <= 1:
        spam_messages[user_id] = [message] if count == 1 else []
        return

    event_id = gen_event_id(message.author)
    if count > 2:
        logger.warning(f"[{event_id}] Spam - Member {message.author.name} timeouted (n={count})")
    else:
        logger.warning(f"[{event_id}] Spam - Member {message.author.name} triggered antispam filter (n={count})")

    # Delete the whole repeated run. Each step is independent: one failure must not stop the others.
    for msg in spam_messages.pop(user_id, []) + [message]:
        try:
            await msg.delete()
        except discord.NotFound:
            pass
        except discord.HTTPException as e:
            logger.error(f"[{event_id}] Spam - Could not delete a message from {message.author.name}: {e}")
    try:
        await message.author.send(delete_msg)
    except discord.HTTPException:
        logger.error(f"[{event_id}] Spam - Error sending msg to {message.author.name}")

    if count > 2:
        summary = (message.content or ', '.join(a.filename for a in message.attachments))[:1500]
        try:
            await message.author.timeout(SPAM_TIMEOUT, reason="Spamming")
            await send_admin_log(f"User {message.author.mention} timeouted for repeated msg:\n{summary}")
        except discord.HTTPException as e:
            logger.error(f"[{event_id}] Spam - Could not timeout {message.author.name}: {e}")
            await send_admin_log(
                f"User {message.author.mention} is spamming but could not be timed out ({e.text or e.status}). "
                f"Repeated msg:\n{summary}")


@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    command_name = interaction.command.name if interaction.command else 'unknown'
    if isinstance(error, app_commands.CheckFailure):
        logger.info(f"/{command_name} - Member {interaction.user.display_name} failed a permission check")
        message = "Non hai i permessi per usare questo comando."
    else:
        logger.error(f"/{command_name} - Unhandled error for {interaction.user.display_name}",
                     exc_info=error)
        message = "Si è verificato un errore. Gli admin sono stati avvisati nei log."
    try:
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
    except discord.HTTPException:
        logger.error(f"/{command_name} - Could not send the error message to {interaction.user.display_name}")


@bot.event
async def on_error(event_method: str, *args, **kwargs):
    logger.exception(f"Unhandled error in event {event_method}")


@bot.command()
@commands.guild_only()
@commands.has_role('ADEPTUS MECHANICUS')
async def sync_commands_here(ctx: discord.ext.commands.Context):
    event_id = gen_event_id(ctx.author)
    logger.info(f"[{event_id}] Admin {ctx.author} triggered a Command Sync with the server {ctx.guild.name} (ID {ctx.guild.id})")
    bot.tree.copy_global_to(guild=ctx.guild)
    await bot.tree.sync(guild=ctx.guild)
    await ctx.send("Commands sync with this server")


# log_handler=None: logging is already configured above; avoids every discord.py line printing twice.
bot.run(BOT_SECRET_KEY, log_handler=None)
