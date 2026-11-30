from __future__ import annotations

import base64
import sqlite3
import zipfile
from io import BytesIO
from pathlib import Path

import pytest
from docx import Document

from zorvyn.server.docx_export import docx_bytes
from zorvyn.server.export_archive import build_archive


_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
)


def test_docx_embeds_only_images_supplied_by_resolver(tmp_path: Path) -> None:
    image = tmp_path / "trigger.png"
    image.write_bytes(_PNG)
    requested = []

    def resolve(source):
        requested.append(source)
        return image if source == "assets/trigger.png" else None

    content = docx_bytes(
        "Proof", "web", "Before ![触发结果](assets/trigger.png) after\n\n"
        "![unavailable](https://example.test/pic.png)",
        image_resolver=resolve,
    )
    with zipfile.ZipFile(BytesIO(content)) as zf:
        media = [name for name in zf.namelist() if name.startswith("word/media/")]
        assert len(media) == 1
        assert zf.read(media[0]) == _PNG
        assert "触发结果" in zf.read("word/document.xml").decode()
    doc = Document(BytesIO(content))
    assert len(doc.inline_shapes) == 1
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "Before " in text and " after" in text
    assert "unavailable" in text
    assert requested == ["assets/trigger.png", "https://example.test/pic.png"]


def test_docx_default_never_opens_markdown_image_paths(tmp_path: Path) -> None:
    image = tmp_path / "private.png"
    image.write_bytes(_PNG)
    content = docx_bytes("Proof", "web", f"![local]({image.as_posix()})")
    assert not Document(BytesIO(content)).inline_shapes


@pytest.mark.parametrize("image_content", [
    b"not an image",
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\x00IEND\xaeB\x60\x82",  # No IHDR chunk.
])
def test_docx_missing_or_invalid_image_keeps_readable_fallback(tmp_path: Path, image_content: bytes) -> None:
    invalid = tmp_path / "invalid.png"
    invalid.write_bytes(image_content)
    content = docx_bytes(
        "Proof", "web", "![evidence](assets/invalid.png)",
        image_resolver=lambda source: invalid,
    )
    assert "evidence" in "\n".join(p.text for p in Document(BytesIO(content)).paragraphs)


def test_docx_preserves_image_examples_inside_code_blocks(tmp_path: Path) -> None:
    image = tmp_path / "trigger.png"
    image.write_bytes(_PNG)
    requested = []

    def resolve(source):
        requested.append(source)
        return image

    content = docx_bytes(
        "Proof", "web", "`![inline](assets/trigger.png)`\n\n"
        "~~~markdown\n![fenced](assets/trigger.png)\n~~~", image_resolver=resolve,
    )
    assert not Document(BytesIO(content)).inline_shapes
    assert requested == []


@pytest.mark.parametrize("source", [
    "../trigger.png", "assets/../trigger.png", "assets/%2e%2e/trigger.png",
    "assets/%2e%2e%2fsecret.png", "assets/..%5csecret.png", "assets/nested/trigger.png",
    "C:/private.png", "file:///private.png", "https://example.test/pic.png",
    "/challenges/another/writeup/assets/trigger.png",
    "/challenges/ch1/writeup/assets/trigger.png?download=1",
    "/challenges/ch1/writeup/assets/trigger.png#part", "assets/a%00.png",
])
def test_image_sources_cannot_escape_challenge_assets(source: str) -> None:
    from zorvyn.server.writeup_assets import source_filename

    assert source_filename(source, "ch1") is None


@pytest.mark.parametrize("source", [
    "assets/trigger%20result.png", "./assets/trigger%20result.png",
    "screenshots/trigger%20result.png", "/challenges/ch1/writeup/assets/trigger%20result.png",
])
def test_image_sources_allow_owned_asset_references(source: str) -> None:
    from zorvyn.server.writeup_assets import source_filename

    assert source_filename(source, "ch1") == "trigger result.png"


def test_exported_markdown_has_relative_images_and_ignores_code(tmp_path: Path) -> None:
    from zorvyn.server.writeup_assets import export_markdown

    image = tmp_path / "flag result.png"
    image.write_bytes(_PNG)
    source = "/challenges/ch1/writeup/assets/flag%20result.png"
    markdown = (
        f'![Flag]({source} "Evidence")\n\n'
        f'`![inline]({source})`\n\n```markdown\n![code]({source})\n```\n'
    )
    requested = []

    def resolve(value):
        requested.append(value)
        return image

    exported, assets = export_markdown(markdown, resolve)
    assert '![Flag](assets/flag%20result.png "Evidence")' in exported
    assert f'`![inline]({source})`' in exported
    assert f'![code]({source})' in exported
    assert assets == {"assets/flag result.png": image}
    assert requested == [source]


def _archive_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE competitions (id TEXT PRIMARY KEY, name TEXT);
        CREATE TABLE challenges (id TEXT PRIMARY KEY, title TEXT, category TEXT, points INTEGER,
            difficulty INTEGER, description TEXT, env_url TEXT, goal_text TEXT, solved_at TEXT,
            project_id TEXT, competition_id TEXT);
        CREATE TABLE challenge_writeups (challenge_id TEXT PRIMARY KEY, markdown TEXT,
            model TEXT, created_at TEXT);
        CREATE TABLE challenge_writeup_versions (challenge_id TEXT, mode TEXT, markdown TEXT,
            model TEXT, created_at TEXT, updated_at TEXT, generated_by TEXT, status TEXT, error TEXT,
            PRIMARY KEY(challenge_id, mode));
        INSERT INTO competitions VALUES ('cup', 'Cup');
        INSERT INTO challenges VALUES ('ch1', 'Proof', 'web', 100, 2, 'Description', '', '',
            '2026-11-28T01:00:00Z', NULL, 'cup');
    """)
    return conn


def _version(conn, mode, markdown, status="ready"):
    conn.execute(
        "INSERT INTO challenge_writeup_versions VALUES ('ch1', ?, ?, 'model', '2026-11-28',"
        " '2026-11-28', 'llm', ?, '')", (mode, markdown, status),
    )


def test_archive_variants_include_offline_markdown_and_embedded_images(tmp_path, monkeypatch):
    from zorvyn.server import writeup_assets

    image = tmp_path / "trigger.png"
    image.write_bytes(_PNG)
    source = "/challenges/ch1/writeup/assets/trigger.png"
    monkeypatch.setattr(writeup_assets, "challenge_image_resolver", lambda conn, challenge_id:
                        lambda value: image if value in (source, "assets/trigger.png") else None)
    conn = _archive_db()
    _version(conn, "submit", f"Submission proof\n\n![Evidence]({source})")
    _version(conn, "rookie", "Beginner explanation")

    content, name, count, missing = build_archive(conn, "cup")
    assert (name, count, missing) == ("Cup", 1, [])
    with zipfile.ZipFile(BytesIO(content)) as zf:
        prefix = "Cup/Proof/WP/"
        assert zf.read(prefix + "Proof-WP-submit.md").decode() == (
            "Submission proof\n\n![Evidence](assets/trigger.png)"
        )
        assert zf.read(prefix + "Proof-WP-rookie.md").decode() == "Beginner explanation"
        assert zf.read(prefix + "assets/trigger.png") == _PNG
        with zipfile.ZipFile(BytesIO(zf.read(prefix + "Proof-WP-submit.docx"))) as doc:
            assert any(p.startswith("word/media/") for p in doc.namelist())
        beginner = Document(BytesIO(zf.read(prefix + "Proof-WP-rookie.docx")))
        assert "Submission proof" not in "\n".join(p.text for p in beginner.paragraphs)


@pytest.mark.parametrize("mode,other", [("submit", "rookie"), ("rookie", "submit")])
def test_archive_mode_selection_does_not_include_other_version(mode, other):
    conn = _archive_db()
    _version(conn, "submit", "submission-marker")
    _version(conn, "rookie", "beginner-marker")
    content, _, _, _ = build_archive(conn, "cup", mode=mode)
    with zipfile.ZipFile(BytesIO(content)) as zf:
        assert any(n.endswith(f"-WP-{mode}.md") for n in zf.namelist())
        assert not any(f"-WP-{other}." in n for n in zf.namelist())
        for name in zf.namelist():
            if name.endswith(".md"):
                assert ("beginner-marker" if other == "rookie" else "submission-marker") not in zf.read(name).decode()


def test_archive_legacy_fallback_is_rookie_and_not_fabricated_submit():
    conn = _archive_db()
    conn.execute("INSERT INTO challenge_writeups VALUES ('ch1', 'legacy beginner', 'm', '2026-11-28')")
    content, _, _, missing = build_archive(conn, "cup", mode="rookie")
    with zipfile.ZipFile(BytesIO(content)) as zf:
        assert zf.read("Cup/Proof/WP/Proof-WP-rookie.md") == b"legacy beginner"
    assert missing == []
    submit_content, _, _, submit_missing = build_archive(conn, "cup", mode="submit")
    with zipfile.ZipFile(BytesIO(submit_content)) as zf:
        assert not any("/WP/" in n for n in zf.namelist())
    assert submit_missing


def test_archive_does_not_export_failed_variants_or_stale_legacy_copy():
    conn = _archive_db()
    _version(conn, "submit", "failed text", status="failed")
    conn.execute("INSERT INTO challenge_writeups VALUES ('ch1', 'stale copy', 'm', '2026-11-28')")
    content, _, _, missing = build_archive(conn, "cup", mode="both")
    with zipfile.ZipFile(BytesIO(content)) as zf:
        assert not any("/WP/" in n for n in zf.namelist())
    assert missing


def test_archive_rejects_unknown_mode():
    with pytest.raises(ValueError):
        build_archive(_archive_db(), "cup", mode="unknown")
