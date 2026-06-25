"""
analysis_pipeline.py
--------------------
Orchestrates the full game analysis workflow.

Steps:
  1. Parse PGN → positions
  2. Analyze opening (Lichess API)
  3. Analyze each position with Stockfish
  4. Classify moves
  5. Calculate accuracy
  6. Estimate ratings
  7. Detect critical moments
  8. Assemble final JSON result

Supports progress callbacks for SSE streaming.
"""

from __future__ import annotations
import asyncio
import logging
import time
from typing import Callable, Optional, AsyncIterator

from pgn_parser import parse_pgn, ParsedGame, PositionData
from engine_manager import EngineManager, PositionEval
from move_classifier import classify_move, check_brilliant
from accuracy_calculator import calculate_accuracy, accuracy_label, accuracy_color
from rating_estimator import estimate_rating
from opening_analyzer import analyze_opening
from critical_moments import detect_critical_moments

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Progress callback type
# ---------------------------------------------------------------------------

ProgressCallback = Callable[[int, int, str], None]
# Args: (current, total, message)


# ---------------------------------------------------------------------------
# Result assembly helpers
# ---------------------------------------------------------------------------

def _player_stats(
    move_classifications: list[dict],
    color: str,
    accuracy_result,
    rating_estimate,
) -> dict:
    player_moves = [m for m in move_classifications if m["color"] == color]
    total = len(player_moves)

    counts = {
        "brilliant": 0, "best": 0, "excellent": 0, "good": 0,
        "inaccuracy": 0, "mistake": 0, "blunder": 0,
        "book": 0, "forced": 0,
    }
    total_cp_loss = 0

    for m in player_moves:
        cls = m.get("classification", "good")
        if cls in counts:
            counts[cls] += 1
        total_cp_loss += m.get("centipawn_loss", 0)

    avg_cp = round(total_cp_loss / max(total, 1), 1)

    return {
        "accuracy": accuracy_result.accuracy,
        "accuracy_label": accuracy_label(accuracy_result.accuracy),
        "accuracy_color": accuracy_color(accuracy_result.accuracy),
        "move_counts": counts,
        "total_moves": total,
        "average_centipawn_loss": avg_cp,
        "estimated_rating": rating_estimate.estimated,
        "rating_low": rating_estimate.low,
        "rating_high": rating_estimate.high,
        "performance_rating": rating_estimate.performance_rating,
        "rating_label": rating_estimate.label,
        "rating_explanation": rating_estimate.explanation,
    }


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

async def run_analysis(
    pgn_text: str,
    progress_cb: Optional[ProgressCallback] = None,
) -> dict:
    """
    Run the full analysis pipeline on a PGN string.
    Returns a dict suitable for JSON serialisation.
    """
    start_time = time.time()

    def _prog(current: int, total: int, msg: str):
        if progress_cb:
            progress_cb(current, total, msg)
        logger.info("[%d/%d] %s", current, total, msg)

    # -----------------------------------------------------------------------
    # Step 1: Parse PGN
    # -----------------------------------------------------------------------
    _prog(0, 100, "Parsing game data…")
    game: ParsedGame = parse_pgn(pgn_text)
    total_positions = len(game.positions)

    if total_positions == 0:
        raise ValueError("No moves found in the PGN.")

    # -----------------------------------------------------------------------
    # Step 2: Opening analysis (async, parallel with engine setup)
    # -----------------------------------------------------------------------
    _prog(5, 100, "Identifying opening theory…")
    opening_task = asyncio.create_task(
        analyze_opening(
            game.positions,
            pgn_eco=game.eco_code,
            pgn_opening=game.opening_name,
        )
    )

    # -----------------------------------------------------------------------
    # Step 3: Engine analysis
    # -----------------------------------------------------------------------
    _prog(10, 100, "Starting Stockfish engine…")

    engine_results: list[Optional[PositionEval]] = [None] * total_positions

    async with EngineManager() as engine:
        for i, pos in enumerate(game.positions):
            pct = 10 + int((i / total_positions) * 70)
            _prog(
                pct, 100,
                f"Analyzing position {i + 1}/{total_positions} "
                f"(move {pos.move_number} — {pos.move_san})…"
            )
            ev = await engine.analyze_position(pos.fen_before, pos.game_phase)
            engine_results[i] = ev

    # -----------------------------------------------------------------------
    # Step 4: Move classification
    # -----------------------------------------------------------------------
    _prog(82, 100, "Classifying moves…")

    book_set = set()
    opening_result = await opening_task
    if opening_result:
        for j in range(opening_result.book_moves):
            book_set.add(j)

    move_classifications: list[dict] = []
    eval_series: list[dict] = []      # for accuracy calculation

    for i, pos in enumerate(game.positions):
        ev = engine_results[i]
        if ev is None:
            continue

        # Evaluate after the played move
        next_ev = engine_results[i + 1] if i + 1 < total_positions else None

        # eval_after = eval of the position AFTER the move = next position's eval_before
        # But we need the engine's eval of the resulting position (fen_after)
        # We re-use next position's fen_before eval (which equals current fen_after)
        eval_after_white: Optional[int] = None
        if next_ev is not None:
            eval_after_white = next_ev.centipawns
        elif ev is not None:
            # Terminal: use the best move eval as approximation
            eval_after_white = ev.centipawns

        eval_before_white = ev.centipawns if ev else None
        eval_best_white   = ev.centipawns if ev else None   # best move from THIS pos

        # For eval after played move we also need to query the resulting position
        # If the played move matches best move, eval_after = eval_best
        played_is_best = pos.move_uci == ev.best_move_uci

        if played_is_best:
            eval_after_white_for_classification = eval_best_white
        elif next_ev is not None:
            eval_after_white_for_classification = next_ev.centipawns
        else:
            eval_after_white_for_classification = eval_best_white

        is_book = i in book_set

        cls = classify_move(
            played_san=pos.move_san,
            played_uci=pos.move_uci,
            best_san=ev.best_move_san,
            best_uci=ev.best_move_uci,
            eval_before_white=eval_before_white,
            eval_after_white=eval_after_white_for_classification,
            eval_best_white=eval_best_white,
            color=pos.color,
            game_phase=pos.game_phase,
            fen_before=pos.fen_before,
            alternatives=ev.alternatives,
            is_book_move=is_book,
        )

        md = {
            "move_index":      i,
            "move_number":     pos.move_number,
            "color":           pos.color,
            "move_san":        pos.move_san,
            "move_uci":        pos.move_uci,
            "best_san":        ev.best_move_san,
            "best_uci":        ev.best_move_uci,
            "game_phase":      pos.game_phase,
            "classification":  cls.classification,
            "symbol":          cls.symbol,
            "centipawn_loss":  cls.centipawn_loss,
            "annotation":      cls.annotation,
            "eval_before":     cls.eval_before,
            "eval_after":      cls.eval_after,
            "eval_best":       cls.eval_best,
            "pv":              ev.pv_san,
            "alternatives":    [
                {"move": alt.move_san, "cp": alt.centipawns}
                for alt in ev.alternatives
            ],
            "depth":           ev.depth_reached,
            "from_cache":      ev.from_cache,
            "fen_before":      pos.fen_before,
            "fen_after":       pos.fen_after,
            "clock":           pos.clock_time,
        }
        move_classifications.append(md)

        eval_series.append({
            "color":                     pos.color,
            "centipawns_before_white":   eval_before_white,
            "centipawns_after_white":    eval_after_white_for_classification,
            "centipawns_best_white":     eval_best_white,
        })

    # -----------------------------------------------------------------------
    # Step 5: Accuracy
    # -----------------------------------------------------------------------
    _prog(88, 100, "Calculating accuracy scores…")

    white_acc = calculate_accuracy(eval_series, "white")
    black_acc = calculate_accuracy(eval_series, "black")

    # -----------------------------------------------------------------------
    # Step 6: Rating estimation
    # -----------------------------------------------------------------------
    _prog(91, 100, "Estimating player ratings…")

    def _stats_for(color: str):
        moves = [m for m in move_classifications if m["color"] == color]
        blunders   = sum(1 for m in moves if m["classification"] == "blunder")
        mistakes   = sum(1 for m in moves if m["classification"] == "mistake")
        inaccurate = sum(1 for m in moves if m["classification"] == "inaccuracy")
        total_cp   = sum(m["centipawn_loss"] for m in moves)
        avg_cp     = total_cp / max(len(moves), 1)
        endgame    = [m for m in moves if m["game_phase"] == "endgame"]
        # Approximate endgame accuracy from lower cp loss
        eg_acc     = None
        if endgame:
            eg_cp = sum(m["centipawn_loss"] for m in endgame) / len(endgame)
            eg_acc = max(0.0, 100.0 - eg_cp * 0.5)
        book_moves = sum(1 for m in moves if m["classification"] == "book")
        opening_mv = sum(1 for m in moves if m["game_phase"] == "opening")
        return blunders, mistakes, inaccurate, len(moves), avg_cp, eg_acc, book_moves, opening_mv

    w_bl, w_mi, w_in, w_tot, w_acp, w_eg, w_bk, w_op = _stats_for("white")
    b_bl, b_mi, b_in, b_tot, b_acp, b_eg, b_bk, b_op = _stats_for("black")

    acc_val = white_acc.accuracy
    white_rating = estimate_rating(
        accuracy=acc_val,
        blunders=w_bl, mistakes=w_mi, inaccuracies=w_in,
        total_player_moves=w_tot,
        average_centipawn_loss=w_acp,
        endgame_accuracy=w_eg,
        opening_book_moves=w_bk,
        opening_total_moves=w_op,
    )
    black_rating = estimate_rating(
        accuracy=black_acc.accuracy,
        blunders=b_bl, mistakes=b_mi, inaccuracies=b_in,
        total_player_moves=b_tot,
        average_centipawn_loss=b_acp,
        endgame_accuracy=b_eg,
        opening_book_moves=b_bk,
        opening_total_moves=b_op,
    )

    # -----------------------------------------------------------------------
    # Step 7: Critical moments
    # -----------------------------------------------------------------------
    _prog(94, 100, "Detecting critical moments…")
    critical_moments = detect_critical_moments(move_classifications)

    # -----------------------------------------------------------------------
    # Step 8: Assemble result
    # -----------------------------------------------------------------------
    _prog(97, 100, "Assembling results…")

    meta = game.metadata
    elapsed = round(time.time() - start_time, 1)

    # Build evaluation graph data (centipawns from White's POV per half-move)
    eval_graph = []
    for i, pos in enumerate(game.positions):
        ev = engine_results[i]
        cp = ev.centipawns if ev else None
        mate = ev.mate_in if ev else None
        eval_graph.append({
            "move_index": i,
            "move_number": pos.move_number,
            "color": pos.color,
            "move_san": pos.move_san,
            "centipawns": cp,
            "mate_in": mate,
        })

    # Opening info
    opening_info = {}
    if opening_result and opening_result.opening_info:
        oi = opening_result.opening_info
        opening_info = {
            "name": oi.name,
            "eco": oi.eco,
            "white_wins_pct": oi.white_wins_pct,
            "draws_pct": oi.draws_pct,
            "black_wins_pct": oi.black_wins_pct,
            "total_games": oi.total_games,
            "popular_moves": oi.popular_moves,
            "book_moves": opening_result.book_moves,
            "deviation_move": opening_result.deviation_move_index,
        }

    result = {
        "game_info": {
            "white":           meta.get("White", "White"),
            "black":           meta.get("Black", "Black"),
            "white_rating":    _parse_int(meta.get("WhiteElo", "")),
            "black_rating":    _parse_int(meta.get("BlackElo", "")),
            "result":          game.result,
            "date":            meta.get("Date", ""),
            "time_control":    meta.get("TimeControl", ""),
            "event":           meta.get("Event", ""),
            "site":            meta.get("Site", "Chess.com"),
            "total_moves":     game.total_moves,
        },
        "moves":          move_classifications,
        "eval_graph":     eval_graph,
        "white_stats":    _player_stats(move_classifications, "white", white_acc, white_rating),
        "black_stats":    _player_stats(move_classifications, "black", black_acc, black_rating),
        "critical_moments": [
            {
                "move_index":   cm.move_index,
                "move_number":  cm.move_number,
                "color":        cm.color,
                "move_san":     cm.move_san,
                "best_san":     cm.best_san,
                "type":         cm.moment_type,
                "title":        cm.title,
                "description":  cm.description,
                "eval_before":  cm.eval_before,
                "eval_after":   cm.eval_after,
                "swing":        cm.swing,
            }
            for cm in critical_moments
        ],
        "opening_info": opening_info,
        "metadata": {
            "analysis_time_seconds": elapsed,
            "total_positions":       total_positions,
            "cache_hits":            sum(1 for e in engine_results if e and e.from_cache),
            "algorithm_version":     "1.0.0",
        },
    }

    _prog(100, 100, "Analysis complete!")
    return result


def _parse_int(s: str) -> Optional[int]:
    try:
        return int(s)
    except (ValueError, TypeError):
        return None
