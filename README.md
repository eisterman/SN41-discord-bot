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

For local development: `uv sync` and then `uv run main.py`.

### Code layout
| File | What it does |
| --- | --- |
| `main.py` | Entry point: loads the features and starts the bot |
| `sn41bot/config.py` | Env vars (validated at startup), role names, file paths |
| `sn41bot/core.py` | Bot instance, logging, shared helpers, error handlers, `!sync_commands_here` |
| `sn41bot/roles.py` | Clan role-set buttons and `/cambiaruolo` |
| `sn41bot/welcome.py` | Welcome DM and role buttons on join, goodbye message on leave |
| `sn41bot/voice.py` | Numbered voice rooms |
| `sn41bot/antispam.py` | Repeated-message filter |

### Checks
`uv run ruff check .`, `uv run ty check` and `uv run pytest`. All three run in GitHub Actions on every pull request.

### Deploy
Production deploys automatically through Dokploy on every push to `master`.
