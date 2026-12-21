import pytest
import yaml

from gideon.cli import main
from gideon.schema import FolderRule, Schema, SchemaError, infer_schema, load_schema, parse_schema
from gideon.vault import iter_notes

FM = "---\ntitle: T\ndate: 2026-01-01\ntags: [x]\ntype: {type}\n{extra}---\nbody\n"

SAMPLE_VAULT = {
    "README.md": "# Entry\n",
    "inbox.md": "loose thought\n",
    "ideas/first-idea.md": FM.format(type="idea", extra="status: seed\n"),
    "ideas/second.md": FM.format(type="idea", extra="status: active\n"),
    "concepts/alpha.md": FM.format(type="concept", extra=""),
    "concepts/beta.md": FM.format(type="concept", extra=""),
    "concepts/gamma.md": FM.format(type="concept", extra=""),
    "daily/2026-01-01.md": "did things\n",
    "daily/2026-01-02-extra.md": "more\n",
    "proj/overview.md": FM.format(type="project", extra="status: active\n"),
    "proj/meetings/2026-01-03-kickoff.md": FM.format(type="project", extra="status: active\n"),
    "proj/ideas/maybe.md": FM.format(type="idea", extra="status: seed\n"),
    "proj/notes/details.md": FM.format(type="project", extra="status: active\n"),
    "skills/tool/SKILL.md": "---\nname: tool\ndescription: does x\n---\n",
}


def test_deepest_folder_rule_wins():
    """A subfolder rule must override its parent, or nested project folders get wrong rules."""
    schema = Schema(folders={"proj": FolderRule(type="project"), "proj/ideas/": FolderRule()})
    assert schema.rule_for("proj/ideas/x.md")[0] == "proj/ideas"
    assert schema.rule_for("proj/meetings/y.md")[0] == "proj"
    assert schema.rule_for("other/z.md") is None
    assert Schema(folders={".": FolderRule()}).rule_for("other/z.md")[0] == "."


def test_raw_folder_by_name_matches_any_depth_and_path_only_that_folder():
    """Raw source folders are exempt wherever they sit, but a path entry must stay precise."""
    by_name = Schema(raw=["sources"])
    assert by_name.is_raw("a/sources/x.md")
    assert by_name.is_raw("a/sources/sub/y.md")
    assert not by_name.is_raw("sources-old/z.md")
    by_path = Schema(raw=["a/sources"])
    assert by_path.is_raw("a/sources/x.md")
    assert not by_path.is_raw("b/sources/x.md")


def test_schema_typo_gives_readable_error(make_vault):
    """A misspelled key must name the culprit instead of being silently ignored."""
    root = make_vault({".gideon/schema.yaml": "folders:\n  ideas:\n    stauts: [seed]\n"})
    with pytest.raises(SchemaError, match=r"folders\.ideas\.stauts"):
        load_schema(root)


def test_missing_schema_file_is_not_an_error(make_vault):
    """A vault without Gideon set up yet is a normal state."""
    assert load_schema(make_vault({"a.md": ""})) is None


def test_infer_describes_existing_conventions(make_vault):
    """Inference must capture the habits a vault follows, so adopting Gideon starts green."""
    schema = infer_schema(list(iter_notes(make_vault(SAMPLE_VAULT))))
    assert schema.required_fields == ["title", "date", "tags", "type"]
    assert schema.folders["ideas"] == FolderRule(
        type="idea", status=["active", "seed"], naming="slug"
    )
    assert schema.folders["concepts"] == FolderRule(type="concept", naming="slug")
    assert schema.folders["daily"] == FolderRule(required_fields=[], naming="date")
    assert schema.folders["proj"] == FolderRule(type="project", status=["active"], naming="slug")
    assert schema.folders["proj/ideas"].type == "idea"
    assert schema.folders["proj/meetings"].naming == "date"
    assert "proj/notes" not in schema.folders  # the parent's rule already describes it
    assert schema.folders["skills"].required_fields == ["name", "description"]
    assert schema.folders["."].required_fields == []  # loose notes at the root


def test_infer_makes_the_most_shared_field_list_the_default(make_vault):
    """Folders should list only their exceptions, not repeat the vault-wide fields."""
    files = dict(SAMPLE_VAULT)
    files.update({f"extra/n{i}.md": FM.format(type="note", extra="status: x\n") for i in range(9)})
    schema = infer_schema(list(iter_notes(make_vault(files))))
    assert schema.required_fields == ["title", "date", "tags", "type"]
    assert schema.folders["concepts"].required_fields is None


def test_cli_infer_prints_a_loadable_schema(make_vault, capsys):
    """The printed schema must round-trip, since users save it as is."""
    root = make_vault(SAMPLE_VAULT)
    assert main(["schema", "infer", "--vault", str(root)]) == 0
    printed = capsys.readouterr().out
    (root / ".gideon").mkdir()
    (root / ".gideon/schema.yaml").write_text(printed)
    assert load_schema(root) == infer_schema(list(iter_notes(root)))
    assert yaml.safe_load(printed)["version"] == 1


def test_newer_schema_version_asks_to_upgrade():
    with pytest.raises(SchemaError, match="version 2.*upgrade Gideon"):
        parse_schema("version: 2\n")
