"""
rating_estimator.py
-------------------
Estimates a player's rating based on their game performance metrics.

Uses a weighted heuristic model combining:
  - Accuracy score          (40%)
  - Blunder/mistake rate    (30%)
  - Tactical awareness      (20%)
  - Positional factors      (10%)

Returns an estimated rating with a confidence interval.
"""

from __future__ import annotations
import math
from dataclasses import dataclass
from typing import Optional


@dataclass
class RatingEstimate:
    estimated: int
    low: int                    # Lower bound of confidence interval
    high: int                   # Upper bound
    performance_rating: int     # Performance rating for THIS game only
    label: str                  # "Club Player", "Advanced Amateur", etc.
    explanation: str


# ---------------------------------------------------------------------------
# Rating → label mapping
# ---------------------------------------------------------------------------

def _rating_label(rating: int) -> str:
    if rating >= 2500:  return "Grandmaster level"
    if rating >= 2300:  return "International Master level"
    if rating >= 2000:  return "Master level"
    if rating >= 1800:  return "Expert / Candidate Master"
    if rating >= 1600:  return "Advanced Club Player"
    if rating >= 1400:  return "Intermediate Club Player"
    if rating >= 1200:  return "Casual Club Player"
    if rating >= 1000:  return "Beginner"
    return "Very Beginner"


# ---------------------------------------------------------------------------
# Sub-component estimators
# ---------------------------------------------------------------------------

def _accuracy_to_rating(accuracy: float) -> int:
    """Map accuracy score to approximate Elo."""
    # Exponential scaling model that mimics real world ELO to Accuracy better
    # At high ELO, slight increases in accuracy are exponentially harder
    if accuracy <= 0:
        return 100
    if accuracy >= 100:
        return 3200

    # Base Elo based on an exponential curve tuned to fit typical distribution
    # ~50% -> ~500, ~80% -> ~1400, ~95% -> ~2200, 99% -> ~2800
    elo = 200 * math.exp(accuracy / 36.0)

    # Cap and floor
    return int(max(100, min(3200, elo)))


def _blunder_rate_to_rating(blunders: int, total_moves: int) -> int:
    if total_moves == 0:
        return 800
    rate = blunders / total_moves
    # Using continuous logic instead of stepped brackets
    # 0 blunders across many moves suggests high ELO
    if rate == 0:
        return min(3200, 2000 + (total_moves * 10))

    # 10% blunder rate is around 800 ELO, 1% is around 2200 ELO
    elo = 2200 - (rate * 14000)
    return int(max(100, elo))


def _mistake_rate_adjustment(mistakes: int, total_moves: int) -> int:
    if total_moves == 0:
        return 0
    rate = mistakes / total_moves
    if rate == 0:       return 150
    if rate < 0.05:     return 80
    if rate < 0.10:     return 30
    if rate < 0.15:     return 0
    return -50


def _tactical_awareness_to_rating(
    found_tactics: int, total_tactics: int
) -> int:
    if total_tactics == 0:
        return 1400  # neutral if no tactics
    ratio = found_tactics / total_tactics
    if ratio >= 0.9:    return 1900
    if ratio >= 0.7:    return 1700
    if ratio >= 0.5:    return 1500
    if ratio >= 0.3:    return 1300
    return 1100


# ---------------------------------------------------------------------------
# Main estimator
# ---------------------------------------------------------------------------

def estimate_rating(
    accuracy: float,
    blunders: int,
    mistakes: int,
    inaccuracies: int,
    total_player_moves: int,
    average_centipawn_loss: float,
    endgame_accuracy: Optional[float] = None,
    opening_book_moves: int = 0,
    opening_total_moves: int = 0,
    found_tactics: int = 0,
    total_tactics: int = 0,
) -> RatingEstimate:
    """
    Estimate Elo rating from game performance statistics.
    """
    # -----------------------------------------------------------------------
    # Component ratings
    # -----------------------------------------------------------------------
    r_accuracy  = _accuracy_to_rating(accuracy)
    r_blunders  = _blunder_rate_to_rating(blunders, total_player_moves)
    r_tactics   = _tactical_awareness_to_rating(found_tactics, total_tactics)

    # Weighted blend
    estimated = (
        r_accuracy  * 0.40 +
        r_blunders  * 0.30 +
        r_tactics   * 0.20 +
        _mistake_rate_adjustment(mistakes, total_player_moves) +
        1200 * 0.10   # positional base (simplified)
    )

    # -----------------------------------------------------------------------
    # Adjustments
    # -----------------------------------------------------------------------
    # Strong endgame → bonus
    if endgame_accuracy is not None and endgame_accuracy > 90:
        estimated += 80

    # Opening knowledge → small bonus/penalty
    if opening_total_moves > 0:
        book_ratio = opening_book_moves / opening_total_moves
        if book_ratio > 0.7:
            estimated += 40
        elif book_ratio < 0.3:
            estimated -= 30

    # -----------------------------------------------------------------------
    # Performance rating for this specific game
    # -----------------------------------------------------------------------
    # Based on average centipawn loss (lower is better)
    # Inspired by FIDE performance rating concept
    perf_rating = max(400, min(3000, int(estimated - average_centipawn_loss * 8)))

    estimated = int(max(400, min(2800, estimated)))

    # -----------------------------------------------------------------------
    # Confidence interval
    # -----------------------------------------------------------------------
    # Smaller interval for more moves (more data → more confident)
    confidence = max(50, int(250 - total_player_moves * 2.5))
    confidence = min(confidence, 200)

    # -----------------------------------------------------------------------
    # Explanation text
    # -----------------------------------------------------------------------
    explanation = _build_explanation(
        estimated, accuracy, blunders, mistakes,
        average_centipawn_loss, total_player_moves
    )

    return RatingEstimate(
        estimated=estimated,
        low=max(400, estimated - confidence),
        high=min(2800, estimated + confidence),
        performance_rating=perf_rating,
        label=_rating_label(estimated),
        explanation=explanation,
    )


def _build_explanation(
    rating: int,
    accuracy: float,
    blunders: int,
    mistakes: int,
    avg_cp_loss: float,
    total_moves: int,
) -> str:
    parts = []

    # Accuracy comment
    if accuracy >= 90:
        parts.append(f"Excellent accuracy of {accuracy:.1f}% shows strong positional understanding.")
    elif accuracy >= 80:
        parts.append(f"Good accuracy of {accuracy:.1f}% with mostly solid moves.")
    elif accuracy >= 70:
        parts.append(f"Average accuracy of {accuracy:.1f}% — room for improvement in move selection.")
    else:
        parts.append(f"Low accuracy of {accuracy:.1f}% — focus on avoiding hasty moves.")

    # Blunder comment
    if blunders == 0:
        parts.append("No blunders — excellent tactical awareness!")
    elif blunders == 1:
        parts.append("One blunder affected the result.")
    else:
        parts.append(f"{blunders} blunders significantly hurt the evaluation.")

    # CP loss comment
    if avg_cp_loss < 20:
        parts.append(f"Average centipawn loss of {avg_cp_loss:.0f} is near-perfect.")
    elif avg_cp_loss < 50:
        parts.append(f"Average centipawn loss of {avg_cp_loss:.0f} is very good.")
    else:
        parts.append(f"Average centipawn loss of {avg_cp_loss:.0f} — try to calculate deeper before moving.")

    return " ".join(parts)
