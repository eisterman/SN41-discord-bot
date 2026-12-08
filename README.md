# SN41 Discord Bot

### Configuration
Copy `env-example` to `.env` and fill in every value. The bot refuses to start if one is missing.

| Variable | What it is |
| --- | --- |
| `DISCORD_BOT_SECRET_KEY` | Bot token from the Discord developer portal |
| `DISCORD_DUPLICATE_VOICE_CHANNEL` | ID of the voice channel that creates numbered rooms |
| `DISCORD_GENERAL_TEXT_CHANNEL` | ID of the channel for goodbye messages |
| `DISCORD_ASSIGNROLE_TEXT_CHANNEL` | ID of the channel for role assignment |
| `DISCORD_ADMIN_LOG_CHANNEL` | ID of the channel for admin alerts |

The bot needs the Server Members and Message Content intents enabled in the developer portal.

### How to run
Install Docker on your server and run:

```
docker compose -f docker-compose.production.yml up -d --build
```

For local development (Python 3.14, picked up from `.python-version`): `uv sync` and then `uv run main.py`.

### Code layout
Everything is in `main.py` (about 230 lines): config, clan role buttons and `/cambiaruolo`, welcome/goodbye, voice rooms, anti-spam.
Voice rooms are derived from channel names (`<n> <hub name>`), so the bot keeps no state that a restart could lose.

### Checks
`uv run ruff check .`, `uv run ruff format --check .`, `uv run ty check` and `uv run pytest`. All of them run in GitHub Actions on every pull request.

### Deploy
Production deploys automatically through Dokploy on every push to `master`.
