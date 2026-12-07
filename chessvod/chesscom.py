"""Games from chess.com's public API, and how they line up with the video.

chess.com keeps, for every game, when it ended (`end_time`), the final position (`fen`) and the
PGN with the start time and every move's clock. Lined up with the games seen on screen, that
gives each game's exact start and end in the video, including a resignation or a timeout after
the last move, and a check: the final position on screen must match the `fen`.
API docs: https://www.chess.com/news/view/published-data-api"""
import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

from chessvod import board

API = "https://api.chess.com/pub/player/{user}/games/{year}/{month:02d}"
AGENT = "chessvod (https://github.com/vanimio/chessgamme-extractor)"


def _get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as err:
            if err.code == 404:
                return {}
            if err.code != 429 or attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))  # chess.com asks for one request at a time
    return {}


def headers(pgn: str) -> dict:
    return dict(re.findall(r'\[(\w+) "([^"]*)"\]', pgn))


def moves(pgn: str) -> list[str]:
    """The moves in SAN, without clocks, comments, move numbers or the result."""
    body = re.sub(r'\[\w+ "[^"]*"\]', " ", pgn)   # the headers
    body = re.sub(r"\{[^}]*\}", " ", body)        # comments, with the clocks in them
    body = re.sub(r"\d+\.(\.\.)?", " ", body)
    return [m for m in body.split() if m not in ("1-0", "0-1", "1/2-1/2", "*")]


def clocks(pgn: str) -> list[float]:
    out = []
    for h, m, s in re.findall(r"\[%clk (\d+):(\d+):(\d+(?:\.\d+)?)\]", pgn):
        out.append(int(h) * 3600 + int(m) * 60 + float(s))
    return out


def started(h: dict, end: float, pgn: str) -> float:
    """When the game started, in Unix seconds: from the PGN's UTC start, or worked back from the
    end with the time both players used."""
    for d, t in ((h.get("UTCDate"), h.get("UTCTime")), (h.get("Date"), h.get("StartTime"))):
        if d and t:
            try:
                s = datetime.strptime(f"{d} {t}", "%Y.%m.%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
                if s <= end:
                    return s
            except ValueError:
                pass
    m = re.fullmatch(r"(\d+)(?:\+(\d+))?", h.get("TimeControl", ""))
    clk = clocks(pgn)
    if m and clk:
        base, inc = int(m.group(1)), int(m.group(2) or 0)
        used = 0.0
        for side in (0, 1):
            mine = clk[side::2]
            if mine:
                used += base + inc * len(mine) - mine[-1]
        return end - used
    return end


def occupancy(fen: str, flip: bool = False) -> int:
    """The FEN's position as occupancy bits, rank 8 at the top (white at the bottom), or seen
    from black's side when flip."""
    rows = fen.split()[0].split("/")
    bits = 0
    for r, row in enumerate(rows):
        c = 0
        for ch in row:
            if ch.isdigit():
                c += int(ch)
            else:
                rr, cc = (7 - r, 7 - c) if flip else (r, c)
                bits |= 1 << (rr * 8 + cc)
                c += 1
    return bits


def matches_fen(occ: int | None, fen: str, slack: int = 2) -> bool:
    """Whether a board reading shows the FEN's position, from either side."""
    return occ is not None and min(board.count(occ ^ occupancy(fen)), board.count(occ ^ occupancy(fen, True))) <= slack


def months(since: float, until: float) -> list[tuple[int, int]]:
    a, b = datetime.fromtimestamp(since, timezone.utc), datetime.fromtimestamp(until, timezone.utc)
    out, y, m = [], a.year, a.month
    while (y, m) <= (b.year, b.month):
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def fetch(user: str, since: float, until: float) -> list[dict]:
    """The user's live standard-chess games that overlap [since, until] (Unix seconds)."""
    out = []
    for year, month in months(since, until):
        for g in _get(API.format(user=user.lower(), year=year, month=month)).get("games", []):
            if g.get("rules", "chess") != "chess" or g.get("time_class") == "daily" or "/" in g.get("time_control", ""):
                continue
            pgn, end = g.get("pgn", ""), float(g["end_time"])
            h = headers(pgn)
            start = started(h, end, pgn)
            if end < since or start > until:
                continue
            white, black = g.get("white", {}), g.get("black", {})
            mine = "white" if white.get("username", "").lower() == user.lower() else "black"
            out.append({"url": g.get("url"), "start": start, "end": end, "fen": g.get("fen", ""),
                        "white": white.get("username"), "black": black.get("username"),
                        "white_rating": white.get("rating"), "black_rating": black.get("rating"),
                        "result": h.get("Result", ""), "termination": h.get("Termination", ""),
                        "my_result": (white if mine == "white" else black).get("result"),
                        "color": mine, "time_control": g.get("time_control"), "plies": len(moves(pgn))})
    return sorted(out, key=lambda a: a["start"])


def align(seen: list[dict], api: list[dict], tol: float = 45.0, near: float | None = None,
          spread: float = 3600.0) -> tuple[float | None, int, bool]:
    """The offset d with clock time = video seconds + d that lines up the most games seen on screen
    with games in the history, by start and by length; with `near`, only offsets within `spread`
    of it. Returns (d, games matched, ambiguous), ambiguous when a different offset fits as well."""
    import bisect

    api = sorted(api, key=lambda a: a["start"])
    starts = [a["start"] for a in api]

    def fits(h: dict, d: float) -> float | None:
        """How far off the closest history game is that starts and lasts like h, if within tol."""
        target, best = h["start_run"] + d, None
        for a in api[bisect.bisect_left(starts, target - tol):bisect.bisect_right(starts, target + tol)]:
            span = a["end"] - a["start"]
            if abs(span - (h["last_move"] - h["start_run"])) <= max(45.0, 0.25 * span):
                e = abs(a["start"] - target)
                best = e if best is None or e < best else best
        return best

    scored = []
    for g in seen:
        for a in api:
            d = a["start"] - g["start_run"]
            if near is not None and abs(d - near) > spread:
                continue
            errs = [e for e in (fits(h, d) for h in seen) if e is not None]
            if errs:
                scored.append((len(errs), -sum(errs) / len(errs), d))
    if not scored:
        return None, 0, False
    scored.sort(reverse=True)
    hits, _, d = scored[0]
    rival = any(n == hits and abs(x - d) > 2 * tol for n, _, x in scored[1:])
    return d, hits, rival
