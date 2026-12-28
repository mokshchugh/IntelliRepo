"""Authenticated HTTP interface over the Phase 1 index."""

from dataclasses import asdict, replace
from datetime import datetime
import os
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg import Error as PostgresError
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError

from . import application
from .database import Database
from .evaluation.report import published
from .generation import OllamaGenerator, answer
from .git import RepositoryError
from .llama import GENERATORS, QwenGenerator
from .inference import BoundedGenerator, RemoteChat, evidence_allowed
from .ingestion import IndexingError, enqueue, job_status, plan, register
from .retrieval import Evidence, Revision, retrieve
from .retrieval_config import Models, STRATEGIES
from .retrieval_index import find_index
from .service_config import ServiceSettings


class RepositorySummary(BaseModel):
    name: str
    published_snapshot: int | None = None
    can_manage: bool


class CatalogSummary(BaseModel):
    name: str
    classification: Literal["public", "demo"]


class RepositoryDetail(RepositorySummary):
    refs: dict[str, str]
    coverage: dict
    retrieval_strategies: list[str]


class Job(BaseModel):
    id: int
    state: Literal["queued", "running", "published", "failed"]
    plan: dict
    coverage: dict | None = None
    error: str | None = None


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=4000)
    revision: str = Field(min_length=1, max_length=256)
    view: Literal["snapshot", "history", "comparison"] = "snapshot"
    other: str | None = Field(default=None, max_length=256)
    ancestry: Literal["reachable", "first-parent"] = "reachable"
    snapshot: int | None = Field(default=None, gt=0)
    strategy: Literal["R0", "R1", "R2", "R3", "R4", "R5"] = "R0"


class Ask(Query):
    run_key: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    mode: Literal["search", "local", "external"] = "search"
    save: bool = False
    evidence_ids: list[Annotated[str, Field(pattern=r"^E[1-9][0-9]?$")]] = Field(default_factory=list, max_length=18)
    excluded_paths: list[Annotated[str, Field(min_length=1, max_length=256)]] = Field(default_factory=list, max_length=64)
    redact_literals: list[Annotated[str, Field(min_length=1, max_length=512)]] = Field(default_factory=list, max_length=32)


class OpenEvidence(Query):
    evidence_id: str = Field(pattern=r"^E[1-9][0-9]?$")
    snapshot: int = Field(gt=0)
    run_key: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class Claim(BaseModel):
    status: Literal["observed", "documented", "inferred", "unresolved"]
    text: str
    evidence: list[str]


class QueryResult(BaseModel):
    repository: str
    snapshot: int
    view: str
    ancestry: str
    revisions: tuple[Revision, ...]
    tags: dict[str, str]
    limits: tuple[str, ...]
    evidence: tuple[Evidence, ...]
    strategy: str = "R0"
    trace: dict | None = None
    status: str | None = None
    finding: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    claims: list[Claim] | None = None
    saved_id: int | None = None


class EvidenceResult(BaseModel):
    repository: str
    snapshot: int
    evidence: Evidence


class SavedSummary(BaseModel):
    id: int
    snapshot_id: int
    question: str
    created_at: datetime


class SavedAnswer(BaseModel):
    id: int
    question: str
    result: QueryResult
    created_at: datetime


class Grant(BaseModel):
    can_manage: bool = False


def _search(database: Database, name: str, request: Query, models: Models):
    scope = request.model_dump(include={"revision", "view", "other", "ancestry", "snapshot", "strategy"})
    return retrieve(database, name, request.question, models=models, **scope)


def _evidence(result: dict, evidence_id: str) -> dict:
    item = next((item for item in result["evidence"] if item["id"] == evidence_id), None)
    if item is None:
        raise HTTPException(404, "Evidence is unavailable for this request")
    return {"repository": result["repository"], "snapshot": result["snapshot"], "evidence": item}


def create_app(database: Database | None = None, settings: ServiceSettings | None = None,
               retrieval_models: Models | None = None) -> FastAPI:
    database = database or Database(os.environ.get("INTELLIREPO_DSN", ""))
    if settings is None:
        try:
            settings = ServiceSettings.from_environment()
        except (TypeError, ValueError):
            raise RuntimeError("Invalid IntelliRepo server configuration") from None
    app = FastAPI(title="IntelliRepo", version="0.2")
    bearer = HTTPBearer(auto_error=False)
    retrieval_models = retrieval_models if retrieval_models is not None else Models.from_environment()

    @app.middleware("http")
    async def prevent_response_caching(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    def principal(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> str:
        name = settings.identify(credentials.credentials) if credentials else None
        if name is None:
            raise HTTPException(401, "A valid bearer token is required", headers={"WWW-Authenticate": "Bearer"})
        with database.connect() as connection:
            if not application.consume_quota(connection, name, settings.requests_per_minute):
                raise HTTPException(429, "Request quota exceeded", headers={"Retry-After": "60"})
        return name

    def require_operator(name: str = Depends(principal)) -> str:
        if name not in settings.operators:
            raise HTTPException(403, "Operator access required")
        return name

    def catalog_match(row):
        entry = settings.catalog.get(row["name"])
        if entry is None or str(Path(entry.path).resolve()) != row["path"]:
            return False
        expected = asdict(entry.policy())
        for key in ("refs", "file_types", "excluded_paths"):
            expected[key] = list(expected[key])
        return expected == row["policy"]

    def use_scope(connection, name, user, *, manage=False, exclusive=False, cleanup=False):
        try:
            row = application.access(connection, name, user, manage=manage, exclusive=exclusive)
        except IndexingError:
            raise HTTPException(404, "Repository is unavailable for this account") from None
        if not cleanup and not catalog_match(row):
            raise HTTPException(404, "Repository is unavailable for this account")
        return row

    @app.exception_handler(IndexingError)
    def index_error(_request, error):
        return JSONResponse(status_code=422, content={"detail": str(error)})

    @app.exception_handler(RepositoryError)
    def git_error(_request, _error):
        return JSONResponse(status_code=422, content={"detail": "A catalog repository or ref is unavailable"})

    @app.exception_handler(PostgresError)
    @app.exception_handler(SQLAlchemyError)
    def unavailable(_request, _error):
        return JSONResponse(status_code=503, content={"detail": "The index database is unavailable"})

    @app.exception_handler(RequestValidationError)
    def invalid_request(_request, error):
        fields = [".".join(map(str, item["loc"])) for item in error.errors()]
        return JSONResponse(status_code=422, content={"detail": "Invalid request fields: " + ", ".join(fields)})

    @app.get("/health")
    def health():
        with database.connect() as connection:
            current = connection.execute("SELECT to_regclass('repository_grants') AS schema").fetchone()
            if current["schema"] is None:
                raise HTTPException(503, "Index migrations are pending")
        return {"status": "ready"}

    @app.get("/repositories", response_model=list[RepositorySummary])
    def repositories(user: str = Depends(principal)):
        with database.connect() as connection:
            return [row for row in application.list_repositories(connection, user) if catalog_match(row)]

    @app.get("/catalog", response_model=list[CatalogSummary])
    def catalog(_user: str = Depends(require_operator)):
        return [{"name": name, "classification": value.classification} for name, value in sorted(settings.catalog.items())]

    @app.post("/catalog/{name}/activate", response_model=RepositorySummary)
    def activate(name: str, user: str = Depends(require_operator)):
        entry = settings.catalog.get(name)
        if entry is None:
            raise HTTPException(404, "Repository is outside the server catalog")
        with database.connect() as connection:
            row = register(database, name, entry.path, entry.policy(), connection=connection)
            if not application.claim_registration(connection, row["id"], user):
                raise HTTPException(403, "An existing manager must grant access to this repository")
        return {"name": name, "published_snapshot": row["published_snapshot"], "can_manage": True}

    @app.get("/repositories/{name}", response_model=RepositoryDetail)
    def details(name: str, user: str = Depends(principal)):
        with database.connect() as connection:
            repo = use_scope(connection, name, user)
            rows = connection.execute("SELECT name, oid FROM revision_refs WHERE snapshot_id = %s ORDER BY name",
                                      (repo["published_snapshot"],))
            refs = {row["name"]: row["oid"] for row in rows}
            snapshot = connection.execute("SELECT coverage FROM snapshots WHERE id = %s",
                                          (repo["published_snapshot"],)).fetchone()
            options = ["R0"]
            if retrieval_models.embedder is not None and find_index(
                connection, repo["id"], repo["published_snapshot"], retrieval_models.embedder.profile
            ) is not None:
                options = [name for name, settings in STRATEGIES.items()
                           if not settings.rerank or retrieval_models.reranker is not None]
        return {**repo, "refs": refs, "coverage": snapshot["coverage"] if snapshot else {},
                "retrieval_strategies": options}

    @app.get("/repositories/{name}/evaluation")
    def evaluation(name: str, profile: Literal["minilm", "jina", "jina05-qwen", "jina15", "jina15-qwen"] = "minilm",
                   user: str = Depends(principal)):
        with database.connect() as connection:
            use_scope(connection, name, user)
            return published(profile)

    @app.get("/repositories/{name}/plan")
    def preview(name: str, user: str = Depends(principal)):
        with database.connect() as connection:
            use_scope(connection, name, user, manage=True)
            return plan(database, name)

    @app.post("/repositories/{name}/jobs", status_code=202, response_model=Job)
    def queue(name: str, user: str = Depends(principal)):
        with database.connect() as connection:
            use_scope(connection, name, user, manage=True)
            return enqueue(database, name)

    @app.get("/repositories/{name}/jobs", response_model=list[Job])
    def jobs(name: str, user: str = Depends(principal)):
        with database.connect() as connection:
            repo = use_scope(connection, name, user)
            return connection.execute("""
                SELECT id, state, plan, coverage, error FROM ingestion_jobs
                WHERE repository_id = %s ORDER BY id DESC LIMIT 30
            """, (repo["id"],)).fetchall()

    @app.get("/repositories/{name}/jobs/{job_id}", response_model=Job)
    def job(name: str, job_id: int, user: str = Depends(principal)):
        with database.connect() as connection:
            use_scope(connection, name, user)
            return job_status(database, name, job_id)

    @app.post("/repositories/{name}/search", response_model=QueryResult)
    def search(name: str, request: Query, user: str = Depends(principal)):
        with database.connect() as connection:
            use_scope(connection, name, user)
            return asdict(_search(database, name, request, retrieval_models))

    @app.post("/repositories/{name}/evidence", response_model=EvidenceResult)
    def open_evidence(name: str, request: OpenEvidence, user: str = Depends(principal)):
        with database.connect() as connection:
            use_scope(connection, name, user)
            if request.strategy != "R0" and request.run_key is None:
                raise HTTPException(422, "Use the retrieval run key when reopening experimental evidence")
            result = _search(database, name, request, retrieval_models)
            if request.run_key is not None and request.run_key != result.trace["run_key"]:
                raise HTTPException(409, "The retrieval packet changed. Run the search again or open a saved response.")
            return _evidence(asdict(result), request.evidence_id)

    @app.post("/repositories/{name}/ask", response_model=QueryResult)
    def ask(name: str, request: Ask, user: str = Depends(principal)):
        with database.connect() as connection:
            repo = use_scope(connection, name, user)
            result = _search(database, name, request, retrieval_models)
            inference = settings.inference
            generator = None
            if request.mode == "local" and inference.local_model:
                weights = GENERATORS.get(inference.local_model)
                provider = (QwenGenerator(inference.output_tokens, weights=weights) if weights
                            else OllamaGenerator(inference.local_model, inference.output_tokens))
                generator = BoundedGenerator(provider, inference.input_bytes)
            elif request.mode == "external":
                entry = settings.catalog.get(name)
                if entry is None or not entry.external_inference or inference.external_url is None:
                    raise HTTPException(403, "External inference is disabled for this repository")
                if request.snapshot is None or not request.evidence_ids:
                    raise HTTPException(422, "Review search evidence and select its IDs and snapshot before external inference")
                if request.strategy != "R0" and request.run_key is None:
                    raise HTTPException(422, "Approve the original experimental retrieval run before external inference")
                if request.run_key is not None and request.run_key != result.trace["run_key"]:
                    raise HTTPException(409, "The retrieval packet changed. Review the new evidence before sharing.")
                selected = set(request.evidence_ids)
                scope = {item.id for item in result.evidence}
                if not selected <= scope:
                    raise HTTPException(422, "Selected evidence is outside this request")
                excluded = (*entry.excluded_paths, *request.excluded_paths)
                result = replace(result, evidence=tuple(item for item in result.evidence
                               if item.id in selected and evidence_allowed(item, excluded)))
                provider = RemoteChat(inference.external_url, inference.external_model,
                                      inference.external_key.get_secret_value(), inference.output_tokens)
                generator = BoundedGenerator(provider, inference.input_bytes, tuple(request.redact_literals), external=True)
            output = answer(database, result, request.question, generator)
            if request.save:
                output["saved_id"] = application.save_answer(connection, repo["id"], user, request.question, output)
            return output

    @app.get("/repositories/{name}/saved", response_model=list[SavedSummary])
    def saved(name: str, user: str = Depends(principal)):
        with database.connect() as connection:
            repo = use_scope(connection, name, user)
            return connection.execute("""
                SELECT id, snapshot_id, question, created_at FROM saved_answers
                WHERE repository_id = %s AND principal = %s ORDER BY id DESC LIMIT 50
            """, (repo["id"], user)).fetchall()

    @app.get("/repositories/{name}/saved/{answer_id}", response_model=SavedAnswer)
    def read_saved(name: str, answer_id: int, user: str = Depends(principal)):
        with database.connect() as connection:
            repo = use_scope(connection, name, user)
            try:
                return application.saved_answer(connection, repo["id"], user, answer_id)
            except IndexingError:
                raise HTTPException(404, "Saved answer is unavailable for this account") from None

    @app.get("/repositories/{name}/saved/{answer_id}/evidence/{evidence_id}", response_model=EvidenceResult)
    def saved_evidence(name: str, answer_id: int, evidence_id: str, user: str = Depends(principal)):
        row = read_saved(name, answer_id, user)
        return _evidence(row["result"], evidence_id)

    @app.get("/repositories/{name}/saved/{answer_id}/export")
    def export(name: str, answer_id: int, user: str = Depends(principal)):
        row = read_saved(name, answer_id, user)
        data = SavedAnswer.model_validate(row).model_dump_json(indent=2)
        return Response(data, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="intellirepo-{answer_id}.json"'})

    @app.put("/repositories/{name}/grants/{account}", status_code=204)
    def share(name: str, account: str, grant: Grant, user: str = Depends(principal)):
        if account not in settings.token_hashes or account == user:
            raise HTTPException(422, "Select another configured account")
        with database.connect() as connection:
            repo = use_scope(connection, name, user, manage=True, exclusive=True)
            application.set_grant(connection, repo["id"], account, grant.can_manage)

    @app.delete("/repositories/{name}/grants/{account}", status_code=204)
    def unshare(name: str, account: str, user: str = Depends(principal)):
        if account == user:
            raise HTTPException(422, "A manager cannot revoke their own access")
        with database.connect() as connection:
            repo = use_scope(connection, name, user, manage=True, exclusive=True)
            application.revoke(connection, repo["id"], account)

    @app.delete("/repositories/{name}", status_code=204)
    def remove(name: str, user: str = Depends(principal)):
        with database.connect() as connection:
            candidate = use_scope(connection, name, user, manage=True, cleanup=True)
        with database.connect() as connection:
            connection.execute("SELECT pg_advisory_xact_lock(%s)", (candidate["id"],))
            repo = use_scope(connection, name, user, manage=True, exclusive=True, cleanup=True)
            if repo["id"] != candidate["id"]:
                raise HTTPException(409, "The registration changed during disconnection")
            application.disconnect(connection, repo["id"])

    return app
