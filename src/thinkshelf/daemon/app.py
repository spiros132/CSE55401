"""HTTP API over the local Unix socket. Every route opens its own connections."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import AsyncGenerator, Generator
from contextlib import asynccontextmanager, contextmanager

import httpx2
from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, Field

from thinkshelf import __version__, paths
from thinkshelf.core import (
    chat,
    config,
    db,
    jobs,
    pipeline,
    projects,
    providers,
    relationships,
    retrieve,
    sources,
)
from thinkshelf.core.extract import SUPPORTED_SUFFIXES
from thinkshelf.core.llm import LLMError, ModelClient
from thinkshelf.core.models import SOURCE_TYPES
from thinkshelf.daemon import workers
from thinkshelf.wire import (
    AddSourcesOut,
    ChatCitation,
    ChatMessageOut,
    ChatMessagesOut,
    HealthOut,
    ModelProbe,
    ProjectOut,
    ProjectsOut,
    RelatedOut,
    RecordDetail,
    ProviderModel,
    ProvidersOut,
    ProviderSummary,
    Role,
    RoleOut,
    SearchOut,
    SettingsOut,
    SourceOut,
    SourcesOut,
)


async def probe_role(role: config.ModelRole | None) -> ModelProbe:
    """Report whether an endpoint answers and exposes its configured model (FR-24)."""
    if role is None:
        return {"configured": False, "reachable": None, "model_available": None}
    url = role.base_url.rstrip("/") + "/models"
    try:
        async with httpx2.AsyncClient(timeout=1.5) as client:
            response = await client.get(url)
        if response.status_code != 200:
            return {
                "configured": True,
                "reachable": False,
                "model_available": None,
                "base_url": role.base_url,
                "model": role.model,
                "error": f"/models returned HTTP {response.status_code}",
            }
        try:
            models = response.json()["data"]
            available = role.model in {
                item["id"]
                for item in models
                if isinstance(item, dict) and isinstance(item.get("id"), str)
            }
        except (KeyError, TypeError, ValueError):
            return {
                "configured": True,
                "reachable": True,
                "model_available": None,
                "base_url": role.base_url,
                "model": role.model,
                "error": "/models returned an invalid response",
            }
        return {
            "configured": True,
            "reachable": True,
            "model_available": available,
            "base_url": role.base_url,
            "model": role.model,
        }
    except (httpx2.HTTPError, httpx2.InvalidURL) as exc:
        return {
            "configured": True,
            "reachable": False,
            "model_available": None,
            "base_url": role.base_url,
            "model": role.model,
            "error": str(exc)[:160],
        }


@contextmanager
def app_conn() -> Generator[sqlite3.Connection]:
    conn = db.open_app_db()
    try:
        yield conn
    finally:
        conn.close()


class ProjectIn(BaseModel):
    name: str
    description: str = ""


class ProjectPatch(BaseModel):
    name: str | None = None
    description: str | None = None


class SourcesIn(BaseModel):
    paths: list[str] = Field(min_length=1)
    source_type: str = "paper"
    copy_into: bool = False


class RoleIn(BaseModel):
    base_url: str
    model: str
    api_key_env: str | None = None


class SettingsIn(BaseModel):
    roles: dict[str, RoleIn | None] = Field(default_factory=dict)


class SearchIn(BaseModel):
    query: str
    source_types: list[str] | None = None
    source_ids: list[str] | None = None
    limit: int = Field(default=10, ge=1, le=50)


class ChatIn(BaseModel):
    question: str = Field(min_length=1, max_length=2_000)
    request_id: str | None = Field(default=None, max_length=64)


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(instance: FastAPI) -> AsyncGenerator[None]:
        paths.ensure_data_dir()
        instance.state.conn = db.open_app_db()
        jobs.requeue_stale(instance.state.conn)
        tasks = workers.start(instance.state.conn)
        try:
            yield
        finally:
            await workers.stop(tasks)
            instance.state.conn.close()

    app = FastAPI(title="ThinkShelf", version=__version__, lifespan=lifespan)
    cancelled_chats: set[str] = set()

    def chat_cancelled(request_id: str | None) -> bool:
        if request_id is None:
            return False
        cancelled = request_id in cancelled_chats
        cancelled_chats.discard(request_id)
        return cancelled

    def require_project(conn: sqlite3.Connection, project_id: str) -> ProjectOut:
        project = projects.get_project(conn, project_id)
        if project is None:
            raise HTTPException(404, f"no such project: {project_id}")
        return project

    @app.get("/health")
    async def health() -> HealthOut:
        conn = app.state.conn
        settings = config.load_settings(conn)
        probes = await asyncio.gather(
            *(probe_role(role) for role in settings.roles().values())
        )
        return {
            "status": "ok",
            "version": __version__,
            "data_dir": str(paths.data_dir()),
            "models": dict(zip(config.ROLES, probes, strict=True)),
            "source_types": list(SOURCE_TYPES),
            "extensions": sorted(SUPPORTED_SUFFIXES),
        }

    @app.get("/settings")
    def get_settings() -> SettingsOut:
        with app_conn() as conn:
            settings = config.load_settings(conn)
        roles: dict[Role, RoleOut | None] = {
            name: None
            if role is None
            else {
                "base_url": role.base_url,
                "model": role.model,
                "api_key_env": role.api_key_env,
            }
            for name, role in settings.roles().items()
        }
        return {"roles": roles}

    @app.put("/settings")
    def put_settings(body: SettingsIn) -> SettingsOut:
        unknown = set(body.roles) - set(config.ROLES)
        if unknown:
            raise HTTPException(
                400, f"unknown model role(s): {', '.join(sorted(unknown))}"
            )
        try:
            roles = {
                name: config.ModelRole(**role.model_dump()) if role else None
                for name, role in body.roles.items()
            }
            for role in roles.values():
                if role is not None:
                    config.check_endpoint(role.base_url)
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, str(exc)) from exc

        settings = config.Settings(**roles)
        with app_conn() as conn:
            before = config.load_settings(conn).embedding
            config.save_settings(conn, settings)
            if settings.embedding is not None and (
                before is None or before.model != settings.embedding.model
            ):
                # Vectors from another model cannot be mixed in, so every source is embedded again.
                for project in projects.list_projects(conn):
                    pipeline.enqueue_embed_all(conn, project["id"])
        return get_settings()

    @app.get("/providers")
    def list_providers() -> ProvidersOut:
        with httpx2.Client(timeout=providers.TIMEOUT) as client:
            found = providers.discover(client)
        summary: list[ProviderSummary] = [
            {
                "name": entry["name"],
                "reachable": entry["reachable"],
                "error": entry["error"],
            }
            for entry in found
        ]
        # Filtered here so the TUI never has to know which type fills which role.
        roles: dict[Role, list[ProviderModel]] = {}
        for role in config.ROLES:
            roles[role] = [
                {
                    "provider": entry["name"],
                    "base_url": entry["base_url"],
                    "model": model["model"],
                    "type": model["type"],
                    "vision": model["vision"],
                    "loaded": model["loaded"],
                }
                for entry in found
                for model in providers.for_role(entry["models"], role)
            ]
        return {"providers": summary, "roles": roles}

    @app.get("/projects")
    def list_projects() -> ProjectsOut:
        with app_conn() as conn:
            return {"projects": projects.list_projects(conn)}

    @app.post("/projects", status_code=201)
    def create_project(body: ProjectIn) -> ProjectOut:
        with app_conn() as conn:
            try:
                return projects.create_project(conn, body.name, body.description)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @app.get("/projects/{project_id}")
    def get_project(project_id: str) -> ProjectOut:
        with app_conn() as conn:
            return require_project(conn, project_id)

    @app.patch("/projects/{project_id}")
    def patch_project(project_id: str, body: ProjectPatch) -> ProjectOut:
        with app_conn() as conn:
            try:
                updated = projects.update_project(
                    conn, project_id, body.name, body.description
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            if updated is None:
                raise HTTPException(404, f"no such project: {project_id}")
            return updated

    @app.delete("/projects/{project_id}", status_code=204)
    def delete_project(project_id: str) -> Response:
        with app_conn() as conn:
            if not projects.delete_project(conn, project_id):
                raise HTTPException(404, f"no such project: {project_id}")
        return Response(status_code=204)

    @app.get("/projects/{project_id}/sources")
    def list_sources(project_id: str) -> SourcesOut:
        with app_conn() as app_db_conn:
            require_project(app_db_conn, project_id)
            index = db.open_index_db(project_id)
            try:
                return {"sources": sources.list_sources(index)}
            finally:
                index.close()

    @app.post("/projects/{project_id}/sources", status_code=201)
    def add_sources(project_id: str, body: SourcesIn) -> AddSourcesOut:
        with app_conn() as app_db_conn:
            require_project(app_db_conn, project_id)
            index = db.open_index_db(project_id)
            try:
                try:
                    return sources.add_sources(
                        app_db_conn,
                        index,
                        project_id,
                        body.paths,
                        body.source_type,
                        body.copy_into,
                    )
                except ValueError as exc:
                    raise HTTPException(400, str(exc)) from exc
            finally:
                index.close()

    @app.get("/projects/{project_id}/sources/{source_id}")
    def get_source(project_id: str, source_id: str) -> dict[str, object]:
        with app_conn() as app_db_conn:
            require_project(app_db_conn, project_id)
            index = db.open_index_db(project_id)
            try:
                source = sources.get_source(index, source_id)
                if source is None:
                    raise HTTPException(404, f"no such source: {source_id}")
                return {**source, "sections": sources.list_sections(index, source_id)}
            finally:
                index.close()

    @app.delete("/projects/{project_id}/sources/{source_id}", status_code=204)
    def delete_source(project_id: str, source_id: str) -> Response:
        with app_conn() as app_db_conn:
            require_project(app_db_conn, project_id)
            index = db.open_index_db(project_id)
            try:
                removed = sources.delete_source(
                    app_db_conn, index, project_id, source_id
                )
            finally:
                index.close()
        if not removed:
            raise HTTPException(404, f"no such source: {source_id}")
        return Response(status_code=204)

    @app.post("/projects/{project_id}/search")
    def search(project_id: str, body: SearchIn) -> SearchOut:
        with app_conn() as app_db_conn:
            require_project(app_db_conn, project_id)
            role = config.load_settings(app_db_conn).embedding
        index = db.open_index_db(project_id)
        embedder = ModelClient(role) if role else None
        try:
            return retrieve.search(
                index,
                body.query,
                source_types=body.source_types,
                source_ids=body.source_ids,
                limit=body.limit,
                embedder=embedder,
            )
        finally:
            if embedder is not None:
                embedder.close()
            index.close()

    @app.get("/projects/{project_id}/records/{record_id}")
    def get_record(project_id: str, record_id: int) -> RecordDetail:
        with app_conn() as app_db_conn:
            require_project(app_db_conn, project_id)
        index = db.open_index_db(project_id)
        try:
            record = retrieve.record_detail(index, record_id)
        finally:
            index.close()
        if record is None:
            raise HTTPException(404, f"no such record: {record_id}")
        return record

    @app.get("/projects/{project_id}/records/{record_id}/related")
    def related(project_id: str, record_id: int) -> RelatedOut:
        with app_conn() as app_db_conn:
            require_project(app_db_conn, project_id)
        index = db.open_index_db(project_id)
        try:
            if retrieve.record_detail(index, record_id) is None:
                raise HTTPException(404, f"no such record: {record_id}")
            results = retrieve.related_hits(index, record_id)
        finally:
            index.close()
        return {"results": results}

    @app.get("/projects/{project_id}/chat")
    def get_chat(project_id: str) -> ChatMessagesOut:
        with app_conn() as conn:
            require_project(conn, project_id)
            return {"messages": chat.history(conn, project_id)}

    @app.post("/projects/{project_id}/chat")
    def post_chat(project_id: str, body: ChatIn) -> ChatMessageOut:
        question = body.question.strip()
        if not question:
            raise HTTPException(422, "question must not be blank")
        with app_conn() as conn:
            require_project(conn, project_id)
            settings = config.load_settings(conn)
            previous = chat.history(conn, project_id)

        index = db.open_index_db(project_id)
        embedder: ModelClient | None = None
        try:
            if settings.embedding is not None:
                try:
                    config.check_endpoint(settings.embedding.base_url)
                except ValueError as exc:
                    raise HTTPException(403, str(exc)) from exc
                embedder = ModelClient(settings.embedding)
            prior_question = next(
                (
                    message["content"]
                    for message in reversed(previous)
                    if message["role"] == "user"
                ),
                None,
            )
            retrieval_query = (
                f"{prior_question}\n{question}"
                if prior_question is not None
                else question
            )
            results = retrieve.search(
                index, retrieval_query, limit=chat.MAX_EVIDENCE, embedder=embedder
            )
            evidence = [
                detail
                for hit in results["results"]
                if (detail := retrieve.record_detail(index, hit["record_id"]))
                is not None
            ]
            graph = relationships.context(
                index, [record["record_id"] for record in evidence]
            )
        finally:
            if embedder is not None:
                embedder.close()
            index.close()

        if chat_cancelled(body.request_id):
            raise HTTPException(409, "chat request cancelled")

        citations: list[ChatCitation] = []
        model_name: str | None = None
        if evidence:
            role = settings.large or settings.small
            if role is None:
                raise HTTPException(
                    503, "configure a small or large model to use project chat"
                )
            try:
                config.check_endpoint(role.base_url)
            except ValueError as exc:
                raise HTTPException(403, str(exc)) from exc
            model = ModelClient(role)
            try:
                answer_text, cited_ids = chat.answer(
                    model, question, evidence, previous, graph
                )
            except LLMError as exc:
                raise HTTPException(502, str(exc)) from exc
            finally:
                model.close()
            model_name = role.model
            by_id = {record["record_id"]: record for record in evidence}
            for record_id in cited_ids:
                record = by_id[record_id]
                citations.append(
                    {
                        "record_id": record["record_id"],
                        "source_name": record["source_name"],
                        "source_type": record["source_type"],
                        "path": record["path"],
                        "page_no": record["page_no"],
                        "title": record["title"],
                    }
                )
        else:
            answer_text = (
                "I couldn't find enough evidence in this project's materials to answer."
            )

        if chat_cancelled(body.request_id):
            raise HTTPException(409, "chat request cancelled")

        with app_conn() as conn:
            require_project(conn, project_id)
            return chat.append_turn(
                conn, project_id, question, answer_text, model_name, citations
            )

    @app.post("/projects/{project_id}/chat/{request_id}/cancel", status_code=204)
    def cancel_chat(project_id: str, request_id: str) -> Response:
        with app_conn() as conn:
            require_project(conn, project_id)
        cancelled_chats.add(request_id)
        return Response(status_code=204)

    @app.post("/projects/{project_id}/sources/{source_id}/retry")
    def retry_source(project_id: str, source_id: str) -> SourceOut:
        with app_conn() as app_db_conn:
            require_project(app_db_conn, project_id)
            index = db.open_index_db(project_id)
            try:
                source = sources.retry_source(app_db_conn, index, project_id, source_id)
                if source is None:
                    raise HTTPException(404, f"no such source: {source_id}")
                return source
            finally:
                index.close()

    return app
