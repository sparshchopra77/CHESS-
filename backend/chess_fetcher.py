"""
chess_fetcher.py
----------------
Fetches game data (PGN) from Chess.com URLs or validates user-supplied PGN.

Strategy ladder (tried in order):
  1. Chess.com callback API  -> returns JSON with TCN moveList + pgnHeaders
     TCN is decoded to UCI moves, then replayed via python-chess to produce PGN
  2. HTML scraping           -> parse embedded PGN from the game page JSON blob
  3. Error with helpful message asking user to paste PGN manually
"""

import re
import io
import json
import logging
import requests
import chess
import chess.pgn

logger = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ChessAnalyzerPro/1.0)",
    "Accept": "application/json, text/html",
}

# ---------------------------------------------------------------------------
# TCN (Tiny Chess Notation) decoder
# ---------------------------------------------------------------------------
# Chess.com encodes moves as pairs of chars from this 64-char alphabet.
# Index 0-63 maps directly to chess squares (0=a1, 1=b1, ..., 63=h8).
_TCN_ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!?"


def _tcn_char_to_sq(c: str) -> int:
    """Map a TCN char to a square index 0-63. Returns -1 for unknown chars."""
    try:
        return _TCN_ALPHABET.index(c)
    except ValueError:
        return -1


def _sq_to_uci(sq: int) -> str:
    """Convert square index to UCI square string (e.g., 12 -> 'e2')."""
    f = sq % 8
    r = sq // 8
    return chr(ord("a") + f) + str(r + 1)


def _tcn_to_pgn(move_list_tcn: str, pgn_headers: dict) -> str | None:
    """
    Decode a Chess.com TCN moveList string into a proper PGN string.
    Returns PGN text or None on failure.
    """
    board = chess.Board()
    game = chess.pgn.Game()

    # Set PGN headers
    for key, val in pgn_headers.items():
        game.headers[key] = str(val)

    node = game
    i = 0
    while i + 1 < len(move_list_tcn):
        c1, c2 = move_list_tcn[i], move_list_tcn[i + 1]
        i += 2

        sq1 = _tcn_char_to_sq(c1)
        sq2 = _tcn_char_to_sq(c2)
        if sq1 < 0 or sq2 < 0:
            logger.warning("Unknown TCN chars: '%s' '%s' — stopping decode", c1, c2)
            break

        uci = _sq_to_uci(sq1) + _sq_to_uci(sq2)

        # Try plain move first, then try promotion variants
        move = None
        try:
            m = chess.Move.from_uci(uci)
            if m in board.legal_moves:
                move = m
            else:
                # Try promotion (pawn reaching back rank)
                for promo in [chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT]:
                    mp = chess.Move.from_uci(uci + chess.piece_symbol(promo))
                    if mp in board.legal_moves:
                        move = mp
                        break
        except ValueError:
            pass

        if move is None:
            logger.warning("Cannot decode TCN move %s in position %s", uci, board.fen())
            break

        node = node.add_variation(move)
        board.push(move)

    if not game.variations:
        return None  # Not a single valid move decoded

    out = io.StringIO()
    game.accept(chess.pgn.FileExporter(out))
    return out.getvalue()


# ---------------------------------------------------------------------------
# URL parsing helpers
# ---------------------------------------------------------------------------

def _extract_game_id(url: str) -> tuple[str, str]:
    """
    Returns (game_type, game_id) from a Chess.com game URL.
    Supports:
      https://www.chess.com/game/live/12345678
      https://www.chess.com/game/daily/12345678
      https://chess.com/analysis/game/live/12345678
      https://www.chess.com/game/master/12345678
    """
    url = url.strip().rstrip("/")
    patterns = [
        r"chess\.com/(?:analysis/)?game/(live|daily|chess960|master|rapid|bullet|blitz)/(\d+)",
        r"chess\.com/(?:analysis/)?game/(\w+)/(\d+)",
        r"chess\.com/.*?/(\d{8,})",  # fallback: grab long numeric ID from URL
    ]
    for pat in patterns:
        m = re.search(pat, url)
        if m:
            if len(m.groups()) >= 2:
                return m.group(1), m.group(2)
            else:
                return "live", m.group(1)
    raise ValueError(
        f"Cannot extract game ID from URL: {url}\n"
        f"Expected format: https://www.chess.com/game/live/12345678"
    )


# ---------------------------------------------------------------------------
# Method 1 – Callback API (TCN decode)
# ---------------------------------------------------------------------------

def _try_callback_api(game_id: str) -> str | None:
    """
    Fetch game via Chess.com's callback API which returns JSON with:
      - game.moveList: TCN-encoded moves
      - game.pgnHeaders: standard PGN header tags
    Decodes TCN to proper PGN.
    Returns PGN string on success, None on failure.
    """
    url = f"https://www.chess.com/callback/live/game/{game_id}"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=12)
        if resp.status_code != 200:
            logger.debug("Callback API returned %d for game %s", resp.status_code, game_id)
            return None

        data = resp.json()
        game_data = data.get("game", {})

        move_list_tcn = game_data.get("moveList", "")
        pgn_headers = game_data.get("pgnHeaders", {})

        if not move_list_tcn:
            logger.debug("No moveList in callback response for game %s", game_id)
            return None

        logger.info(
            "Callback API OK for game %s — %d TCN chars, headers=%s",
            game_id, len(move_list_tcn), list(pgn_headers.keys())
        )

        pgn = _tcn_to_pgn(move_list_tcn, pgn_headers)
        if pgn:
            logger.info("TCN decoded successfully for game %s", game_id)
            return pgn

    except Exception as exc:
        logger.debug("Callback API failed: %s", exc)

    return None


# ---------------------------------------------------------------------------
# Method 2 – HTML scraping
# ---------------------------------------------------------------------------

def _try_html_scrape(url: str) -> str | None:
    """
    Chess.com sometimes embeds PGN in the page source.
    We try to extract it with regex (no heavy HTML parser needed).
    """
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        if resp.status_code != 200:
            logger.warning("HTML scrape returned %d for %s", resp.status_code, url)
            return None

        html = resp.text

        # Pattern 1: look for "pgn":"..." inside JSON blobs
        pgn_match = re.search(r'"pgn"\s*:\s*"((?:[^"\\]|\\.)*)"', html)
        if pgn_match:
            raw = pgn_match.group(1)
            # Properly unescape JSON string — use json.loads to avoid unicode_escape bugs
            try:
                pgn = json.loads('"' + raw + '"')
            except json.JSONDecodeError:
                pgn = raw.replace("\\n", "\n").replace("\\r", "").replace('\\"', '"').replace("\\\\", "\\")
            if pgn.strip().startswith("["):
                logger.info("Scraped PGN via HTML for %s", url)
                return pgn.strip()

        # Pattern 2: look for window.__chesscom... = {...}
        blob_match = re.search(
            r"window\.__chesscom(?:Game)?\s*=\s*(\{.+?\});", html, re.DOTALL
        )
        if blob_match:
            try:
                obj = json.loads(blob_match.group(1))
                pgn = obj.get("pgn") or obj.get("game", {}).get("pgn")
                if pgn:
                    return pgn.strip()
            except json.JSONDecodeError:
                pass

    except Exception as exc:
        logger.warning("HTML scrape exception: %s", exc)

    return None


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------

def fetch_pgn_from_url(url: str) -> str:
    """
    Main entry point.  Returns a valid PGN string or raises RuntimeError.
    """
    game_type, game_id = _extract_game_id(url)
    logger.info("Fetching game type=%s id=%s", game_type, game_id)

    # Method 1: Callback API with TCN decode (works for live games)
    pgn = _try_callback_api(game_id)
    if pgn:
        return pgn

    # Method 2: HTML scraping (fallback)
    pgn = _try_html_scrape(url)
    if pgn:
        return pgn

    raise RuntimeError(
        "Could not fetch game from Chess.com. "
        "The game may be private, or the URL format is not supported. "
        "Please copy the PGN manually: open the game on Chess.com → Share → PGN, "
        "then paste it in the 'Paste PGN' tab."
    )


def validate_pgn(pgn: str) -> str:
    """
    Basic PGN sanity check.  Returns cleaned PGN or raises ValueError.
    """
    pgn = pgn.strip()
    if not pgn:
        raise ValueError("PGN string is empty.")
    # Must contain at least one move number
    if not re.search(r"\d+\.", pgn):
        raise ValueError("Text does not appear to be a valid PGN (no move numbers found).")
    return pgn
