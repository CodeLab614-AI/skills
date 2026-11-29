"""Shared helper: each module registers its own subcommands into the CLI table."""
from __future__ import annotations


def add(commands: dict, name: str, configure, handler) -> None:
    """commands[name] = (configure(subparser), handler(args) -> dict). A name is registered once."""
    if name in commands:
        raise ValueError("subcommand registered twice: %s" % name)
    commands[name] = (configure, handler)


def configure_repo(sub) -> None:
    sub.add_argument("--repo", default=".")
