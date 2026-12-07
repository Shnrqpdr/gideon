"""Command-line entry point for Gideon."""

import argparse
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

from gideon import __version__
from gideon.lint import RULES, lint_vault
from gideon.schema import SCHEMA_PATH, SchemaError, dump_schema, infer_schema, load_schema
from gideon.vault import iter_notes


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
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")

    schema = commands.add_parser("schema", help="work with the vault's schema")
    schema_commands = schema.add_subparsers(dest="schema_command", metavar="ACTION", required=True)
    infer = schema_commands.add_parser(
        "infer",
        help=f"print a schema that describes the vault as it is (save it as {SCHEMA_PATH})",
    )
    _add_vault_argument(infer)
    infer.set_defaults(handler=_schema_infer)

    lint = commands.add_parser("lint", help="check the vault against its schema")
    _add_vault_argument(lint)
    lint.add_argument("--format", choices=["text", "json"], default="text", help="output format")
    lint.set_defaults(handler=_lint)

    serve = commands.add_parser("serve", help="run the MCP server over stdio")
    _add_vault_argument(serve)
    serve.set_defaults(handler=_serve)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the CLI.

    Args:
        argv: Arguments without the program name; defaults to `sys.argv[1:]`.

    Returns:
        The process exit code.
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "handler"):
        parser.print_help()
        return 0
    vault = args.vault
    if vault is None:
        parser.error("no vault given: pass --vault PATH or set GIDEON_VAULT")
    if not vault.is_dir():
        parser.error(f"vault folder not found: {vault}")
    return args.handler(args)


def _add_vault_argument(parser: argparse.ArgumentParser) -> None:
    env = os.environ.get("GIDEON_VAULT")
    parser.add_argument(
        "--vault",
        type=Path,
        default=Path(env) if env else None,
        help="vault folder (default: $GIDEON_VAULT)",
    )


def _schema_infer(args: argparse.Namespace) -> int:
    schema = infer_schema(list(iter_notes(args.vault)))
    sys.stdout.write(
        f"# Inferred by gideon {__version__}. Review it, then save as {SCHEMA_PATH}.\n"
    )
    sys.stdout.write(dump_schema(schema))
    return 0


def _lint(args: argparse.Namespace) -> int:
    try:
        schema = load_schema(args.vault)
    except SchemaError as exc:
        sys.stderr.write(f"{exc}\n")
        return 2
    if schema is None:
        sys.stderr.write(
            f"no schema at {args.vault / SCHEMA_PATH}; create one with: gideon schema infer\n"
        )
        return 2
    findings = lint_vault(args.vault, schema)
    if args.format == "json":
        sys.stdout.write(json.dumps([asdict(f) for f in findings], ensure_ascii=False, indent=2))
        sys.stdout.write("\n")
    else:
        for rule, severity in RULES.items():
            matching = [f for f in findings if f.rule == rule]
            if matching:
                sys.stdout.write(f"{rule} ({severity}, {len(matching)})\n")
                for f in matching:
                    sys.stdout.write(f"  {f.path or '(vault)'}: {f.message}\n")
        errors = sum(f.severity == "error" for f in findings)
        sys.stdout.write(f"{errors} errors, {len(findings) - errors} warnings\n")
    return 1 if any(f.severity == "error" for f in findings) else 0


def _serve(args: argparse.Namespace) -> int:
    from gideon.server import create_server  # the MCP SDK is only needed to serve

    create_server(args.vault).run()
    return 0
