"""Turn board readings into games, pin down where each starts and ends, and group them into videos.

A game starts with the starting position and ends with its final position. In between, pieces
only ever disappear (captures); they never come back. So a game is over when the starting
position shows up again, when pieces reappear (analysis stepping back, a takeback, a result
popup over the board), or when the board is gone for a while."""
import statistics

from chessvod import board, chesscom, video

GAP = 20.0        # seconds after which a returning board must look like the same game
RESUME = 180.0    # seconds a game may be off screen or covered before it counts as over
MIN_CHANGES = 4   # fewer position changes than this: an aborted game, not kept
PRE = 6.0         # seconds of the starting position shown before the first move
POST = 15.0       # seconds after the last move: the result and the reaction
FINE_FPS = 4.0    # frame rate for pinning down the first and the last move
POST_END = 8.0    # seconds after the end chess.com recorded (mate, resignation, timeout)
DRIFT = 15.0      # a jump this big between video and clock means a stretch is missing from the video


def segment(samples: list[tuple[float, int | None]], min_changes: int = MIN_CHANGES) -> list[dict]:
    """Games from (seconds, occupancy) readings.

    Times are those of the readings: the starting position appeared at `start_run` and the first
    move happened between `start_seen` and `first_change`, the last between `before_last` and `last_change`. `back` is when pieces first
    came back after the last move (analysis, a popup), `stop` the reading that ended the game.

    Missing a move is worse than a few extra seconds, so anything that interrupts a game (the
    board unreadable, covered by an alert, gone for a scene change, pieces seemingly coming back)
    only ends it if no move follows: a game picks up again when the board comes back close to
    where it was."""
    games, cur = [], None
    start_t, run_t, prev_t, was_start = None, None, None, False

    def close(reason: str, stop: float):
        if cur["changes"] >= min_changes:
            games.append({**{k: cur[k] for k in ("start_run", "start_seen", "first_change", "before_last", "last_change",
                                                  "end_seen", "changes", "final", "back")},
                          "stop": stop, "ended_by": reason})

    for t, occ in samples:
        n = board.count(occ) if occ is not None else None
        if cur and t - cur["end_seen"] > RESUME:
            close("pieces came back (analysis or a popup)" if cur["back"] else "the board disappeared", t)
            cur = None
        if occ is None or (cur and n > cur["count"] and not board.is_start(occ)):
            if cur and occ is not None and cur["back"] is None:
                cur["back"] = t
            prev_t = t
            continue
        if board.is_start(occ):
            if cur:
                close("a new game started", t)
                cur = None
            if not was_start:
                run_t = t
            start_t, prev_t, was_start = t, t, True
            continue
        was_start = False
        if cur is None:
            # Only a position right after the starting position opens a game; a board seen
            # mid-game (analysis, someone else's game) doesn't.
            if start_t is not None and t - start_t <= GAP and n >= 30:
                cur = {"start_run": run_t, "start_seen": start_t, "first_change": t, "before_last": start_t, "last_change": t,
                       "end_seen": t, "changes": 1, "final": occ, "count": n, "back": None}
            prev_t = t
            continue
        if t - cur["end_seen"] > GAP and board.count(occ ^ cur["final"]) > 8:
            # Back after a while with a position from somewhere else: that game is over.
            close("the board disappeared", t)
            cur, start_t = None, None
            prev_t = t
            continue
        if occ != cur["final"]:
            cur.update(changes=cur["changes"] + 1, before_last=prev_t, last_change=t, final=occ,
                       count=min(cur["count"], n), back=None)
        cur["end_seen"] = t
        prev_t = t
    if cur:
        close("the video ended", samples[-1][0] if samples else 0.0)
    return games


def refine(path: str, g: dict, info: dict, reader: board.Reader | None = None) -> dict:
    """Pin down the first and the last move at FINE_FPS and set the cut around them."""
    reader = reader or board.Reader()
    first = g["first_change"]
    for t, img in video.window(path, g["start_seen"] - 0.5, g["first_change"] + 0.5, FINE_FPS, info):
        occ = reader.read(t, img)
        if occ is not None and not board.is_start(occ) and board.count(occ) >= 30:
            first = t
            break
    last = g["last_change"]
    for t, img in video.window(path, g["before_last"] - 0.5, g["last_change"] + 0.5, FINE_FPS, info):
        if reader.read(t, img) == g["final"]:
            last = t
            break
    # After the last move: the result and the reaction, but not the next game or the analysis.
    end = min(g["stop"] if g["ended_by"] != "the video ended" else info["duration"], last + POST)
    if g["back"] and g["back"] > last:
        end = min(end, g["back"])
    return {**g, "first_move": round(first, 2), "last_move": round(last, 2),
            "cut": [round(max(first - PRE, 0.0), 2), round(max(end, last + 2.0), 2)]}


def scan(path: str, progress=None) -> tuple[list[dict], list[tuple[float, int | None]]]:
    """All games in the VOD, with cuts. Also returns the raw readings (seconds, occupancy)."""
    info = video.probe(path)
    reader, samples = board.Reader(), []
    for t, img in video.keyframes(path, info):
        samples.append((t, reader.read(t, img)))
        if progress and len(samples) % 900 == 0:
            progress(t)
    games = [refine(path, g, info) for g in segment(samples)]
    return games, samples


def with_history(path: str, seen: list[dict], api: list[dict], offset: float, info: dict) -> dict:
    """The games from the chess.com history, placed in the video with `offset` (clock time =
    video seconds + offset), each pinned to the game seen on screen where there is one.

    Returns {"games": games fully inside the video, "partial": games only partly in it (moves
    missing, so not cut), "not_in_history": indices of games seen on screen that chess.com doesn't
    have (analysis, someone else's game, another site)}."""
    api = sorted((a for a in api if a["end"] - offset > 0 and a["start"] - offset < info["duration"]), key=lambda a: a["start"])
    pairs, used = {}, set()
    for j, a in enumerate(api):  # pin each history game to the game on screen that started with it
        vs, ve = a["start"] - offset, a["end"] - offset
        best = None
        for i, g in enumerate(seen):
            e = abs(g["start_run"] - vs)
            if i not in used and e <= 90 and min(ve, g["last_move"]) > max(vs, g["first_move"]) - 30:
                best = (e, i) if best is None or e < best[0] else best
        if best:
            pairs[j] = best[1]
            used.add(best[1])

    # Each pair says how far the video is from the clock, to the keyframe (~2 s). The median of a
    # run of pairs is steadier; a jump starts a new run (a reconnect dropped a stretch of the video).
    runs, run_of = [[]], {}
    for j in sorted(pairs):
        d = api[j]["start"] - seen[pairs[j]]["start_run"]
        if runs[-1] and abs(d - statistics.median(runs[-1])) > DRIFT:
            runs.append([])
        runs[-1].append(d)
        run_of[j] = len(runs) - 1
    offsets = [statistics.median(r) if r else offset for r in runs]

    reader = board.Reader()
    out, partial, run = [], [], 0
    for j, a in enumerate(api):
        g = seen[pairs[j]] if j in pairs else None
        run = run_of.get(j, run)  # a game not seen on screen goes with the run before it
        vs, end = a["start"] - offsets[run], a["end"] - offsets[run]
        first = g["first_move"] if g else vs
        last = max(end, g["last_move"]) if g else end
        meta = {k: a[k] for k in ("url", "white", "black", "white_rating", "black_rating", "result",
                                  "termination", "my_result", "color", "time_control", "plies")}
        if vs < -2.0 or end > info["duration"] + 2.0:
            partial.append({**meta, "from": round(vs, 2), "to": round(end, 2)})
            continue
        checked = bool(a["fen"]) and any(chesscom.matches_fen(reader.read(t, img), a["fen"])
                                         for t, img in video.window(path, max(end - 4.0, 0.0), end + 1.5, FINE_FPS, info))
        out.append({**(g or {}), **meta, "first_move": round(first, 2), "last_move": round(g["last_move"] if g else end, 2),
                    "game_end": round(end, 2), "seen": g is not None, "final_checked": checked,
                    "clock_offset": round(offsets[run], 2),
                    "ended_by": a["termination"] or "chess.com",
                    "cut": [round(max(first - PRE, 0.0), 2), round(min(info["duration"], last + POST_END), 2)]})
    out.sort(key=lambda g: g["first_move"])
    for g, nxt in zip(out, out[1:]):  # a quick rematch: don't run into the next game
        if g["cut"][1] > nxt["cut"][0]:
            stop = max(g["game_end"], g["last_move"])
            cut_at = round(max(stop, min(stop + 1.0, nxt["first_move"] - 0.5)), 2)
            g["cut"][1], nxt["cut"][0] = cut_at, max(nxt["cut"][0], cut_at)
    return {"games": out, "partial": partial, "not_in_history": [i for i in range(len(seen)) if i not in used]}


def ends(g: dict) -> float:
    """When the game is over: the end chess.com recorded, else the last move seen."""
    return max(g.get("game_end", g["last_move"]), g["last_move"])


def length(g: dict) -> float:
    return g["cut"][1] - g["cut"][0]


def group(games: list[dict], short: float = 15 * 60, target: float = 20 * 60) -> tuple[list[list[int]], list[int]]:
    """Videos as lists of game indices: a game of `short` seconds or more is a video of its own;
    shorter games in a row are joined until they reach `target`. Short games that don't reach it
    (before a long game, or at the end) are left out. Returns (videos, left out)."""
    videos, run, left = [], [], []
    for k, g in enumerate(games):
        if length(g) >= short:
            left += run
            run = []
            videos.append([k])
            continue
        run.append(k)
        if sum(length(games[i]) for i in run) >= target:
            videos.append(run)
            run = []
    return videos, left + run
