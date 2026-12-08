"""Command-line entry point for Gideon."""

import argparse
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

from gideon import __version__
from gideon.fix import FIX_RULES, apply_fix, propose_fixes
from gideon.init import TEMPLATES, InitError, init_vault
from gideon.lint import RULES, lint_vault
from gideon.schema import SCHEMA_PATH, Schema, SchemaError, dump_schema, infer_schema, load_schema
from gideon.setup import SetupError, apply_setup, client_configs, plan_setup
from gideon.vault import iter_notes, parse_note
from gideon.write import WriteError, rename_note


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

    init = commands.add_parser(
        "init", help="start a new vault: a schema, its folders, and a README from a template"
    )
    init.add_argument("path", type=Path, help="the vault folder; created when missing")
    init.add_argument(
        "--template",
        choices=list(TEMPLATES),
        default="minimal",
        help="starting structure (default: minimal)",
    )
    init.set_defaults(handler=_init)

    lint = commands.add_parser("lint", help="check the vault against its schema")
    _add_vault_argument(lint)
    lint.add_argument("--format", choices=["text", "json"], default="text", help="output format")
    lint.set_defaults(handler=_lint)

    fix = commands.add_parser(
        "fix", help="show fixes for lint findings (dry run), or apply them with --apply"
    )
    _add_vault_argument(fix)
    fix.add_argument("--apply", action="store_true", help="write the fixes")
    fix.add_argument("--rule", choices=list(FIX_RULES), help="only this kind of fix")
    fix.set_defaults(handler=_fix)

    rename = commands.add_parser("rename", help="move or rename a note and update every link to it")
    rename.add_argument("path", help="the note, from the vault root")
    rename.add_argument("new_path", help="where it goes, from the vault root")
    _add_vault_argument(rename)
    rename.set_defaults(handler=_rename)

    setup = commands.add_parser(
        "setup", help="add Gideon to Claude Code, Claude Desktop, Cursor, and VS Code"
    )
    _add_vault_argument(setup)
    setup.add_argument("--yes", action="store_true", help="write without asking")
    setup.set_defaults(handler=_setup)

    serve = commands.add_parser("serve", help="run the MCP server over stdio or HTTP")
    _add_vault_argument(serve)
    serve.add_argument(
        "--claude-home",
        action="append",
        type=Path,
        metavar="PATH",
        help="a Claude Code folder to read memories from; repeat for more "
        "(default: $CLAUDE_CONFIG_DIR or ~/.claude)",
    )
    serve.add_argument(
        "--http",
        metavar="HOST:PORT",
        help="serve Streamable HTTP at /mcp instead of stdio; needs $GIDEON_TOKEN "
        "(static bearer token) or $GIDEON_PASSWORD (OAuth sign-in), or both",
    )
    serve.add_argument(
        "--public-url",
        default=os.environ.get("GIDEON_PUBLIC_URL"),
        help="the URL clients reach the HTTP server at, for OAuth "
        "(default: $GIDEON_PUBLIC_URL, else http://HOST:PORT)",
    )
    serve.add_argument(
        "--allow-writes",
        action="store_true",
        help="over HTTP, also offer the tools that write (stdio always offers them)",
    )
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
    if not hasattr(args, "vault"):
        return args.handler(args)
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


def _load(vault: Path) -> Schema | None:
    """Load the schema, printing why when it is missing or broken."""
    try:
        schema = load_schema(vault)
    except SchemaError as exc:
        sys.stderr.write(f"{exc}\n")
        return None
    if schema is None:
        sys.stderr.write(
            f"no schema at {vault / SCHEMA_PATH}; create one with: gideon schema infer\n"
        )
    return schema


def _init(args: argparse.Namespace) -> int:
    try:
        created = init_vault(args.path, args.template)
    except InitError as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    for rel in created:
        sys.stdout.write(f"created {rel}\n")
    sys.stdout.write(f"vault ready; check it with: gideon lint --vault {args.path}\n")
    return 0


def _lint(args: argparse.Namespace) -> int:
    schema = _load(args.vault)
    if schema is None:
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


def _fix(args: argparse.Namespace) -> int:
    schema = _load(args.vault)
    if schema is None:
        return 2
    fixes = [f for f in propose_fixes(args.vault, schema) if args.rule in (None, f.rule)]
    failed = 0
    for fix in fixes:
        sys.stdout.write(f"{fix.path} [{fix.rule}] {fix.description}\n")
        if not args.apply:
            sys.stdout.write(fix.diff + "\n")
            continue
        # An earlier fix may have changed this note, so apply to its current version.
        version = parse_note(fix.path, (args.vault / fix.path).read_bytes()).hash
        try:
            apply_fix(args.vault, schema, fix.path, fix.rule, version)
        except WriteError as exc:
            failed += 1
            sys.stdout.write(f"  not applied: {exc}\n")
    if args.apply:
        sys.stdout.write(f"{len(fixes) - failed} fixes applied, {failed} failed\n")
    else:
        sys.stdout.write(f"{len(fixes)} fixes proposed; run with --apply to write them\n")
    return 1 if failed else 0


def _rename(args: argparse.Namespace) -> int:
    schema = _load(args.vault)
    if schema is None:
        return 2
    try:
        written = rename_note(
            args.vault, schema, args.path, args.new_path, "renamed with gideon rename"
        )
    except WriteError as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    sys.stdout.write(f"{args.path} -> {written.path}\n")
    return 0


def _setup(args: argparse.Namespace) -> int:
    try:
        changes = plan_setup(args.vault, client_configs())
    except SetupError as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    if not changes:
        sys.stdout.write("nothing to change: every client found is already set up\n")
        return 0
    for change in changes:
        entry = json.dumps(change.config[change.key]["gideon"], indent=2).replace("\n", "\n  ")
        sys.stdout.write(f"{change.client}: {change.path}\n  gideon: {entry}\n")
    if not args.yes and input("Write these changes? [y/N] ").strip().lower() not in ("y", "yes"):
        sys.stdout.write("nothing written\n")
        return 1
    apply_setup(changes)
    sys.stdout.write("done; restart the clients to load Gideon\n")
    return 0


def _serve(args: argparse.Namespace) -> int:
    from gideon.server import create_server  # the MCP SDK is only needed to serve

    if not args.http:
        create_server(args.vault, args.claude_home).run()
        return 0
    from mcp.server.transport_security import TransportSecuritySettings

    from gideon.auth import VaultAuth

    host, _, port = args.http.rpartition(":")
    if not host or not port.isdigit():
        sys.stderr.write("--http takes HOST:PORT, for example 127.0.0.1:8765\n")
        return 2
    try:
        auth = VaultAuth(
            args.vault,
            args.public_url or f"http://{args.http}",
            os.environ.get("GIDEON_TOKEN"),
            os.environ.get("GIDEON_PASSWORD"),
        )
    except ValueError as exc:
        sys.stderr.write(f"gideon: {exc}\n")
        return 2
    server = create_server(args.vault, args.claude_home, write=args.allow_writes, auth=auth)
    # Every request needs a token, which a DNS-rebinding page cannot have; the Host check
    # would only refuse requests that come through a reverse proxy.
    server.run(
        "streamable-http",
        host=host.strip("[]"),
        port=int(port),
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    return 0
