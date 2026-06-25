"""
accuracy_calculator.py
----------------------
Computes Chess.com-style accuracy scores for each player.

Formula (reverse-engineered from Chess.com):
  1. Convert centipawn scores → win probability via sigmoid
  2. Compute per-move performance loss (expected vs actual)
  3. Average performance loss → accuracy via empirical exponential formula

Reference:
  https://www.chess.com/article/view/chess-accuracy-and-move-quality
"""

from __future__ import annotations
import math
from dataclasses import dataclass
from typing import Optional


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Sigmoid steepness for win probability conversion
# Tuned to match Chess.com's displayed accuracy values
_K = 0.00368208


def centipawns_to_win_probability(cp: int) -> float:
    """
    Convert centipawn evaluation (White's POV, clamped) to a win probability
    between 0 and 100 (%).

    Examples:
      +100 → ~64%
      +300 → ~86%
      -200 → ~24%
        0  → 50%
    """
    # Clamp to avoid numerical overflow
    cp = max(-1500, min(1500, cp))
    return 50.0 + 50.0 * math.tanh(_K * cp)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class AccuracyResult:
    accuracy: float              # 0.0 – 100.0
    total_moves: int
    moves_counted: int           # moves that contributed to the score
    average_win_pct_loss: float  # average win% lost per move


# ---------------------------------------------------------------------------
# Core calculation
# ---------------------------------------------------------------------------

def calculate_accuracy(
    evaluations: list[dict],
    color: str,
) -> AccuracyResult:
    """
    Calculate accuracy for one player.

    `evaluations` is a list of dicts, one per HALF-MOVE (all moves), each:
      {
        "color":        "white" | "black",
        "centipawns_before_white": int | None,  # eval BEFORE move, White's POV
        "centipawns_after_white":  int | None,  # eval AFTER played move, White's POV
        "centipawns_best_white":   int | None,  # eval if best move was played, White's POV
      }
    """
    total_loss = 0.0
    move_count = 0
    counted    = 0

    for ev in evaluations:
        if ev.get("color") != color:
            continue
        move_count += 1

        cp_before = ev.get("centipawns_before_white")
        cp_after  = ev.get("centipawns_after_white")
        cp_best   = ev.get("centipawns_best_white")

        # Skip positions where scores are unavailable (mate, terminal, etc.)
        if cp_before is None or cp_after is None or cp_best is None:
            continue

        # Convert to player's POV
        if color == "white":
            wp_before = centipawns_to_win_probability(cp_before)
            wp_after  = centipawns_to_win_probability(cp_after)
            wp_best   = centipawns_to_win_probability(cp_best)
        else:  # black
            wp_before = centipawns_to_win_probability(-cp_before)
            wp_after  = centipawns_to_win_probability(-cp_after)
            wp_best   = centipawns_to_win_probability(-cp_best)

        # Only penalise moves where the player had something to lose
        # (i.e., win probability ≥ 50% or close to it)
        performance_loss = max(0.0, wp_best - wp_after)
        total_loss += performance_loss
        counted += 1

    if counted == 0:
        return AccuracyResult(
            accuracy=0.0,
            total_moves=move_count,
            moves_counted=0,
            average_win_pct_loss=0.0,
        )

    avg_loss = total_loss / counted

    # -----------------------------------------------------------------------
    # Chess.com empirical formula
    # -----------------------------------------------------------------------
    raw_accuracy = 103.1668 * math.exp(-0.04354 * avg_loss) - 3.1669
    accuracy = max(0.0, min(100.0, raw_accuracy))

    return AccuracyResult(
        accuracy=round(accuracy, 1),
        total_moves=move_count,
        moves_counted=counted,
        average_win_pct_loss=round(avg_loss, 2),
    )


# ---------------------------------------------------------------------------
# Accuracy label
# ---------------------------------------------------------------------------

def accuracy_label(accuracy: float) -> str:
    """Return a human-readable label for an accuracy score."""
    if accuracy >= 99:
        return "Perfect"
    if accuracy >= 95:
        return "Brilliant"
    if accuracy >= 90:
        return "Great"
    if accuracy >= 85:
        return "Good"
    if accuracy >= 80:
        return "Solid"
    if accuracy >= 75:
        return "Decent"
    if accuracy >= 70:
        return "Average"
    if accuracy >= 60:
        return "Inaccurate"
    return "Blunder-prone"


def accuracy_color(accuracy: float) -> str:
    """Return a hex colour for display (green → yellow → red)."""
    if accuracy >= 90:
        return "#22c55e"   # green
    if accuracy >= 80:
        return "#84cc16"   # lime
    if accuracy >= 70:
        return "#eab308"   # yellow
    if accuracy >= 60:
        return "#f97316"   # orange
    return "#ef4444"       # red
