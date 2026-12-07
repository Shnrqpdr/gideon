"""Command-line entry point for Gideon."""

import argparse

from gideon import __version__


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level argument parser.

    Returns:
        The parser with every subcommand registered.
    """
    parser = argparse.ArgumentParser(
        prog="gideon",
        description="Keep a markdown knowledge base consistent with an explicit schema.",
    )
    parser.add_argument("--version", action="version", version=f"gideon {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the CLI.

    Args:
        argv: Arguments without the program name; defaults to `sys.argv[1:]`.

    Returns:
        The process exit code.
    """
    build_parser().parse_args(argv)
    return 0
