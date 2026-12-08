import pytest

from gideon.cli import main
from gideon.init import TEMPLATES, InitError, init_vault
from gideon.lint import lint_vault
from gideon.schema import SCHEMA_PATH, load_schema
from gideon.write import create_note


@pytest.mark.parametrize("template", list(TEMPLATES))
def test_fresh_vault_passes_lint(tmp_path, template):
    root = tmp_path / "notes"
    created = init_vault(root, template)
    assert {SCHEMA_PATH, "README.md"} <= set(created)
    assert lint_vault(root, load_schema(root)) == []
    for folder in TEMPLATES[template].folders:
        assert (root / folder).is_dir()


def test_para_vault_takes_notes_that_follow_it(tmp_path):
    init_vault(tmp_path, "para")
    fields = {"type": "project", "status": "active", "tags": ["home"]}
    create_note(tmp_path, load_schema(tmp_path), "projects", "Paint", fields, "Blue.", "test")
    assert [f.rule for f in lint_vault(tmp_path, load_schema(tmp_path))] == ["orphan"]


def test_existing_schema_is_never_overwritten(tmp_path):
    (tmp_path / ".gideon").mkdir()
    (tmp_path / SCHEMA_PATH).write_text("version: 1\n")
    with pytest.raises(InitError, match="already exists"):
        init_vault(tmp_path, "para")
    assert (tmp_path / SCHEMA_PATH).read_text() == "version: 1\n"
    assert not (tmp_path / "projects").exists()


def test_existing_readme_is_kept(tmp_path):
    (tmp_path / "README.md").write_text("mine\n")
    assert "README.md" not in init_vault(tmp_path, "minimal")
    assert (tmp_path / "README.md").read_text() == "mine\n"


def test_cli_init(tmp_path, capsys):
    assert main(["init", str(tmp_path / "v"), "--template", "llm-wiki"]) == 0
    assert "created .gideon/schema.yaml" in capsys.readouterr().out
    assert main(["init", str(tmp_path / "v")]) == 1
