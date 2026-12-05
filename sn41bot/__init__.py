"""SN41 Discord bot."""
import logging

# Configured here, before any submodule runs, so config errors at import are formatted like every other line.
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
