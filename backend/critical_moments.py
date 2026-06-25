"""
critical_moments.py
-------------------
Detects game-turning moments, tactical opportunities, and remarkable plays.

Critical moment types:
  - "missed_win"        : Player had a winning move but didn't play it
  - "blunder"           : Player made a blunder (>200 cp loss)
  - "turning_point"     : Evaluation swung ≥150 cp in one move
  - "brilliant"         : Brilliant sacrifice found
  - "only_move"         : Only move that held the position
  - "endgame_entry"     : Transition into winning endgame
"""

from __future__ import annotations
from dataclasses import dataclass
from typing import Optional


@dataclass
class CriticalMoment:
    move_index: int          # Half-move index (0-based)
    move_number: int         # Full move number
    color: str               # "white" | "black"
    move_san: str            # Move actually played
    best_san: str            # Best move available
    moment_type: str         # See module docstring
    title: str               # Short title for display
    description: str         # Detailed explanation
    eval_before: Optional[int]  # centipawns (player's POV) before move
    eval_after: Optional[int]   # centipawns after move played
    eval_best: Optional[int]    # centipawns after best move
    swing: int               # Absolute evaluation swing


# ---------------------------------------------------------------------------
# Detection logic
# ---------------------------------------------------------------------------

def detect_critical_moments(
    move_data: list[dict],
) -> list[CriticalMoment]:
    """
    Detect all critical moments in a game.

    `move_data` is a list of dicts (one per half-move) with keys:
      move_index, move_number, color, move_san, best_san,
      classification, centipawn_loss,
      eval_before (player POV), eval_after (player POV), eval_best (player POV),
      annotation
    """
    moments: list[CriticalMoment] = []

    prev_white_ev: Optional[int] = None  # White's eval before prev full move
    prev_black_ev: Optional[int] = None

    for i, md in enumerate(move_data):
        color       = md.get("color", "white")
        ev_before   = md.get("eval_before")
        ev_after    = md.get("eval_after")
        ev_best     = md.get("eval_best")
        cp_loss     = md.get("centipawn_loss", 0)
        cls         = md.get("classification", "good")
        move_san    = md.get("move_san", "?")
        best_san    = md.get("best_san", "?")
        move_num    = md.get("move_number", i // 2 + 1)

        # ----------------------------------------------------------------
        # 1. Evaluation swing ≥ 150 cp (any direction)
        # ----------------------------------------------------------------
        if ev_before is not None and ev_after is not None:
            swing = abs(ev_best - ev_after) if ev_best is not None else cp_loss
        else:
            swing = cp_loss

        # ----------------------------------------------------------------
        # 2. Missed win
        # ----------------------------------------------------------------
        if (
            ev_best is not None and ev_best >= 200
            and ev_after is not None and ev_after < 50
            and cp_loss >= 150
        ):
            moments.append(CriticalMoment(
                move_index=i,
                move_number=move_num,
                color=color,
                move_san=move_san,
                best_san=best_san,
                moment_type="missed_win",
                title="💔 Missed Winning Move",
                description=(
                    f"{'White' if color == 'white' else 'Black'} had a winning move: "
                    f"**{best_san}** (eval: +{ev_best/100:.1f}), but played {move_san} "
                    f"instead (eval: {_ev_str(ev_after)}). "
                    f"This let the opponent back into the game."
                ),
                eval_before=ev_before,
                eval_after=ev_after,
                eval_best=ev_best,
                swing=swing,
            ))

        # ----------------------------------------------------------------
        # 3. Major blunder
        # ----------------------------------------------------------------
        elif cls == "blunder" and cp_loss >= 200:
            moments.append(CriticalMoment(
                move_index=i,
                move_number=move_num,
                color=color,
                move_san=move_san,
                best_san=best_san,
                moment_type="blunder",
                title="💥 Decisive Blunder",
                description=(
                    f"{'White' if color == 'white' else 'Black'}'s move **{move_san}** "
                    f"was a serious blunder, losing {_cp_material(cp_loss)}. "
                    f"The correct move was **{best_san}**."
                ),
                eval_before=ev_before,
                eval_after=ev_after,
                eval_best=ev_best,
                swing=swing,
            ))

        # ----------------------------------------------------------------
        # 4. Large evaluation swing (turning point)
        # ----------------------------------------------------------------
        elif cp_loss >= 150 and cls in ("inaccuracy", "mistake"):
            moments.append(CriticalMoment(
                move_index=i,
                move_number=move_num,
                color=color,
                move_san=move_san,
                best_san=best_san,
                moment_type="turning_point",
                title="🔄 Turning Point",
                description=(
                    f"**{move_san}** significantly changed the game dynamics. "
                    f"A {cls} of {cp_loss} centipawns. "
                    f"Better was **{best_san}**."
                ),
                eval_before=ev_before,
                eval_after=ev_after,
                eval_best=ev_best,
                swing=swing,
            ))

        # ----------------------------------------------------------------
        # 5. Brilliant move
        # ----------------------------------------------------------------
        elif cls == "brilliant":
            moments.append(CriticalMoment(
                move_index=i,
                move_number=move_num,
                color=color,
                move_san=move_san,
                best_san=best_san,
                moment_type="brilliant",
                title="✨ Brilliant Move",
                description=md.get("annotation", f"**{move_san}** — a brilliant sacrifice!"),
                eval_before=ev_before,
                eval_after=ev_after,
                eval_best=ev_best,
                swing=swing,
            ))

        # ----------------------------------------------------------------
        # 6. Only move (defensive resource)
        # ----------------------------------------------------------------
        elif cls == "forced" and ev_before is not None and ev_before < -100:
            moments.append(CriticalMoment(
                move_index=i,
                move_number=move_num,
                color=color,
                move_san=move_san,
                best_san=best_san,
                moment_type="only_move",
                title="🛡️ Only Defensive Move",
                description=(
                    f"**{move_san}** was the only move to stay in the game. "
                    f"Great defensive resource under pressure!"
                ),
                eval_before=ev_before,
                eval_after=ev_after,
                eval_best=ev_best,
                swing=0,
            ))

    # Sort by impact (biggest swing first within same category)
    moments.sort(key=lambda m: (-m.swing, m.move_index))
    return moments


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _ev_str(cp: Optional[int]) -> str:
    if cp is None:
        return "?"
    if cp > 0:
        return f"+{cp/100:.1f}"
    return f"{cp/100:.1f}"


def _cp_material(cp: int) -> str:
    if cp >= 900:   return "a queen"
    if cp >= 500:   return "a rook"
    if cp >= 300:   return "a minor piece"
    if cp >= 100:   return "a pawn"
    return "positional value"
