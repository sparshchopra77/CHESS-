"""
engine_manager.py
-----------------
Manages Stockfish analysis using synchronous chess.engine.SimpleEngine
run inside a ThreadPoolExecutor (works on Python 3.14 Windows where
asyncio.subprocess is not supported).

Per-phase depths: opening=18, middlegame=22, endgame=26
MultiPV=3 for alternatives.
In-memory FEN cache to skip repeated positions.
"""

from __future__ import annotations
import os
import asyncio
import logging
import chess
import chess.engine
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)

DEPTH_BY_PHASE = {
    "opening":     18,
    "middlegame":  20,   # reduced slightly for speed
    "endgame":     24,
}
MULTI_PV = 3
HASH_MB  = 128
THREADS  = 2
MOVE_TIME = 2.0   # seconds per move max


@dataclass
class AlternativeMove:
    move_san: str
    move_uci: str
    centipawns: Optional[int]
    mate_in: Optional[int]


@dataclass
class PositionEval:
    fen: str
    best_move_san: str
    best_move_uci: str
    centipawns: Optional[int]
    mate_in: Optional[int]
    depth_reached: int
    pv_san: list[str] = field(default_factory=list)
    alternatives: list[AlternativeMove] = field(default_factory=list)
    from_cache: bool = False


# ---------------------------------------------------------------------------
# Stockfish discovery
# ---------------------------------------------------------------------------

def _find_stockfish() -> str:
    env_path = os.environ.get("STOCKFISH_PATH", "")
    if env_path and os.path.isfile(env_path):
        return env_path

    env_file = os.path.join(os.path.dirname(__file__), ".env")
    if os.path.isfile(env_file):
        with open(env_file) as f:
            for line in f:
                line = line.strip()
                if line.startswith("STOCKFISH_PATH="):
                    p = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if os.path.isfile(p):
                        return p

    candidates = [
        r"F:\Extras\Chess.com\stockfish\stockfish-windows-x86-64-avx2.exe",
        "stockfish",
        r"C:\Program Files\stockfish\stockfish.exe",
        r"C:\stockfish\stockfish.exe",
    ]
    import shutil
    for c in candidates:
        found = shutil.which(c)
        if found:
            return found
        if os.path.isfile(c):
            return c

    raise FileNotFoundError(
        "Stockfish not found. Set STOCKFISH_PATH in backend/.env\n"
        "Download: https://stockfishchess.org/download/"
    )


# ---------------------------------------------------------------------------
# Synchronous analysis (run in thread pool)
# ---------------------------------------------------------------------------

_position_cache: dict[str, PositionEval] = {}
_executor = ThreadPoolExecutor(max_workers=1)


def _analyse_sync(fen: str, phase: str) -> PositionEval:
    """Run synchronous Stockfish analysis. Called in a thread.

    IMPORTANT: chess.engine.SimpleEngine.popen_uci() calls asyncio.run()
    internally. On Python 3.14 Windows this fails when called from a thread
    that is part of the main asyncio event loop.
    Fix: create a fresh event loop for this thread before calling popen_uci.
    """
    cache_key = f"{fen}|{phase}"
    if cache_key in _position_cache:
        r = _position_cache[cache_key]
        r.from_cache = True
        return r

    sf_path = _find_stockfish()
    depth = DEPTH_BY_PHASE.get(phase, 20)
    board = chess.Board(fen)

    if board.is_game_over():
        ev = PositionEval(
            fen=fen, best_move_san="(game over)", best_move_uci="(none)",
            centipawns=None, mate_in=0 if board.is_checkmate() else None,
            depth_reached=0,
        )
        _position_cache[cache_key] = ev
        return ev

    # Create a fresh event loop for this thread to avoid conflicts with the
    # main asyncio loop (required on Python 3.14 Windows).
    import asyncio as _asyncio
    new_loop = _asyncio.new_event_loop()
    _asyncio.set_event_loop(new_loop)
    try:
        with chess.engine.SimpleEngine.popen_uci(sf_path) as engine:
            engine.configure({"Hash": HASH_MB, "Threads": THREADS})
            limit = chess.engine.Limit(depth=depth, time=MOVE_TIME)
            results = engine.analyse(board, limit, multipv=MULTI_PV)
    finally:
        new_loop.close()
        _asyncio.set_event_loop(None)

    alternatives: list[AlternativeMove] = []
    primary: Optional[PositionEval] = None

    for i, info in enumerate(results):
        score = info.get("score")
        pv    = info.get("pv", [])
        d     = info.get("depth", 0)
        if not pv:
            continue
        best_move = pv[0]
        best_san  = board.san(best_move)
        cp = mate = None
        if score:
            sc = score.white()
            if sc.is_mate():
                mate = sc.mate()
            else:
                cp = sc.score()
        pv_san = []
        tmp = board.copy()
        for mv in pv[:8]:
            try:
                pv_san.append(tmp.san(mv)); tmp.push(mv)
            except Exception:
                break

        if i == 0:
            primary = PositionEval(
                fen=fen, best_move_san=best_san, best_move_uci=best_move.uci(),
                centipawns=cp, mate_in=mate, depth_reached=d, pv_san=pv_san,
            )
        else:
            alternatives.append(AlternativeMove(
                move_san=best_san, move_uci=best_move.uci(),
                centipawns=cp, mate_in=mate,
            ))

    if primary is None:
        primary = PositionEval(
            fen=fen, best_move_san="?", best_move_uci="?",
            centipawns=0, mate_in=None, depth_reached=0,
        )

    primary.alternatives = alternatives
    _position_cache[cache_key] = primary
    return primary


# ---------------------------------------------------------------------------
# Async wrapper
# ---------------------------------------------------------------------------

async def analyse_position_async(fen: str, phase: str) -> PositionEval:
    """Run sync Stockfish in a thread so it doesn't block the event loop."""
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(_executor, _analyse_sync, fen, phase)


# ---------------------------------------------------------------------------
# EngineManager (kept for API compatibility with analysis_pipeline.py)
# ---------------------------------------------------------------------------

class EngineManager:
    """
    Context manager shim — now uses thread-based sync engine per position.
    The engine is started fresh for each position (SimpleEngine) to avoid
    asyncio.subprocess issues on Python 3.14 Windows.
    """

    def __init__(self):
        self._cache: dict[str, PositionEval] = _position_cache  # shared

    async def __aenter__(self):
        sf = _find_stockfish()
        logger.info("Stockfish found at: %s", sf)
        return self

    async def __aexit__(self, *args):
        pass

    async def analyze_position(
        self, fen: str, phase: str = "middlegame", played_uci: Optional[str] = None
    ) -> PositionEval:
        return await analyse_position_async(fen, phase)
