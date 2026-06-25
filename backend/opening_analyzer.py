"""
opening_analyzer.py
-------------------
Identifies opening names, ECO codes, and statistics for positions.
Uses the Lichess Masters Opening Explorer API (free, no auth needed).
Uses httpx for async HTTP (compatible with Python 3.14).
"""

from __future__ import annotations
import logging
import asyncio
import httpx
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)

LICHESS_API = "https://explorer.lichess.ovh/masters"
TIMEOUT = 6.0


@dataclass
class OpeningInfo:
    name: str
    eco: str
    white_wins_pct: float
    draws_pct: float
    black_wins_pct: float
    total_games: int
    popular_moves: list[str] = field(default_factory=list)


@dataclass
class OpeningAnalysis:
    book_moves: int
    deviation_move_index: int
    opening_info: Optional[OpeningInfo] = None
    positions: list[Optional[OpeningInfo]] = field(default_factory=list)


_cache: dict[str, Optional[OpeningInfo]] = {}


async def _fetch_lichess_opening(
    client: httpx.AsyncClient,
    fen: str,
) -> Optional[OpeningInfo]:
    if fen in _cache:
        return _cache[fen]
    try:
        resp = await client.get(
            LICHESS_API,
            params={"fen": fen, "topGames": 0, "recentGames": 0},
            timeout=TIMEOUT,
        )
        if resp.status_code != 200:
            _cache[fen] = None
            return None
        data = resp.json()
        total = data.get("white", 0) + data.get("draws", 0) + data.get("black", 0)
        if total == 0:
            _cache[fen] = None
            return None
        white_pct = round(data.get("white", 0) / total * 100, 1)
        draw_pct  = round(data.get("draws", 0) / total * 100, 1)
        black_pct = round(data.get("black", 0) / total * 100, 1)
        popular_moves = [m["san"] for m in data.get("moves", [])[:4]]
        opening_name = ""
        opening_eco  = ""
        if data.get("opening"):
            opening_name = data["opening"].get("name", "")
            opening_eco  = data["opening"].get("eco", "")
        info = OpeningInfo(
            name=opening_name, eco=opening_eco,
            white_wins_pct=white_pct, draws_pct=draw_pct, black_wins_pct=black_pct,
            total_games=total, popular_moves=popular_moves,
        )
        _cache[fen] = info
        return info
    except Exception as exc:
        logger.debug("Lichess API error: %s", exc)
        _cache[fen] = None
        return None


async def analyze_opening(
    positions: list,
    pgn_eco: str = "",
    pgn_opening: str = "",
) -> OpeningAnalysis:
    result = OpeningAnalysis(book_moves=0, deviation_move_index=0)
    opening_positions = [p for p in positions if p.game_phase == "opening"][:25]
    if not opening_positions:
        return result

    async with httpx.AsyncClient() as client:
        tasks = [_fetch_lichess_opening(client, pos.fen_before) for pos in opening_positions]
        opening_infos = await asyncio.gather(*tasks, return_exceptions=True)

    cleaned: list[Optional[OpeningInfo]] = [
        None if isinstance(x, Exception) else x for x in opening_infos
    ]
    result.positions = cleaned

    last_book_idx = -1
    last_opening_info: Optional[OpeningInfo] = None
    for i, info in enumerate(cleaned):
        if info is not None and info.total_games >= 5:
            last_book_idx = i
            if info.name:
                last_opening_info = info

    result.book_moves = last_book_idx + 1 if last_book_idx >= 0 else 0
    result.deviation_move_index = last_book_idx + 1

    if last_opening_info and last_opening_info.name:
        result.opening_info = last_opening_info
    elif pgn_opening or pgn_eco:
        result.opening_info = OpeningInfo(
            name=pgn_opening, eco=pgn_eco,
            white_wins_pct=0, draws_pct=0, black_wins_pct=0, total_games=0,
        )

    logger.info("Opening: %d book moves, %s",
        result.book_moves,
        result.opening_info.name if result.opening_info else "Unknown")
    return result
