import pytest

from gideon.vault import LinkResolver, iter_notes, list_files, parse_note


def test_escaped_pipe_link_in_table_keeps_target():
    """Links in Obsidian tables escape the alias pipe; the target must survive."""
    note = parse_note("a.md", b"| col |\n|---|\n| [[folder/b\\|Alias]] |\n")
    assert note.links == ("folder/b",)


def test_links_inside_code_are_ignored():
    """Examples in code blocks and inline code are not links and must not be reported as broken."""
    body = "See [[real]].\n\n```\n[[fenced]]\n```\n\nUse `[[inline]]` syntax.\n"
    assert parse_note("a.md", body.encode()).links == ("real",)


def test_link_targets_drop_aliases_headings_and_blocks():
    """A link to a heading or block still points at the note itself."""
    body = "[[n1|alias]] [[n2#Heading]] [[n3#^block]] ![[img.png]] [[#local]]"
    assert parse_note("a.md", body.encode()).links == ("n1", "n2", "n3", "img.png")


def test_relative_markdown_links_are_kept_and_urls_dropped():
    """Markdown links between notes count as links; web, mail, and query-only links do not."""
    body = "[x](sub/other%20note.md#part) [y](https://example.com) [z](mailto:a@b.c) [q](?tab=1)"
    assert parse_note("a.md", body.encode()).links == ("sub/other note.md",)


def test_invalid_yaml_is_reported_not_raised():
    """One broken note must not stop the whole vault from being read."""
    note = parse_note("a.md", b"---\ntitle: [unclosed\n---\nbody\n")
    assert note.frontmatter is None
    assert note.frontmatter_error.startswith("invalid YAML")
    assert note.body == "body\n"


def test_unsafe_yaml_tags_are_rejected():
    """Vault content is untrusted: YAML must never construct Python objects."""
    note = parse_note("a.md", b"---\nx: !!python/object/apply:os.system ['echo hi']\n---\n")
    assert note.frontmatter is None
    assert note.frontmatter_error is not None


def test_crlf_note_parses_like_lf():
    """Notes saved on Windows must read the same as on macOS or Linux."""
    lf = b"---\ntitle: T\ndate: 2026-01-02\ntags: [a, b]\n---\n# H\n[[x]]\n"
    crlf = parse_note("a.md", lf.replace(b"\n", b"\r\n"))
    assert (crlf.frontmatter, crlf.body, crlf.links) == (
        {"title": "T", "date": "2026-01-02", "tags": ["a", "b"]},
        "# H\n[[x]]\n",
        ("x",),
    )


def test_title_falls_back_to_heading_then_file_name():
    """Every note needs a title for search results, even without frontmatter."""
    assert parse_note("dir/x.md", b"# From heading\n").title == "From heading"
    assert parse_note("dir/my-note.md", b"no heading\n").title == "my-note"


def test_tags_accept_list_or_string():
    """Obsidian accepts tags as a YAML list or a comma/space separated string."""
    assert parse_note("a.md", b"---\ntags: [x, '#y']\n---\n").tags == ["x", "y"]
    assert parse_note("a.md", b"---\ntags: x, y z\n---\n").tags == ["x", "y", "z"]


def test_inline_tags_are_read_after_frontmatter_tags():
    body = (
        "#start and (x) #mid, #nested/tag. #a #2026 #2026-plan\n"
        "# Heading\n## Section #inhead\n"
        "`#code` and\n```\n#fenced\n```\n"
        "[[note#heading]] [l](other.md#anchor) [#text](x.md) https://site.com/#frag a#b\n"
    )
    note = parse_note("a.md", f"---\ntags: [a, b]\n---\n{body}".encode())
    assert note.inline_tags == ["start", "mid", "nested/tag", "a", "2026-plan", "inhead"]
    assert note.tags == ["a", "b", "start", "mid", "nested/tag", "2026-plan", "inhead"]
    assert note.frontmatter_tags == ["a", "b"]


def test_hidden_and_ignored_folders_are_skipped(make_vault):
    """Obsidian config, Gideon state, and ignored folders are not notes."""
    root = make_vault(
        {
            "a.md": "",
            ".obsidian/app.md": "",
            "drafts/b.md": "",
            "keep/c.md": "",
            "keep/img.png": "",
        }
    )
    assert list_files(root, ignore=["drafts"]) == ["a.md", "keep/c.md", "keep/img.png"]
    assert [n.path for n in iter_notes(root, ignore=["drafts"])] == ["a.md", "keep/c.md"]


def test_link_resolution_follows_obsidian_rules():
    """Links resolve by path, by relative path, or by unique file name, ignoring case."""
    resolver = LinkResolver(["Projects/Alpha.md", "notes/beta.md", "notes/img.png", "x/beta.md"])
    assert resolver.resolve("projects/alpha") == "Projects/Alpha.md"
    assert resolver.resolve("Alpha") == "Projects/Alpha.md"
    assert resolver.resolve("img.png") == "notes/img.png"
    assert resolver.resolve("../notes/beta.md", source="x/y.md") == "notes/beta.md"
    assert resolver.resolve("missing") is None


def test_ambiguous_name_prefers_note_in_same_folder():
    """With duplicate file names, the note next to the link wins, as in Obsidian."""
    resolver = LinkResolver(["a/beta.md", "x/beta.md"])
    assert resolver.resolve("beta", source="x/y.md") == "x/beta.md"


def test_yaml_aliases_are_rejected():
    """Aliases let a few bytes expand into a huge object; one note must not exhaust memory."""
    note = parse_note("a.md", b"---\na: &x [1, 2]\nb: [*x, *x]\n---\n")
    assert note.frontmatter is None
    assert "aliases" in note.frontmatter_error


def test_deeply_nested_yaml_is_reported_not_raised():
    """Pathological nesting must not crash reading the whole vault."""
    note = parse_note("a.md", b"---\nx: " + b"[" * 5000 + b"]" * 5000 + b"\n---\n")
    assert note.frontmatter is None
    assert note.frontmatter_error is not None


def test_symlinked_files_are_skipped(make_vault, tmp_path):
    """A symlink must not expose files from outside the vault."""
    secret = tmp_path / "secret.md"
    secret.write_text("private")
    root = make_vault({"a.md": ""})
    try:
        (root / "leak.md").symlink_to(secret)
    except OSError:
        pytest.skip("this system does not allow creating symlinks")
    assert list_files(root) == ["a.md"]
