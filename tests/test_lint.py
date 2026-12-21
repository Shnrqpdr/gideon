import json

import pytest

from gideon.cli import main
from gideon.lint import lint_vault
from gideon.schema import FolderRule, Schema

SCHEMA = Schema(
    required_fields=["title", "tags", "type"],
    folders={
        "ideas": FolderRule(type="idea", status=["seed", "done"], naming="slug"),
        "daily": FolderRule(required_fields=[], naming="date"),
        ".": FolderRule(required_fields=[]),
    },
    raw=["sources"],
    tag_aliases={"governanca": "governance"},
)
GOOD = "---\ntitle: T\ntags: [x]\ntype: idea\nstatus: seed\n---\nSee [[daily/2026-01-01]].\n"
WRAPPED = "This sentence goes on\nand on across lines\nwithout ending\nanywhere at all.\n"


def rules_for(make_vault, files: dict[str, str], schema: Schema = SCHEMA) -> dict[str, set[str]]:
    """Lint a vault built from `files` and map each note to the rules it broke."""
    hits: dict[str, set[str]] = {}
    for finding in lint_vault(make_vault(files), schema):
        hits.setdefault(finding.path, set()).add(finding.rule)
    return hits


@pytest.mark.parametrize(
    ("content", "rule"),
    [
        ("no frontmatter\n", "missing-frontmatter"),
        ("---\ntitle: [broken\n---\n", "invalid-frontmatter"),
        ("---\ntitle: T\ntype: idea\nstatus: seed\n---\n", "missing-field"),
        ("---\ntitle: T\ntags: [x]\ntype: concept\nstatus: seed\n---\n", "type-mismatch"),
        ("---\ntitle: T\ntags: [x]\ntype: idea\nstatus: maybe\n---\n", "invalid-status"),
        ("---\ntitle: T\ntags: [x]\ntype: idea\n---\n", "invalid-status"),
        (GOOD.replace("tags: [x]", "tags: [governanca]"), "tag-alias"),
        (GOOD + "[[nowhere]]\n", "broken-link"),
        (GOOD + WRAPPED, "hard-wrap"),
    ],
)
def test_note_rule_is_reported(make_vault, content, rule):
    """Each schema rule must catch the problem it exists for."""
    hits = rules_for(
        make_vault, {"ideas/an-idea.md": content, "daily/2026-01-01.md": "[[an-idea]]"}
    )
    assert rule in hits["ideas/an-idea.md"]


def test_conforming_note_has_no_findings(make_vault):
    """A note that follows the schema must stay silent, or users learn to ignore lint."""
    hits = rules_for(make_vault, {"ideas/an-idea.md": GOOD, "daily/2026-01-01.md": "[[an-idea]]"})
    assert hits == {}


def test_bad_filename_follows_folder_naming(make_vault):
    """Naming patterns differ per folder: slugs in one, dates in another."""
    hits = rules_for(
        make_vault,
        {
            "ideas/Big Idea.md": GOOD,
            "daily/2026-01-01 - short.md": "[[Big Idea]]",
            "daily/2026-01-02-topic.md": "[[2026-01-01 - short]]",
        },
    )
    assert "bad-filename" in hits["ideas/Big Idea.md"]
    assert "bad-filename" in hits["daily/2026-01-01 - short.md"]
    assert "bad-filename" not in hits.get("daily/2026-01-02-topic.md", set())


def test_unknown_folder_and_orphan(make_vault):
    """Notes outside every rule and notes nobody links to must surface."""
    schema = SCHEMA.model_copy(update={"folders": {"ideas": SCHEMA.folders["ideas"]}})
    hits = rules_for(make_vault, {"elsewhere/x.md": "", "ideas/lonely.md": GOOD}, schema)
    assert hits["elsewhere/x.md"] == {"unknown-folder", "orphan"}
    assert "orphan" in hits["ideas/lonely.md"]


def test_raw_and_entry_files_skip_note_rules(make_vault):
    """Sources stay as imported and READMEs are not notes; only content checks apply to READMEs."""
    hits = rules_for(
        make_vault,
        {
            "ideas/sources/Raw Transcript.md": "no frontmatter [[missing]]\n" + WRAPPED,
            "ideas/README.md": "no frontmatter [[missing]]\n" + WRAPPED,
        },
    )
    assert "ideas/sources/Raw Transcript.md" not in hits
    assert hits["ideas/README.md"] == {"broken-link", "hard-wrap"}


def test_similar_tags_are_reported_once_per_pair(make_vault):
    """Near-duplicate tags fragment search; pairs already aliased are not repeated."""
    note = "---\ntitle: T\ntags: [{tags}]\ntype: idea\nstatus: seed\n---\n"
    findings = lint_vault(
        make_vault(
            {
                "ideas/a.md": note.format(tags="Data-Platform, governance"),
                "ideas/b.md": note.format(tags="dataplatform, governanca"),
            }
        ),
        SCHEMA,
    )
    similar = [f.message for f in findings if f.rule == "similar-tags"]
    assert len(similar) == 1
    assert "'Data-Platform'" in similar[0] and "'dataplatform'" in similar[0]


def test_hard_wrap_ignores_lists_tables_and_code(make_vault):
    """Structural line breaks are not hard-wraps; flagging them would be noise."""
    body = "- item one\n- item two\n- item three\n\n| a |\n| b |\n\n```\nx\ny\nz\nw\n```\n"
    hits = rules_for(make_vault, {"ideas/a.md": GOOD + body, "daily/2026-01-01.md": "[[a]]"})
    assert hits == {}


def test_disabled_rules_are_skipped(make_vault):
    """Users must be able to switch off a check that does not fit their vault."""
    schema = SCHEMA.model_copy(update={"disabled_rules": ["orphan"]})
    lonely = GOOD.replace("See [[daily/2026-01-01]].", "Nothing links here.")
    hits = rules_for(make_vault, {"ideas/lonely.md": lonely}, schema)
    assert hits == {}


def test_cli_exit_code_and_json(make_vault, capsys):
    """Scripts and CI rely on exit codes; agents rely on JSON."""
    root = make_vault(
        {
            ".gideon/schema.yaml": "version: 1\nfolders:\n  notes: {naming: slug}\n",
            "notes/Bad Name.md": "",
        }
    )
    assert main(["lint", "--vault", str(root), "--format", "json"]) == 1
    findings = json.loads(capsys.readouterr().out)
    assert {f["rule"] for f in findings} == {"bad-filename", "orphan"}
    assert all(set(f) == {"rule", "severity", "path", "message"} for f in findings)


def test_cli_without_schema_explains_next_step(make_vault, capsys):
    """A first run without a schema must tell the user how to create one."""
    assert main(["lint", "--vault", str(make_vault({"a.md": ""}))]) == 2
    assert "gideon schema infer" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("a", "b", "alike"),
    [
        ("kubernetes", "kubernets", True),
        ("governance", "govrenance", True),
        ("research", "reseerch", True),
        ("infra", "intra", False),
        ("meeting", "reading", False),
    ],
)
def test_similar_tags_catch_one_edit_typos(make_vault, a, b, alike):
    note = "---\ntitle: T\ntags: [{tag}]\ntype: idea\nstatus: seed\n---\n"
    vault = make_vault({"ideas/a.md": note.format(tag=a), "ideas/b.md": note.format(tag=b)})
    findings = [f for f in lint_vault(vault, SCHEMA) if f.rule == "similar-tags"]
    assert bool(findings) is alike


def test_very_long_tags_are_compared_only_by_spelling(make_vault):
    note = "---\ntitle: T\ntags: [{tag}]\ntype: idea\nstatus: seed\n---\n"
    long = "x" * 100_000
    vault = make_vault({"ideas/a.md": note.format(tag=long), "ideas/b.md": note.format(tag="y")})
    assert not [f for f in lint_vault(vault, SCHEMA) if f.rule == "similar-tags"]
