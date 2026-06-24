"""
pgn_parser.py
-------------
Converts a raw PGN string into structured position data for analysis.

Outputs a ParsedGame object containing:
  - metadata  : dict of PGN header tags
  - positions : list of PositionData (FEN, move played, game phase, etc.)
"""

from __future__ import annotations
import re
import logging
import chess
import chess.pgn
import io
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class PositionData:
    """Represents one position in the game (BEFORE the move is played)."""
    move_index: int          # 0-based index in the game
    move_number: int         # Chess move number (1-based, full moves)
    color: str               # "white" or "black"
    fen_before: str          # FEN before this move
    fen_after: str           # FEN after this move
    move_san: str            # Move in SAN notation (e.g., "Nf3")
    move_uci: str            # Move in UCI notation (e.g., "g1f3")
    game_phase: str          # "opening" | "middlegame" | "endgame"
    piece_count: int         # Total pieces on board (excluding kings)
    clock_time: Optional[str] = None  # Remaining clock time if available


@dataclass
class ParsedGame:
    metadata: dict
    positions: list[PositionData] = field(default_factory=list)
    final_fen: str = ""
    result: str = "*"
    total_moves: int = 0
    opening_name: str = ""
    eco_code: str = ""


# ---------------------------------------------------------------------------
# Game phase detection
# ---------------------------------------------------------------------------

def _count_pieces(board: chess.Board) -> int:
    """Count all pieces on board excluding kings."""
    return bin(int(board.occupied) & ~int(board.kings)).count("1")


def _detect_phase(board: chess.Board, move_index: int) -> str:
    """
    Determine game phase based on move number and material.
    Opening  : moves 0-14 (first 15 half-moves = 7.5 full moves)
    Endgame  : fewer than 8 non-king pieces OR move 80+
    Middlegame: everything in between
    """
    pieces = _count_pieces(board)
    if move_index < 15:
        return "opening"
    if pieces <= 7 or move_index >= 80:
        return "endgame"
    return "middlegame"


# ---------------------------------------------------------------------------
# Clock extraction
# ---------------------------------------------------------------------------

_CLOCK_RE = re.compile(r"\[%clk\s+(\d+:\d+:\d+(?:\.\d+)?)\]")

def _extract_clock(comment: str) -> Optional[str]:
    m = _CLOCK_RE.search(comment or "")
    return m.group(1) if m else None


# ---------------------------------------------------------------------------
# Main parser
# ---------------------------------------------------------------------------

def parse_pgn(pgn_text: str) -> ParsedGame:
    """
    Parse PGN text and return a ParsedGame with all position data.
    Raises ValueError on fundamentally broken PGN.
    """
    pgn_text = pgn_text.strip()
    game = chess.pgn.read_game(io.StringIO(pgn_text))

    if game is None:
        raise ValueError("Could not parse PGN: no game found in text.")

    # -----------------------------------------------------------------------
    # Extract metadata
    # -----------------------------------------------------------------------
    metadata = {tag: game.headers.get(tag, "") for tag in game.headers}

    parsed = ParsedGame(
        metadata=metadata,
        result=metadata.get("Result", "*"),
        opening_name=metadata.get("Opening", "") or metadata.get("ECOUrl", ""),
        eco_code=metadata.get("ECO", ""),
    )

    # -----------------------------------------------------------------------
    # Walk moves and collect positions
    # -----------------------------------------------------------------------
    board = game.board()
    node = game
    move_index = 0

    while node.variations:
        next_node = node.variations[0]   # main line only
        move = next_node.move
        clock = _extract_clock(next_node.comment)

        fen_before = board.fen()
        color = "white" if board.turn == chess.WHITE else "black"
        move_san = board.san(move)
        move_uci = move.uci()
        piece_count = _count_pieces(board)
        phase = _detect_phase(board, move_index)

        board.push(move)
        fen_after = board.fen()

        move_number = (move_index // 2) + 1

        pos = PositionData(
            move_index=move_index,
            move_number=move_number,
            color=color,
            fen_before=fen_before,
            fen_after=fen_after,
            move_san=move_san,
            move_uci=move_uci,
            game_phase=phase,
            piece_count=piece_count,
            clock_time=clock,
        )
        parsed.positions.append(pos)

        node = next_node
        move_index += 1

    parsed.final_fen = board.fen()
    parsed.total_moves = move_index

    logger.info(
        "Parsed game: %d positions, result=%s, opening=%s",
        parsed.total_moves, parsed.result, parsed.eco_code,
    )
    return parsed
