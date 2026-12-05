#!/usr/bin/env python3
"""Entry point: importing the feature modules registers their events and commands on the bot."""
from sn41bot import antispam, core, roles, voice, welcome  # noqa: F401

if __name__ == '__main__':
    core.run()
