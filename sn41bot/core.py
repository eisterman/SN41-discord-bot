"""Bot instance, logging and helpers shared by every feature."""
import logging
import secrets

import discord
from discord import app_commands
from discord.ext import commands

from . import config

logger = logging.getLogger('SN41-Bot')

intents = discord.Intents.default()
intents.members = True
intents.voice_states = True
intents.message_content = True

# Never let the bot ping @everyone/@here or roles, even when echoing user-provided text
# (display names, quoted spam). Direct user mentions stay allowed.
bot = commands.Bot(
    command_prefix="!",
    intents=intents,
    allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True, replied_user=True),
)


# Channels the bot posts to. All of these have a name and can receive messages.
TextLike = discord.TextChannel | discord.VoiceChannel | discord.Thread


def gen_event_id(member: discord.User | discord.Member) -> str:
    return f"{member.id}-{secrets.token_hex(4)}"


def is_admin(user: discord.Member | discord.User) -> bool:
    # A plain User (outside a guild) has no roles, so it is never an admin.
    return isinstance(user, discord.Member) and any(role.name in config.ADMIN_ROLES for role in user.roles)


def get_text_channel(channel_id: int) -> TextLike | None:
    """The configured channel, or None if it is missing or not a channel the bot can post in."""
    channel = bot.get_channel(channel_id)
    return channel if isinstance(channel, TextLike) else None


async def send_admin_log(msg: str):
    channel = get_text_channel(config.ADMIN_LOG_CHANNEL_ID)
    if channel is None:
        logger.error(f"Admin log channel {config.ADMIN_LOG_CHANNEL_ID} not found, message lost: {msg}")
        return
    try:
        await channel.send(msg)
    except discord.HTTPException:
        logger.exception("Could not send to the admin log channel")


@bot.listen('on_ready')
async def log_ready():
    assert bot.user is not None  # Always set once the bot is ready
    logger.info(f"Logged in as {bot.user} ({bot.user.id})")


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
@commands.has_role(config.SYNC_COMMANDS_ROLE)
async def sync_commands_here(ctx: commands.Context):
    assert ctx.guild is not None  # Guaranteed by @commands.guild_only()
    event_id = gen_event_id(ctx.author)
    logger.info(f"[{event_id}] Admin {ctx.author} triggered a Command Sync with the server {ctx.guild.name} (ID {ctx.guild.id})")
    bot.tree.copy_global_to(guild=ctx.guild)
    await bot.tree.sync(guild=ctx.guild)
    await ctx.send("Commands sync with this server")


def run():
    # log_handler=None: logging is already configured in sn41bot/__init__.py; avoids every discord.py line printing twice.
    bot.run(config.BOT_SECRET_KEY, log_handler=None)
