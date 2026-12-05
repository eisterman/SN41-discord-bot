"""Welcome DM and role buttons on join, goodbye message on leave."""
import random

import discord

from . import config
from .core import bot, gen_event_id, get_text_channel, logger
from .roles import send_changerole_msg_with

join_message = \
    ("Benvenuto in **SN41 COMMUNITY** {}!\n"
     "Modifica il tuo soprannome nel nostro discord in modo che coincida con il tuo nickname in gioco e "
     "se vuoi metti il tuo nome tra parentesi.\n"
     "Se sei interessato ad entrare nel clan, non esitare a contattare uno degli admin.\n"
     "Buona permanenza !")

with open(config.GOODBYE_PHRASES_FILE) as f:
    goodbye_phrases = [ph.strip() for ph in f.readlines() if len(ph.strip()) > 0]


@bot.listen('on_member_join')
async def on_member_join(member: discord.Member):
    event_id = gen_event_id(member)
    logger.info(f"[{event_id}] on_member_join - Member {member.display_name} joined the server")
    # Invio messaggio di benvenuto
    file = discord.File(config.JOIN_IMAGE_PATH, filename="image.png")
    embed = discord.Embed(description=join_message.format(member.display_name), colour=discord.Colour.gold())
    embed.set_image(url="attachment://image.png")
    try:
        await member.send(file=file, embed=embed)
    except Exception:
        logger.error(f"[{event_id}] on_member_Join - Error sending message to {member.name}")
    # Apparizione messaggio di selezione ruolo
    channel = get_text_channel(config.ASSIGNROLE_TEXT_CHANNEL_ID)
    if channel is None:
        logger.error(f"[{event_id}] on_member_join - Role assignment channel {config.ASSIGNROLE_TEXT_CHANNEL_ID} not found")
        return
    await send_changerole_msg_with(channel.send, member)


@bot.listen('on_member_remove')
async def on_member_remove(member: discord.Member):
    event_id = gen_event_id(member)
    logger.info(f"[{event_id}] on_member_remove - Member {member.display_name} leaved the server")
    channel = get_text_channel(config.GENERAL_TEXT_CHANNEL_ID)
    if channel is None:
        logger.error(f"[{event_id}] on_member_remove - General channel {config.GENERAL_TEXT_CHANNEL_ID} not found")
        return
    await channel.send(random.choice(goodbye_phrases).format(member.display_name))
