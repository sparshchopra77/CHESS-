"""
main.py
-------
FastAPI application for ChessAnalyzer Pro.

Endpoints:
  POST /api/analyze          – Submit a game URL or PGN for analysis
  GET  /api/status/{id}      – SSE stream of analysis progress
  GET  /api/analysis/{id}    – Retrieve completed analysis JSON
  GET  /                     – Serve the frontend SPA

Architecture:
  - In-memory job store (dict) — no Redis/DB required for MVP
  - Background asyncio task per analysis
  - Server-Sent Events for real-time progress updates
"""

from __future__ import annotations
import asyncio
import json
import logging
import os
import sys
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# ── local imports ──────────────────────────────────────────────────────────
sys.path.insert(0, str(Path(__file__).parent))
from chess_fetcher import fetch_pgn_from_url, validate_pgn
from analysis_pipeline import run_analysis

# ── logging ────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("main")

# ── In-memory job store ────────────────────────────────────────────────────
# job_store[analysis_id] = {
#   "status": "queued" | "analyzing" | "completed" | "error",
#   "progress": 0-100,
#   "message": str,
#   "result": dict | None,
#   "error": str | None,
#   "created_at": float,
# }
job_store: dict[str, dict] = {}
RESULT_TTL = 3600   # Keep results for 1 hour


# ── Background cleanup task ────────────────────────────────────────────────

async def _cleanup_old_jobs():
    """Remove jobs older than RESULT_TTL to prevent memory leak."""
    while True:
        await asyncio.sleep(300)   # check every 5 minutes
        now = time.time()
        expired = [
            jid for jid, job in job_store.items()
            if now - job.get("created_at", now) > RESULT_TTL
        ]
        for jid in expired:
            del job_store[jid]
        if expired:
            logger.info("Cleaned up %d expired jobs.", len(expired))


@asynccontextmanager
async def lifespan(app: FastAPI):
    asyncio.create_task(_cleanup_old_jobs())
    yield


# ── FastAPI app ────────────────────────────────────────────────────────────

app = FastAPI(
    title="ChessAnalyzer Pro",
    description="Free professional chess game analysis — powered by Stockfish.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)

# ── Serve frontend static files ────────────────────────────────────────────
FRONTEND_DIR = Path(__file__).parent.parent / "frontend"

if FRONTEND_DIR.exists():
    # Serve CSS/JS/assets under /static
    app.mount(
        "/static",
        StaticFiles(directory=str(FRONTEND_DIR)),
        name="static",
    )


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def serve_frontend():
    index = FRONTEND_DIR / "index.html"
    if index.exists():
        return HTMLResponse(content=index.read_text(encoding="utf-8"))
    return HTMLResponse("<h1>ChessAnalyzer Pro — Frontend not found</h1>")


# ── Request/Response models ────────────────────────────────────────────────

class AnalyzeRequest(BaseModel):
    url: Optional[str] = None
    pgn: Optional[str] = None


class AnalyzeResponse(BaseModel):
    analysis_id: str
    status: str
    estimated_seconds: int


# ── Helper: run analysis in background ────────────────────────────────────

async def _run_analysis_task(analysis_id: str, pgn: str):
    job = job_store[analysis_id]
    job["status"] = "analyzing"

    def progress_cb(current: int, total: int, message: str):
        job["progress"] = current
        job["message"]  = message

    try:
        result = await run_analysis(pgn, progress_cb=progress_cb)
        job["status"]   = "completed"
        job["result"]   = result
        job["progress"] = 100
        job["message"]  = "Analysis complete!"
    except Exception as exc:
        logger.exception("Analysis failed for %s", analysis_id)
        job["status"]   = "error"
        job["error"]    = str(exc)
        job["progress"] = 0


# ── Endpoints ──────────────────────────────────────────────────────────────

@app.post("/api/analyze", response_model=AnalyzeResponse)
async def submit_analysis(req: AnalyzeRequest):
    """
    Accept a Chess.com game URL or raw PGN string.
    Returns an analysis_id to poll for results.
    """
    # Validate input
    if not req.url and not req.pgn:
        raise HTTPException(400, "Provide either a Chess.com URL or a PGN string.")

    # Fetch / validate PGN
    try:
        if req.url:
            pgn = fetch_pgn_from_url(req.url)
        else:
            pgn = validate_pgn(req.pgn)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except RuntimeError as exc:
        raise HTTPException(422, str(exc))

    # Create job
    analysis_id = str(uuid.uuid4())
    job_store[analysis_id] = {
        "status":     "queued",
        "progress":   0,
        "message":    "Job queued…",
        "result":     None,
        "error":      None,
        "created_at": time.time(),
    }

    # Launch background task
    asyncio.create_task(_run_analysis_task(analysis_id, pgn))

    return AnalyzeResponse(
        analysis_id=analysis_id,
        status="queued",
        estimated_seconds=45,
    )


@app.get("/api/status/{analysis_id}")
async def stream_status(analysis_id: str, request: Request):
    """
    Server-Sent Events stream for real-time progress updates.
    The frontend connects here and receives JSON progress events.
    """
    if analysis_id not in job_store:
        raise HTTPException(404, "Analysis not found.")

    async def event_generator():
        last_progress = -1
        while True:
            if await request.is_disconnected():
                break

            job = job_store.get(analysis_id)
            if job is None:
                yield _sse("error", {"message": "Job expired."})
                break

            status   = job["status"]
            progress = job["progress"]
            message  = job["message"]

            if progress != last_progress or status in ("completed", "error"):
                payload = {
                    "status":   status,
                    "progress": progress,
                    "message":  message,
                }
                if status == "error":
                    payload["error"] = job.get("error", "Unknown error")
                yield _sse("progress", payload)
                last_progress = progress

            if status in ("completed", "error"):
                break

            await asyncio.sleep(0.5)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control":    "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/analysis/{analysis_id}")
async def get_analysis(analysis_id: str):
    """Return the completed analysis JSON."""
    job = job_store.get(analysis_id)
    if job is None:
        raise HTTPException(404, "Analysis not found or expired.")

    if job["status"] == "error":
        raise HTTPException(500, job.get("error", "Analysis failed."))

    if job["status"] != "completed":
        raise HTTPException(202, "Analysis still in progress.")

    return JSONResponse(job["result"])


@app.get("/api/health")
async def health():
    return {"status": "ok", "jobs": len(job_store)}


# ── SSE helper ─────────────────────────────────────────────────────────────

def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


# ── Entry point ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
        log_level="info",
    )
