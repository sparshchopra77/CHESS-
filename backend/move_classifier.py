"""
move_classifier.py
------------------
Classifies the quality of each move played in a game.

Categories (mirroring Chess.com):
  !! Brilliant   - Sacrificial move non-obvious at shallow depth but best at deep depth
  !  Best        - Engine's top choice
  !  Excellent   - Very close to best in a complex position
     Good        - Minor loss (≤50 cp) but not special
  ?! Inaccuracy  - 50-100 cp loss
  ?  Mistake     - 100-200 cp loss
  ?? Blunder     - >200 cp loss

Also detects:
  - Book moves  (in the opening phase with no deviation yet)
  - Forced moves (only one legal move)
"""

from __future__ import annotations
import chess
import logging
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Classification thresholds (centipawns)
# ---------------------------------------------------------------------------

THRESHOLDS = {
    "brilliant":   0,      # special logic
    "best":        10,     # cp_loss <= 10
    "excellent":   30,     # cp_loss <= 30 (needs complexity)
    "good":        50,
    "inaccuracy":  100,
    "mistake":     200,
    # > 200 → blunder
}

# When the position is already losing, be more forgiving
LOSING_POSITION_THRESHOLD = -200   # cp (from player's perspective)
LOSING_FORGIVENESS_FACTOR = 1.5   # multiply thresholds


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class MoveClassification:
    classification: str             # "brilliant" | "best" | "excellent" | "good" |
                                    # "inaccuracy" | "mistake" | "blunder" | "book" | "forced"
    symbol: str                     # "!!" | "!" | "" | "?!" | "?" | "??"
    centipawn_loss: int             # ≥ 0
    annotation: str                 # Human-readable explanation
    best_move_san: str
    played_move_san: str
    eval_before: Optional[int]      # cp from player's perspective before move
    eval_after: Optional[int]       # cp from player's perspective after move
    eval_best: Optional[int]        # cp if best move was played


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _score_from_player_pov(cp_white: Optional[int], color: str) -> Optional[int]:
    """Convert a centipawn score (White's POV) to the current player's POV."""
    if cp_white is None:
        return None
    return cp_white if color == "white" else -cp_white


def _count_legal_moves(fen: str) -> int:
    board = chess.Board(fen)
    return board.legal_moves.count()


def _is_position_complex(fen: str, alternatives: list) -> bool:
    """
    A position is 'complex' if there are ≥4 reasonable moves (alternatives given)
    OR many legal moves.
    """
    return len(alternatives) >= 2 or _count_legal_moves(fen) >= 10


# ---------------------------------------------------------------------------
# Main classification logic
# ---------------------------------------------------------------------------

def classify_move(
    played_san: str,
    played_uci: str,
    best_san: str,
    best_uci: str,
    eval_before_white: Optional[int],   # centipawns, White's POV, BEFORE move
    eval_after_white: Optional[int],    # centipawns, White's POV, AFTER played move
    eval_best_white: Optional[int],     # centipawns, White's POV, if best move played
    color: str,                         # "white" | "black"
    game_phase: str,
    fen_before: str,
    alternatives: list,
    is_book_move: bool = False,
) -> MoveClassification:
    """
    Classify a single move.

    Args:
        eval_before_white / eval_after_white / eval_best_white:
            All in centipawns from WHITE's perspective.
            Positive = White is winning.
    """

    # -----------------------------------------------------------------------
    # Convert to player's perspective
    # -----------------------------------------------------------------------
    ev_before = _score_from_player_pov(eval_before_white, color)
    ev_after  = _score_from_player_pov(eval_after_white,  color)
    ev_best   = _score_from_player_pov(eval_best_white,   color)

    # -----------------------------------------------------------------------
    # Book moves (opening theory — no engine input needed)
    # -----------------------------------------------------------------------
    if is_book_move:
        return MoveClassification(
            classification="book",
            symbol="",
            centipawn_loss=0,
            annotation="Theoretical opening move.",
            best_move_san=played_san,
            played_move_san=played_san,
            eval_before=ev_before,
            eval_after=ev_after,
            eval_best=ev_best,
        )

    # -----------------------------------------------------------------------
    # Forced moves (only one legal move)
    # -----------------------------------------------------------------------
    legal_count = _count_legal_moves(fen_before)
    if legal_count == 1:
        return MoveClassification(
            classification="forced",
            symbol="",
            centipawn_loss=0,
            annotation="The only legal move.",
            best_move_san=best_san,
            played_move_san=played_san,
            eval_before=ev_before,
            eval_after=ev_after,
            eval_best=ev_best,
        )

    # -----------------------------------------------------------------------
    # Handle None scores (terminal positions, engine hiccups)
    # -----------------------------------------------------------------------
    if ev_best is None or ev_after is None:
        return MoveClassification(
            classification="good",
            symbol="",
            centipawn_loss=0,
            annotation="",
            best_move_san=best_san,
            played_move_san=played_san,
            eval_before=ev_before,
            eval_after=ev_after,
            eval_best=ev_best,
        )

    # -----------------------------------------------------------------------
    # Centipawn loss
    # -----------------------------------------------------------------------
    cp_loss = max(0, ev_best - ev_after)

    # Adjust thresholds for already-losing positions
    forgiveness = 1.0
    if ev_before is not None and ev_before < LOSING_POSITION_THRESHOLD:
        forgiveness = LOSING_FORGIVENESS_FACTOR

    def t(name: str) -> float:
        return THRESHOLDS.get(name, 999) * forgiveness

    is_complex = _is_position_complex(fen_before, alternatives)

    # -----------------------------------------------------------------------
    # Classification
    # -----------------------------------------------------------------------
    played_is_best = (played_uci == best_uci) or (played_san == best_san)

    if played_is_best or cp_loss <= t("best"):
        # Even if not strictly the same move, if cp_loss is negligible → Best
        classification = "best"
        symbol = "!"
        annotation = _best_annotation(played_san, ev_before)

    elif cp_loss <= t("excellent") and is_complex:
        classification = "excellent"
        symbol = "!"
        annotation = (
            f"The coach says: Excellent move in a complex position. "
            f"The engine slightly prefers {best_san}, but this is also very strong."
        )

    elif cp_loss <= t("good"):
        classification = "good"
        symbol = ""
        annotation = _good_annotation(best_san, cp_loss)

    elif cp_loss <= t("inaccuracy"):
        classification = "inaccuracy"
        symbol = "?!"
        annotation = (
            f"The coach says: A slight inaccuracy. Better was {best_san}, "
            f"keeping {_cp_to_desc(ev_best)} advantage."
        )

    elif cp_loss <= t("mistake"):
        classification = "mistake"
        symbol = "?"
        annotation = (
            f"The coach says: A mistake that gives away {_cp_to_material_desc(cp_loss)}. "
            f"The correct move was {best_san}."
        )

    else:
        classification = "blunder"
        symbol = "??"
        annotation = (
            f"A serious blunder! This gives away {_cp_to_material_desc(cp_loss)}. "
            f"After {best_san}, the position would have been "
            f"{_cp_to_desc(ev_best)} instead."
        )

    return MoveClassification(
        classification=classification,
        symbol=symbol,
        centipawn_loss=cp_loss,
        annotation=annotation,
        best_move_san=best_san,
        played_move_san=played_san,
        eval_before=ev_before,
        eval_after=ev_after,
        eval_best=ev_best,
    )


# ---------------------------------------------------------------------------
# Brilliant move detection (called separately, post-analysis)
# ---------------------------------------------------------------------------

def check_brilliant(
    played_uci: str,
    played_san: str,
    fen_before: str,
    eval_shallow_alts: list,    # list of (uci, cp) from shallow analysis
    eval_deep_best_uci: str,    # best move from deep analysis
    eval_deep_cp: Optional[int],# deep eval if played
    color: str,
) -> Optional[str]:
    """
    Returns a brilliancy annotation string if the move is brilliant, else None.

    Criteria:
      1. Move involves a material sacrifice (negative material balance change)
      2. Move was NOT in top-3 at shallow depth
      3. Move IS the best at deep depth
      4. Deep eval shows concrete winning advantage (> +150 cp)
    """
    # Criterion 3: best at deep depth
    if played_uci != eval_deep_best_uci:
        return None

    # Criterion 4: concrete advantage
    ev = eval_deep_cp
    if ev is None:
        return None
    player_ev = ev if color == "white" else -ev
    if player_ev < 150:
        return None

    # Criterion 2: NOT in top-3 at shallow depth
    shallow_top_ucis = [uci for uci, _ in eval_shallow_alts[:3]]
    if played_uci in shallow_top_ucis:
        return None

    # Criterion 1: sacrifice
    board = chess.Board(fen_before)
    move = chess.Move.from_uci(played_uci)
    if not board.is_capture(move) and not _is_sacrifice(board, move):
        return None

    return (
        f"Brilliant sacrifice! {played_san} was not an obvious move, "
        f"but leads to a decisive advantage of +{player_ev/100:.1f} pawns after deep analysis."
    )


def _is_sacrifice(board: chess.Board, move: chess.Move) -> bool:
    """Rough sacrifice check: moving piece to attacked square without capturing."""
    to_sq = move.to_square
    board_after = board.copy()
    board_after.push(move)
    # Is the destination square attacked by the opponent?
    opponent = not board.turn
    return board_after.is_attacked_by(opponent, to_sq)


# ---------------------------------------------------------------------------
# Annotation helpers
# ---------------------------------------------------------------------------

def _cp_to_desc(cp: Optional[int]) -> str:
    if cp is None:
        return "a theoretical"
    if cp > 300:
        return "a winning"
    if cp > 100:
        return "a comfortable"
    if cp > 30:
        return "a slight"
    if cp >= -30:
        return "an equal"
    return "a difficult"


def _cp_to_material_desc(cp_loss: int) -> str:
    if cp_loss >= 900:
        return "a queen's worth of material"
    if cp_loss >= 500:
        return "a rook's worth of material"
    if cp_loss >= 300:
        return "a minor piece"
    if cp_loss >= 100:
        return "a pawn"
    return "some positional value"


def _best_annotation(move_san: str, ev_before: Optional[int]) -> str:
    if ev_before is None:
        return f"The coach says: {move_san} — the best move! You found the sharpest continuation."
    if ev_before > 200:
        return f"The coach says: The best move, pressing the advantage. Keep up the pressure!"
    if ev_before < -200:
        return f"The coach says: The best defensive move in a tough position. You are holding on nicely."
    return f"The coach says: The best move in this position! Perfect calculation."


def _good_annotation(best_san: str, cp_loss: int) -> str:
    if cp_loss <= 15:
        return f"The coach says: A solid move. {best_san} is marginally stronger, but this keeps a balanced game."
    return f"The coach says: A good move, though {best_san} would have been slightly more precise."
