"""Import bookkeeping: dedupe, classification, retry (FR-2, FR-3, FR-8, FR-9)."""

import pymupdf
import pytest
from pathlib import Path

from thinkshelf import paths
from thinkshelf.core import db, sources
from thinkshelf.core.extract import EXTRACTOR_VERSION


def make_pdf(path, text="hello world") -> str:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    document.save(path)
    document.close()
    return str(path)


@pytest.fixture
def store(monkeypatch, tmp_path):
    monkeypatch.setenv("THINKSHELF_DATA_DIR", str(tmp_path / "store"))
    paths.ensure_data_dir()
    app = db.open_app_db()
    project_id = "testproject1"
    with app:
        app.execute(
            "INSERT INTO project (id, name, created_at, updated_at) VALUES (?, 'p', 'now', 'now')",
            (project_id,),
        )
    index = db.open_index_db(project_id)
    yield app, index, project_id
    index.close()
    app.close()


def test_add_source_records_metadata_and_queues_job(store, tmp_path):
    app, index, project_id = store
    pdf = make_pdf(tmp_path / "paper.pdf")

    result = sources.add_sources(app, index, project_id, [pdf], "paper")

    assert len(result["added"]) == 1
    source = result["added"][0]
    assert source["status"] == "pending"
    assert source["source_type"] == "paper"
    assert source["name"] == "paper.pdf"
    assert source["sha256"]
    assert source["size"] > 0
    assert (
        app.execute("SELECT count(*) FROM job WHERE state = 'pending'").fetchone()[0]
        == 1
    )


def test_duplicate_paths_queue_only_one_import(store, tmp_path):
    app, index, project_id = store
    pdf = make_pdf(tmp_path / "paper.pdf")

    result = sources.add_sources(app, index, project_id, [pdf, pdf], "paper")

    assert len(result["added"]) == 1
    assert (
        app.execute("SELECT count(*) FROM job WHERE state = 'pending'").fetchone()[0]
        == 1
    )


def test_identical_copies_queue_only_one_import(store, tmp_path):
    app, index, project_id = store
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"
    first_dir.mkdir()
    second_dir.mkdir()
    first = first_dir / "paper.pdf"
    second = second_dir / "paper.pdf"
    make_pdf(first, "same bytes")
    second.write_bytes(first.read_bytes())

    result = sources.add_sources(
        app, index, project_id, [str(first), str(second)], "paper", copy=True
    )

    assert len(result["added"]) == 1
    assert (
        app.execute("SELECT count(*) FROM job WHERE state = 'pending'").fetchone()[0]
        == 1
    )


def test_unchanged_source_is_not_re_queued(store, tmp_path):
    app, index, project_id = store
    pdf = make_pdf(tmp_path / "paper.pdf")
    sources.add_sources(app, index, project_id, [pdf], "paper")
    with index:
        index.execute(
            "UPDATE source SET status = 'indexed', extractor_version = ?",
            (EXTRACTOR_VERSION,),
        )

    result = sources.add_sources(app, index, project_id, [pdf], "paper")

    assert result["added"] == []
    assert len(result["skipped"]) == 1
    assert app.execute("SELECT count(*) FROM job").fetchone()[0] == 1


def test_changed_source_is_requeued(store, tmp_path):
    app, index, project_id = store
    pdf = tmp_path / "paper.pdf"
    make_pdf(pdf)
    sources.add_sources(app, index, project_id, [pdf], "paper")
    with index:
        index.execute("UPDATE source SET status = 'indexed', extractor_version = '1'")
    make_pdf(pdf, "different content")

    result = sources.add_sources(app, index, project_id, [pdf], "paper")

    assert len(result["added"]) == 1
    assert result["added"][0]["status"] == "pending"
    assert app.execute("SELECT count(*) FROM job").fetchone()[0] == 2


def test_folder_is_scanned_and_unsupported_files_reported(store, tmp_path):
    app, index, project_id = store
    folder = tmp_path / "material"
    folder.mkdir()
    make_pdf(folder / "a.pdf")
    make_pdf(folder / "b.pdf")
    (folder / "notes.tex").write_text("not supported yet")

    result = sources.add_sources(
        app, index, project_id, [str(folder)], "course_material"
    )

    assert len(result["added"]) == 2
    assert result["rejected"] == [str(folder / "notes.tex")]


def test_missing_path_is_rejected_not_crashing(store, tmp_path):
    app, index, project_id = store

    result = sources.add_sources(
        app, index, project_id, [str(tmp_path / "nope.pdf")], "paper"
    )

    assert result["added"] == []
    assert result["rejected"] == [str(tmp_path / "nope.pdf")]


def test_unknown_source_type_is_refused(store, tmp_path):
    app, index, project_id = store
    pdf = make_pdf(tmp_path / "paper.pdf")

    with pytest.raises(ValueError, match="unknown source type"):
        sources.add_sources(app, index, project_id, [pdf], "blogpost")


def test_retry_clears_error_and_queues_again(store, tmp_path):
    app, index, project_id = store
    pdf = make_pdf(tmp_path / "paper.pdf")
    source = sources.add_sources(app, index, project_id, [pdf], "paper")["added"][0]
    with index:
        index.execute("UPDATE source SET status = 'failed', error = 'boom'")

    retried = sources.retry_source(app, index, project_id, source["id"])
    assert retried is not None

    assert retried["status"] == "pending"
    assert retried["error"] is None
    assert [row[0] for row in app.execute("SELECT kind FROM job ORDER BY id")] == [
        "import_source",
        "import_source",
    ]
    assert app.execute("SELECT count(*) FROM job").fetchone()[0] == 2


def test_retry_of_an_extracted_source_resumes_without_reextracting(store, tmp_path):
    app, index, project_id = store
    pdf = make_pdf(tmp_path / "paper.pdf")
    source = sources.add_sources(app, index, project_id, [pdf], "paper")["added"][0]
    with index:
        index.execute("UPDATE source SET status = 'partial', section_count = 3")

    sources.retry_source(app, index, project_id, source["id"])

    assert [row[0] for row in app.execute("SELECT kind FROM job ORDER BY id")] == [
        "import_source",
        "transform_source",
    ]


def test_readding_an_indexed_source_as_another_type_reclassifies_it(store, tmp_path):
    app, index, project_id = store
    pdf = make_pdf(tmp_path / "paper.pdf")
    source = sources.add_sources(app, index, project_id, [pdf], "paper")["added"][0]
    with index:
        index.execute(
            "UPDATE source SET status = 'indexed', extractor_version = ?",
            (EXTRACTOR_VERSION,),
        )

    result = sources.add_sources(app, index, project_id, [pdf], "meeting_note")

    assert result["added"] == []
    assert result["skipped"][0]["source_type"] == "meeting_note"
    reloaded = sources.get_source(index, source["id"])
    assert reloaded is not None
    assert reloaded["source_type"] == "meeting_note"
    assert app.execute("SELECT count(*) FROM job").fetchone()[0] == 1


def test_folder_skips_tooling_folders(store, tmp_path):
    app, index, project_id = store
    folder = tmp_path / "repo"
    (folder / ".git").mkdir(parents=True)
    (folder / ".venv" / "lib").mkdir(parents=True)
    (folder / "node_modules" / "pkg").mkdir(parents=True)
    make_pdf(folder / "paper.pdf")
    (folder / "notes.md").write_text("real material")
    (folder / ".git" / "README.md").write_text("repository metadata")
    (folder / ".venv" / "lib" / "LICENSE.txt").write_text("licence text")
    (folder / "node_modules" / "pkg" / "README.md").write_text("package readme")

    result = sources.add_sources(app, index, project_id, [str(folder)], "paper")

    assert sorted(
        Path(row["path"]).relative_to(folder).as_posix() for row in result["added"]
    ) == [
        "notes.md",
        "paper.pdf",
    ]
    assert result["rejected"] == []


def test_relative_path_is_refused(store, tmp_path):
    app, index, project_id = store

    with pytest.raises(ValueError, match="must be absolute"):
        sources.add_sources(app, index, project_id, ["paper.pdf"], "paper")


def test_folder_without_supported_files_adds_nothing(store, tmp_path):
    app, index, project_id = store
    folder = tmp_path / "only-tex"
    folder.mkdir()
    (folder / "notes.tex").write_text("nothing to extract yet")

    result = sources.add_sources(app, index, project_id, [str(folder)], "paper")

    assert result["added"] == []
    assert result["rejected"] == [str(folder / "notes.tex")]


def test_delete_source_removes_rows_entities_and_a_copied_file(store, tmp_path):
    app, index, project_id = store
    pdf = make_pdf(tmp_path / "paper.pdf")
    source = sources.add_sources(app, index, project_id, [pdf], "paper")["added"][0]

    copy = paths.project_dir(project_id) / "sources" / "paper.pdf"
    copy.parent.mkdir()
    copy.write_bytes((tmp_path / "paper.pdf").read_bytes())
    with index:
        index.execute("UPDATE source SET path = ?, status = 'indexed'", (str(copy),))
        section = index.execute(
            "INSERT INTO section (source_id, ordinal, kind, title, page_no, text) "
            "VALUES (?, 1, 'chunk', 't', 1, 'body')",
            (source["id"],),
        )
        record = index.execute(
            "INSERT INTO record (source_id, section_id, ordinal, text, summary, "
            "model, prompt_version) VALUES (?, ?, 1, 'body', 'summary', 'm', '1')",
            (source["id"], section.lastrowid),
        )
        entity = index.execute(
            "INSERT INTO entity (name, name_key, entity_type, description) "
            "VALUES ('graph rag', 'graph rag', 'Concept', '')"
        )
        index.execute(
            "INSERT INTO record_entity (record_id, entity_id) VALUES (?, ?)",
            (record.lastrowid, entity.lastrowid),
        )
        index.execute(
            "INSERT INTO relationship (record_id, source_entity_id, target_entity_id, "
            "relation, description, model, prompt_version) VALUES (?, ?, ?, 'uses', '', 'm', '1')",
            (record.lastrowid, entity.lastrowid, entity.lastrowid),
        )

    assert sources.delete_source(app, index, project_id, source["id"]) is True

    assert sources.get_source(index, source["id"]) is None
    assert index.execute("SELECT count(*) FROM record").fetchone()[0] == 0
    assert index.execute("SELECT count(*) FROM entity").fetchone()[0] == 0
    assert (
        app.execute("SELECT count(*) FROM job WHERE state = 'pending'").fetchone()[0]
        == 0
    )
    assert not copy.exists()


def test_delete_referenced_source_keeps_the_file(store, tmp_path):
    app, index, project_id = store
    pdf = make_pdf(tmp_path / "paper.pdf")
    source = sources.add_sources(app, index, project_id, [pdf], "paper")["added"][0]

    assert sources.delete_source(app, index, project_id, source["id"]) is True
    assert (tmp_path / "paper.pdf").exists()
    assert sources.delete_source(app, index, project_id, source["id"]) is False


def test_copy_puts_the_source_inside_the_project(store, tmp_path):
    app, index, project_id = store
    pdf = make_pdf(tmp_path / "paper.pdf")

    source = sources.add_sources(app, index, project_id, [pdf], "paper", copy=True)[
        "added"
    ][0]

    copy = paths.project_dir(project_id) / "sources" / "paper.pdf"
    assert copy.exists()
    assert source["path"] == str(copy)
    assert (tmp_path / "paper.pdf").exists()


def test_copy_reuses_an_identical_file_and_renames_a_different_one(store, tmp_path):
    app, index, project_id = store
    first_dir = tmp_path / "first"
    first_dir.mkdir()
    first = make_pdf(first_dir / "paper.pdf")
    sources.add_sources(app, index, project_id, [first], "paper", copy=True)
    with index:
        index.execute(
            "UPDATE source SET status = 'indexed', extractor_version = ?",
            (EXTRACTOR_VERSION,),
        )

    again = sources.add_sources(app, index, project_id, [first], "paper", copy=True)

    assert again["added"] == []
    assert len(again["skipped"]) == 1
    assert not (paths.project_dir(project_id) / "sources" / "paper-2.pdf").exists()

    second_dir = tmp_path / "second"
    second_dir.mkdir()
    second = make_pdf(second_dir / "paper.pdf", "different content")
    result = sources.add_sources(app, index, project_id, [second], "paper", copy=True)

    assert len(result["added"]) == 1
    assert result["added"][0]["path"].endswith("sources/paper-2.pdf")
