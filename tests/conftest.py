import os
import sys
from pathlib import Path

# The bot reads its config at import time: give it dummy values before any sn41bot import.
os.environ.update(
    DISCORD_BOT_SECRET_KEY='test-token',
    DISCORD_DUPLICATE_VOICE_CHANNEL='100',
    DISCORD_GENERAL_TEXT_CHANNEL='2',
    DISCORD_ASSIGNROLE_TEXT_CHANNEL='3',
    DISCORD_ADMIN_LOG_CHANNEL='4',
)
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)  # welcome.py reads goodbye_phrases.txt relative to the working directory
