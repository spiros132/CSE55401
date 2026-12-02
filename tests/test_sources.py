"""Import bookkeeping: dedupe, classification, retry (FR-2, FR-3, FR-8, FR-9)."""

import pymupdf
import pytest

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
    assert app.execute("SELECT count(*) FROM job WHERE state = 'pending'").fetchone()[0] == 1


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

    result = sources.add_sources(app, index, project_id, [str(folder)], "course_material")

    assert len(result["added"]) == 2
    assert result["rejected"] == [str(folder / "notes.tex")]


def test_missing_path_is_rejected_not_crashing(store, tmp_path):
    app, index, project_id = store

    result = sources.add_sources(app, index, project_id, [str(tmp_path / "nope.pdf")], "paper")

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
    assert app.execute("SELECT count(*) FROM job").fetchone()[0] == 2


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
