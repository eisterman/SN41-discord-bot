"""Anti-spam: deletes repeated messages, warns, and times out repeat offenders."""
import re
from datetime import UTC, datetime, timedelta
from hashlib import md5

import discord

from .core import bot, gen_event_id, is_admin, logger, send_admin_log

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

delete_msg = """Rilevati messaggi ripetuti.
Messaggi precedenti cancellati.
Ulteriori invii dello stesso messaggio di seguito risulteranno in un timeout di 5 minuti.

In caso di domande o falsi positivi, contattare @eisterman"""


@bot.listen('on_message')
async def on_message_antispam(message):
    # Only guild messages from real members: DMs, webhooks and bots have no roles and can't be timed out.
    if message.guild is None or message.webhook_id is not None or message.author.bot:
        return
    if not isinstance(message.author, discord.Member):
        return
    if is_admin(message.author):
        return
    now = datetime.now(UTC)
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
