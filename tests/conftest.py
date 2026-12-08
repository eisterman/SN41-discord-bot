import os
import sys
from pathlib import Path

# main.py reads its config at import: give it dummy values first.
os.environ.update(
    DISCORD_BOT_SECRET_KEY="test-token",
    DISCORD_DUPLICATE_VOICE_CHANNEL="100",
    DISCORD_GENERAL_TEXT_CHANNEL="2",
    DISCORD_ASSIGNROLE_TEXT_CHANNEL="3",
    DISCORD_ADMIN_LOG_CHANNEL="4",
)
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)  # main.py reads goodbye_phrases.txt from the working directory
