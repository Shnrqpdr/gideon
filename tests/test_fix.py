import pytest

from gideon.cli import main
from gideon.fix import apply_fix, propose_fixes
from gideon.lint import lint_vault
from gideon.schema import load_schema
from gideon.write import LOG_PATH, WriteError

SCHEMA = """\
version: 1
required_fields: [type, tags]
tag_aliases: {k8s: kubernetes}
folders:
  ideas: {type: idea}
"""
WRAPPED = "The first line of a\nparagraph that goes on\nand on across lines\nuntil it ends.\n"


@pytest.fixture
def vault(make_vault):
    return make_vault(
        {
            ".gideon/schema.yaml": SCHEMA,
            "ideas/alias.md": "---\ntype: idea\ntags: [k8s, infra]\n---\nText.\n",
            "ideas/no-type.md": "---\ntags: [infra]\n---\nText.\n",
            "ideas/spelling.md": "---\ntype: idea\ntags: [Infra]\n---\nText.\n",
            "ideas/other.md": "---\ntype: idea\ntags: [infra]\n---\nText.\n",
            "ideas/wrapped.md": "---\ntype: idea\ntags: [infra]\n---\n" + WRAPPED,
        }
    )


def rules(vault):
    return {f.rule: f.path for f in propose_fixes(vault, load_schema(vault))}


def finding_rules(vault, path):
    return {f.rule for f in lint_vault(vault, load_schema(vault)) if f.path == path}


def apply(vault, rule):
    fix = next(f for f in propose_fixes(vault, load_schema(vault)) if f.rule == rule)
    apply_fix(vault, load_schema(vault), fix.path, fix.rule, fix.version)
    return fix


def test_each_fix_kind_is_proposed(vault):
    assert rules(vault) == {
        "tag-alias": "ideas/alias.md",
        "tag-spelling": "ideas/spelling.md",
        "missing-type": "ideas/no-type.md",
        "hard-wrap": "ideas/wrapped.md",
    }


@pytest.mark.parametrize(
    ("rule", "finding"),
    [("tag-alias", "tag-alias"), ("missing-type", "missing-field"), ("hard-wrap", "hard-wrap")],
)
def test_applying_a_fix_removes_its_finding(vault, rule, finding):
    """The point of a fix is that lint stops reporting the problem."""
    fix = apply(vault, rule)
    assert finding not in finding_rules(vault, fix.path)
    assert rule not in rules(vault)
    assert f"update | {fix.path}" in (vault / LOG_PATH).read_text()


def test_spelling_fix_removes_similar_tags(vault):
    apply(vault, "tag-spelling")
    assert "tags:\n- infra\n" in (vault / "ideas/spelling.md").read_text()
    assert not [f for f in lint_vault(vault, load_schema(vault)) if f.rule == "similar-tags"]


def test_alias_fix_keeps_other_tags_and_shows_a_diff(vault):
    fix = next(f for f in propose_fixes(vault, load_schema(vault)) if f.rule == "tag-alias")
    assert "-tags: [k8s, infra]" in fix.diff
    apply(vault, "tag-alias")
    assert "- kubernetes\n- infra" in (vault / "ideas/alias.md").read_text()


def test_unwrap_joins_paragraph_into_one_line(vault):
    apply(vault, "hard-wrap")
    body = (vault / "ideas/wrapped.md").read_text().split("---\n")[-1]
    assert body == "The first line of a paragraph that goes on and on across lines until it ends.\n"


def test_stale_version_is_refused(vault):
    fix = next(f for f in propose_fixes(vault, load_schema(vault)) if f.rule == "tag-alias")
    (vault / fix.path).write_text((vault / fix.path).read_text() + "Edited.\n")
    with pytest.raises(WriteError, match="changed"):
        apply_fix(vault, load_schema(vault), fix.path, fix.rule, fix.version)


def test_cli_dry_run_never_writes(vault, capsys):
    before = {p: p.read_bytes() for p in vault.rglob("*") if p.is_file()}
    assert main(["fix", "--vault", str(vault)]) == 0
    assert "4 fixes proposed" in capsys.readouterr().out
    assert {p: p.read_bytes() for p in vault.rglob("*") if p.is_file()} == before


def test_cli_apply_fixes_everything(vault, capsys):
    assert main(["fix", "--vault", str(vault), "--apply"]) == 0
    assert "4 fixes applied, 0 failed" in capsys.readouterr().out
    assert rules(vault) == {}


def test_inline_tags_are_linted_but_never_moved_to_frontmatter(vault):
    (vault / "ideas/inline.md").write_text("---\ntype: idea\ntags: [infra]\n---\nUses #k8s.\n")
    assert "tag-alias" in finding_rules(vault, "ideas/inline.md")
    assert "ideas/inline.md" not in rules(vault).values()
