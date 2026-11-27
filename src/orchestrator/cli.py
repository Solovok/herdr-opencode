#!/usr/bin/env python3
"""CLI entry point for orchestrator management."""

import click
from app.cli.usage import usage


@click.group()
def cli():
    """Herdr Orchestrator CLI."""
    pass


# Register command groups
cli.add_command(usage)


if __name__ == '__main__':
    cli()
