"""Numbered voice rooms created on demand from the duplicate voice channel."""
import asyncio
import re

import discord

from . import config
from .core import bot, gen_event_id, logger

MAX_CHANNELS = 50

created_channels: dict[int, int] = {}  # room number -> channel id
voice_lock = asyncio.Lock()  # Serializes room numbering, creation and deletion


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
    base = bot.get_channel(config.DUPLICATE_VOICE_CHANNEL_ID)
    if not isinstance(base, discord.VoiceChannel):
        logger.error(f"Voice rooms - Duplicate voice channel {config.DUPLICATE_VOICE_CHANNEL_ID} not found")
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


@bot.listen('on_ready')
async def on_ready():
    await adopt_existing_rooms()


@bot.listen('on_voice_state_update')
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
        if not (after.channel and after.channel.id == config.DUPLICATE_VOICE_CHANNEL_ID):
            return
        if len(created_channels) >= MAX_CHANNELS:
            logger.info(f"[{event_id}] Voice state update - Reached max channel number with Member {member.display_name} try")
            try:
                await member.move_to(None)
                await member.send(f"Vile marrano! Limite stanze a {MAX_CHANNELS}! 🗿🗿🗿")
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
