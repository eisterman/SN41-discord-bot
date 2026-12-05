"""Configuration: read and validated once at import, so a missing variable stops the bot immediately."""
import logging
import os
import sys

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


BOT_SECRET_KEY = _require_env('DISCORD_BOT_SECRET_KEY')
DUPLICATE_VOICE_CHANNEL_ID = _require_env_id('DISCORD_DUPLICATE_VOICE_CHANNEL')
GENERAL_TEXT_CHANNEL_ID = _require_env_id('DISCORD_GENERAL_TEXT_CHANNEL')
ASSIGNROLE_TEXT_CHANNEL_ID = _require_env_id('DISCORD_ASSIGNROLE_TEXT_CHANNEL')
ADMIN_LOG_CHANNEL_ID = _require_env_id('DISCORD_ADMIN_LOG_CHANNEL')

# Server roles
ADMIN_ROLES = ['ADEPTUS MECHANICUS', 'AMMIRAGLIO', 'RECLUTATORE [SN41]', 'BOT']
SYNC_COMMANDS_ROLE = 'ADEPTUS MECHANICUS'
CLAN_ANCHOR_LOW = "SN41 COMMUNITY"  # Clan roles sit between these two roles in the role list
CLAN_ANCHOR_HIGH = "AMBASCIATORE"
MAIN_CLAN = "[SN41]"
GUEST_ROLE = "OSPITI"

# Files
JOIN_IMAGE_PATH = './discord_msg_img.png'
GOODBYE_PHRASES_FILE = './goodbye_phrases.txt'
