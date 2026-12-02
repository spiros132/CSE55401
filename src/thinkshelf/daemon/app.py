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
from thinkshelf.core import config, db, jobs, projects, providers, retrieve, sources
from thinkshelf.core.llm import ModelClient
from thinkshelf.core.models import SOURCE_TYPES
from thinkshelf.daemon import workers
from thinkshelf.wire import (
    AddSourcesOut,
    HealthOut,
    ModelProbe,
    ProjectOut,
    ProjectsOut,
    RelatedOut,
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


class RoleIn(BaseModel):
    base_url: str
    model: str
    api_key_env: str | None = None


class SettingsIn(BaseModel):
    roles: dict[str, RoleIn | None] = Field(default_factory=dict)
    remote_enabled: bool = False


class SearchIn(BaseModel):
    query: str
    source_types: list[str] | None = None
    source_ids: list[str] | None = None
    limit: int = Field(default=10, ge=1, le=50)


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

    def require_project(conn: sqlite3.Connection, project_id: str) -> ProjectOut:
        project = projects.get_project(conn, project_id)
        if project is None:
            raise HTTPException(404, f"no such project: {project_id}")
        return project

    @app.get("/health")
    async def health() -> HealthOut:
        conn = app.state.conn
        settings = config.load_settings(conn)
        probes = await asyncio.gather(*(probe_role(role) for role in settings.roles().values()))
        return {
            "status": "ok",
            "version": __version__,
            "data_dir": str(paths.data_dir()),
            "remote_enabled": settings.remote_enabled,
            "models": dict(zip(config.ROLES, probes, strict=True)),
            "source_types": list(SOURCE_TYPES),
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
        return {"roles": roles, "remote_enabled": settings.remote_enabled}

    @app.put("/settings")
    def put_settings(body: SettingsIn) -> SettingsOut:
        unknown = set(body.roles) - set(config.ROLES)
        if unknown:
            raise HTTPException(400, f"unknown model role(s): {', '.join(sorted(unknown))}")
        try:
            roles = {
                name: config.ModelRole(**role.model_dump()) if role else None
                for name, role in body.roles.items()
            }
            for role in roles.values():
                if role is not None:
                    config.check_endpoint(role.base_url, body.remote_enabled)
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, str(exc)) from exc

        settings = config.Settings(**roles, remote_enabled=body.remote_enabled)
        with app_conn() as conn:
            config.save_settings(conn, settings)
        return get_settings()

    @app.get("/providers")
    def list_providers() -> ProvidersOut:
        with httpx2.Client(timeout=providers.TIMEOUT) as client:
            found = providers.discover(client)
        summary: list[ProviderSummary] = [
            {"name": entry["name"], "reachable": entry["reachable"], "error": entry["error"]}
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
                updated = projects.update_project(conn, project_id, body.name, body.description)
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
                        app_db_conn, index, project_id, body.paths, body.source_type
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

    @app.post("/projects/{project_id}/search")
    def search(project_id: str, body: SearchIn) -> SearchOut:
        with app_conn() as app_db_conn:
            require_project(app_db_conn, project_id)
            role = config.load_settings(app_db_conn).embedding
        index = db.open_index_db(project_id)
        try:
            return retrieve.search(
                index,
                body.query,
                source_types=body.source_types,
                source_ids=body.source_ids,
                limit=body.limit,
                embedder=ModelClient(role) if role else None,
            )
        finally:
            index.close()

    @app.get("/projects/{project_id}/records/{record_id}/related")
    def related(project_id: str, record_id: int) -> RelatedOut:
        with app_conn() as app_db_conn:
            require_project(app_db_conn, project_id)
        index = db.open_index_db(project_id)
        try:
            results = retrieve.related_hits(index, record_id)
        finally:
            index.close()
        if not results:
            raise HTTPException(404, f"no material related to record {record_id}")
        return {"results": results}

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
