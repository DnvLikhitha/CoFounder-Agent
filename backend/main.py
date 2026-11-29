"""Loopback FastAPI application for the startup plan workflow."""
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
import json
from typing import Annotated, Literal
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
import psycopg
from psycopg_pool import PoolTimeout
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend.config import settings
from backend.database import Runs, database_pool
from backend.export.report import export_run
from backend.graph.workflow import build_graph
from backend.llm.client import ProviderClient
from backend.runs import RunManager
from backend.safe_logging import SafeRequests, configure_safe_logging
from backend.schemas import PricingDecision, RunInput

LOCAL_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]
END_EVENTS = {"run_completed", "run_partially_completed", "run_failed", "run_interrupted", "pricing_review_required"}


def create_app(config=settings, *, provider=None):
    @asynccontextmanager
    async def lifespan(app):
        configure_safe_logging()
        url = config.database_url.get_secret_value()
        if not url:
            raise RuntimeError("Set DATABASE_URL in backend/.env.")
        async with AsyncExitStack() as stack:
            llm = provider
            if llm is None:
                http = await stack.enter_async_context(httpx.AsyncClient())
                llm = ProviderClient(config, http)
                if not llm.configured:
                    raise RuntimeError(
                        "Set OPENROUTER_API_KEY or configure a free project key with GROQ_FREE_PLAN "
                        "or GOOGLE_AI_FREE_PLAN enabled."
                    )
            pool = await stack.enter_async_context(database_pool(url))
            try:
                async with pool.connection() as conn:
                    await conn.execute("SELECT 1 FROM cofounder.runs LIMIT 0")
                    await conn.execute("SELECT 1 FROM cofounder.checkpoint_migrations LIMIT 0")
            except (psycopg.Error, PoolTimeout):
                raise RuntimeError("Database unavailable. Check DATABASE_URL and run python -m backend.database.") from None
            graph = build_graph(llm, AsyncPostgresSaver(pool), config.evaluation_retries)
            manager = RunManager(Runs(pool), graph, config.max_concurrent_runs)
            app.state.runs = manager
            try:
                yield
            finally:
                await manager.shutdown()

    app = FastAPI(title="CoFounder-Agent", lifespan=lifespan)
    app.add_middleware(SafeRequests, private=True)
    app.add_middleware(CORSMiddleware, allow_origins=LOCAL_ORIGINS, allow_methods=["GET", "POST", "DELETE"],
                       allow_headers=["Content-Type", "Idempotency-Key"], expose_headers=["Content-Disposition"])
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @app.middleware("http")
    async def local_origin(request, call_next):
        origin = request.headers.get("origin")
        if origin and origin not in LOCAL_ORIGINS:
            return JSONResponse({"detail": "Use the local frontend origin."}, status_code=403)
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return JSONResponse({"detail": "Check the submitted fields and try again."}, status_code=422)

    @app.exception_handler(PoolTimeout)
    @app.exception_handler(psycopg.Error)
    async def database_error(request, exc):
        return JSONResponse({"detail": "The run database is temporarily unavailable."}, status_code=503)

    @app.get("/health")
    async def health():
        return {"status": "healthy"}

    async def require_run(manager, run_id):
        row = await manager.database.get(run_id)
        if row is None:
            raise HTTPException(404, "Run not found.")
        return row

    def check_capacity(manager):
        if len(manager.active) >= manager.max_runs:
            raise HTTPException(429, "Wait for an active run to finish, then try again.")

    @app.post("/api/v1/runs", status_code=202)
    async def submit(body: RunInput, idempotency_key: Annotated[UUID | None, Header()] = None):
        manager = app.state.runs
        run_id = idempotency_key or uuid4()
        founder = body.model_dump()
        async with manager.lock:
            existing = await manager.database.get(run_id)
            if existing is not None:
                if existing["input"] != founder:
                    raise HTTPException(409, "This submission key belongs to a different input.")
            else:
                check_capacity(manager)
                await manager.database.create(run_id, founder)
                manager.start(run_id, {"founder": founder})
        return {"run_id": run_id}

    @app.get("/api/v1/runs")
    async def history(offset: Annotated[int, Query(ge=0)] = 0):
        manager = app.state.runs
        rows = await manager.database.list(26, offset)
        items = await asyncio.gather(*(manager.summary(row) for row in rows[:25]))
        return {"items": items, "next_offset": offset + 25 if len(rows) > 25 else None}

    @app.get("/api/v1/runs/{run_id}")
    async def snapshot(run_id: UUID):
        manager = app.state.runs
        return await manager.snapshot(await require_run(manager, run_id))

    @app.post("/api/v1/runs/{run_id}/resume", status_code=202)
    async def resume(run_id: UUID, decision: PricingDecision | None = None):
        manager = app.state.runs
        async with manager.lock:
            row = await require_run(manager, run_id)
            if run_id in manager.active:
                raise HTTPException(409, "This run is already active.")
            check_capacity(manager)
            if not await manager.resume(row, decision):
                raise HTTPException(409, "This checkpoint is no longer available for that action.")
        return {"run_id": run_id}

    @app.delete("/api/v1/runs/{run_id}", status_code=204)
    async def delete(run_id: UUID):
        manager = app.state.runs
        async with manager.lock:
            await require_run(manager, run_id)
            if run_id in manager.active:
                raise HTTPException(409, "Wait for the active run before deleting it.")
            await manager.database.delete(run_id)
        return Response(status_code=204)

    @app.get("/api/v1/runs/{run_id}/events")
    async def events(run_id: UUID, request: Request):
        manager = app.state.runs
        await require_run(manager, run_id)
        execution = manager.active.get(run_id)
        if not execution:
            return Response(status_code=204)

        async def stream():
            queue = asyncio.Queue(maxsize=64)
            execution.listeners.add(queue)
            try:
                event_type = "run_resumed" if execution.resumed else "run_started"
                yield f'data: {json.dumps({"type": event_type})}\n\n'
                while not await request.is_disconnected():
                    if execution.task.done() and queue.empty():
                        return
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=10)
                    except TimeoutError:
                        yield ": keepalive\n\n"
                        continue
                    yield f"data: {json.dumps(event)}\n\n"
                    if event["type"] in END_EVENTS:
                        return
            finally:
                execution.listeners.discard(queue)

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.get("/api/v1/runs/{run_id}/exports/{format}")
    async def download(run_id: UUID, format: Literal["markdown", "pdf", "pptx"]):
        manager = app.state.runs
        run = await manager.snapshot(await require_run(manager, run_id))
        if run["status"] not in {"succeeded", "partial"} or not any("content" in step for step in run["steps"]):
            raise HTTPException(409, "This run has no exportable results yet.")
        payload, media_type = await asyncio.to_thread(export_run, run, format)
        extension = "md" if format == "markdown" else format
        return Response(payload, media_type=media_type,
                        headers={"Content-Disposition": f'attachment; filename="run-{run_id}.{extension}"'})

    return app


app = create_app()



if __name__ == "__main__":
    import uvicorn

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8000, access_log=False,
                                          timeout_graceful_shutdown=3))
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(server.serve())
