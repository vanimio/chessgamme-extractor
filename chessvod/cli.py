"""chessvod: find every chess game in a stream VOD, cut them into videos, make thumbnails.

chessvod doctor                      check that ffmpeg is there
chessvod scan <file>                 find the games, save games.json and a check picture per game
chessvod plan <file>                 group the games into videos (videos.json)
chessvod cut <file>                  cut the videos, with chapters for videos of several games
chessvod frames <file> <n>           candidate frames for video n's thumbnail
chessvod thumb <file> <n> --at S --text "..." [--accent "..."]
chessvod run <file>                  scan, plan and cut in one go
"""
import argparse
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from chessvod import chesscom, games, thumb, video
from chessvod.cut import cut, stamp


def workdir(src: str) -> Path:
    d = Path("chess-output") / re.sub(r"\W+", "_", Path(src).stem).strip("_")
    d.mkdir(parents=True, exist_ok=True)
    return d


def load(path: Path) -> dict:
    if not path.exists():
        raise SystemExit(f"{path} is missing; run the step before first")
    return json.loads(path.read_text(encoding="utf-8"))


def doctor(a):
    ok = True
    for tool in ("ffmpeg", "ffprobe"):
        found = shutil.which(tool)
        ok &= bool(found)
        print(f"{tool:8} {'ok  ' + found if found else 'MISSING: install it (Windows: winget install --id=Gyan.FFmpeg -e)'}")
    sys.exit(0 if ok else 1)


def history_range(info: dict, month: str | None) -> tuple[float, float]:
    """Which stretch of the chess.com history to fetch: the given month, or else the last two
    months (as long as Twitch keeps VODs), reaching back to the file's creation date if older."""
    if month:
        y, m = map(int, month.split("-"))
        since = datetime(y, m, 1, tzinfo=timezone.utc).timestamp()
        nxt = datetime(y + (m == 12), m % 12 + 1, 1, tzinfo=timezone.utc).timestamp()
        return since, nxt
    now = time.time()
    since = now - 62 * 86400
    if info.get("created"):
        try:
            created = datetime.fromisoformat(info["created"].replace("Z", "+00:00")).timestamp()
            since = min(since, created - 86400)
        except ValueError:
            pass
    return since, now


def describe(g: dict) -> str:
    if not g.get("white"):
        return f"{g['changes']} position changes  ended: {g['ended_by']}"
    check = "final position matches chess.com" if g["final_checked"] else "FINAL POSITION NOT CONFIRMED"
    seen = "" if g["seen"] else "  NOT SEEN ON SCREEN"
    return f"{g['white']} vs {g['black']} {g['result']} ({g['termination']})  {check}{seen}"


def stream_start(text: str | None) -> float | None:
    """--stream-start "2026-12-05 19:00" (your local time) as Unix seconds."""
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M", "%d.%m.%Y %H:%M"):
        try:
            return datetime.strptime(text, fmt).timestamp()
        except ValueError:
            pass
    sys.exit(f"--stream-start: can't read {text!r}, write it like 2026-12-05 19:00")


def with_chesscom(src: str, found: list[dict], user: str, a) -> tuple[list[dict], dict]:
    info = video.probe(src)
    near = stream_start(a.stream_start)
    since, until = history_range(info, a.month)
    if near is not None:
        since, until = min(since, near - 86400), max(until, near + 2 * 86400)
    try:
        api = chesscom.fetch(user, since, until)
    except (OSError, ValueError) as err:
        print(f"chess.com history not reachable ({err}); using what's on screen only")
        return found, {}
    offset, hits, ambiguous = chesscom.align(found, api, near=near)
    if offset is None or ambiguous or (hits < 2 and len(found) >= 2) or (hits == 1 and near is None and len(api) > 1):
        why = "several stream times fit equally well" if ambiguous else f"{hits} of {len(found)} games matched"
        print(f"couldn't line the video up with {user}'s chess.com history ({len(api)} games fetched, {why}).\n"
              f"  Using what's on screen only. Give the stream's start to fix this: --stream-start \"2026-12-05 19:00\"")
        return found, {}
    res = games.with_history(src, found, api, offset, info)
    extra = {"chesscom": user, "offset": offset, "matched": hits,
             "stream_start_utc": datetime.fromtimestamp(offset, timezone.utc).isoformat(),
             "not_in_history": [found[i] for i in res["not_in_history"]], "partial": res["partial"]}
    print(f"lined up with {user}'s chess.com history: {hits} games matched, "
          f"video starts at {datetime.fromtimestamp(offset).strftime('%Y-%m-%d %H:%M:%S')}")
    for g in extra["not_in_history"]:
        print(f"  on screen but not in the history, left out: {stamp(g['first_move'])}-{stamp(g['last_move'])}")
    for g in res["partial"]:
        print(f"  only partly in the video, left out: {g['white']} vs {g['black']} ({stamp(max(g['from'], 0))}-{stamp(g['to'])})")
    return res["games"], extra


def scan(a):
    src, work = a.source, workdir(a.source)
    found, samples = games.scan(src, progress=lambda t: print(f"  scanned {stamp(t)}", flush=True))
    extra: dict = {}
    user = a.chesscom or os.environ.get("CHESSVOD_CHESSCOM")
    if user:
        found, extra = with_chesscom(src, found, user, a)
    (work / "games.json").write_text(json.dumps({"source": str(Path(src).resolve()), **extra, "games": found}, indent=1),
                                     encoding="utf-8")
    (work / "readings.json").write_text(json.dumps(samples), encoding="utf-8")
    checks = work / "checks"
    checks.mkdir(exist_ok=True)
    for k, g in enumerate(found, 1):
        thumb.sheet(src, [(f"#{k} start {stamp(g['first_move'] - 1)}: before the first move", g["first_move"] - 1.0),
                          (f"#{k} end {stamp(games.ends(g) + 1)}: after the game ended", games.ends(g) + 1.0)],
                    checks / f"{k:02d}.jpg")
        print(f"#{k:<2} {stamp(g['cut'][0])}-{stamp(g['cut'][1])}  ({stamp(games.length(g))})  "
              f"first move {stamp(g['first_move'])}  last move {stamp(g['last_move'])}  {describe(g)}")
    print(f"{len(found)} games -> {(work / 'games.json').resolve()}")
    print(f"check pictures -> {checks.resolve()}")


def plan(a):
    work = workdir(a.source)
    found = load(work / "games.json")["games"]
    videos, left = games.group(found, a.short * 60, a.target * 60)
    out = [{"games": v, "spans": [found[i]["cut"] for i in v],
            "length": round(sum(games.length(found[i]) for i in v), 1)} for v in videos]
    (work / "videos.json").write_text(json.dumps({"videos": out, "left_out": left}, indent=1), encoding="utf-8")
    for n, v in enumerate(out, 1):
        print(f"video {n:02d}: games {', '.join(f'#{i + 1}' for i in v['games'])}  ({stamp(v['length'])})")
    if left:
        print(f"left out (short games that don't reach {a.target} min together): "
              + ", ".join(f"#{i + 1} ({stamp(games.length(found[i]))})" for i in left))
    print(f"-> {(work / 'videos.json').resolve()}")


def cut_all(a):
    work = workdir(a.source)
    found = load(work / "games.json")["games"]
    plan_ = load(work / "videos.json")["videos"]
    out = work / "videos"
    out.mkdir(exist_ok=True)
    suffix = Path(a.source).suffix if a.reencode is False and Path(a.source).suffix else ".mp4"
    for n, v in enumerate(plan_, 1):
        path = out / f"{n:02d}{suffix}"
        starts = cut(a.source, v["spans"], path, a.reencode, a.encoder)
        notes = [f"Video {n:02d}: {len(v['games'])} game(s), {stamp(v['length'])}", ""]
        if len(v["games"]) > 1:
            notes += ["Chapters:"] + [f"{stamp(s)} Game {k}" + (f": {found[i]['white']} vs {found[i]['black']} ({found[i]['result']})"
                                                               if found[i].get("white") else "")
                                      for k, (s, i) in enumerate(zip(starts, v["games"]), 1)] + [""]
        notes += ["In the stream:"] + [f"Game {k}: {stamp(found[i]['cut'][0])}-{stamp(found[i]['cut'][1])}"
                                       for k, i in enumerate(v["games"], 1)]
        if any(found[i].get("url") for i in v["games"]):
            notes += ["", "chess.com:"] + [f"Game {k}: {found[i]['white']} ({found[i]['white_rating']}) vs "
                                           f"{found[i]['black']} ({found[i]['black_rating']}) {found[i]['result']}, "
                                           f"{found[i]['termination']}, {found[i]['url']}"
                                           for k, i in enumerate(v["games"], 1) if found[i].get("url")]
        path.with_suffix(".txt").write_text("\n".join(notes) + "\n", encoding="utf-8")
        print(f"video {n:02d} -> {path.resolve()}")


def frames(a):
    work = workdir(a.source)
    found = load(work / "games.json")["games"]
    v = load(work / "videos.json")["videos"][a.n - 1]
    seen = [t for t, occ in load(work / "readings.json") if occ is not None] if (work / "readings.json").exists() else []

    def on_board(t: float, lo: float, hi: float) -> float:
        """The nearest moment to t, within the game, where the board was on screen."""
        near = [s for s in seen if lo <= s <= hi]
        return min(near, key=lambda s: abs(s - t)) if near else t

    # the final position of each game first, then moments spread evenly through it
    per_game = -(-a.count // len(v["games"]))
    rounds = [[(f"game #{i + 1}, final position", found[i]["last_move"] + 1.0)] for i in v["games"]]
    for r, i in zip(rounds, v["games"]):
        g = found[i]
        lo, hi, span = g["first_move"], g["last_move"] + 1.0, g["last_move"] - g["first_move"]
        for k in range(per_game - 1, 0, -1):
            r.append((f"game #{i + 1}, {round(100 * k / per_game)}% in", on_board(lo + span * k / per_game, lo, hi)))
    picks = [r[k] for k in range(per_game) for r in rounds if k < len(r)][:a.count]
    picks.sort(key=lambda p: p[1])
    labelled = [(f"{j}  {stamp(t)}  {label}", t) for j, (label, t) in enumerate(picks, 1)]
    path = thumb.sheet(a.source, labelled, work / "videos" / f"{a.n:02d}-frames.jpg")
    for label, t in labelled:
        print(f"{label}  (--at {t:.1f})")
    print(f"-> {path.resolve()}")


def make_thumb(a):
    work = workdir(a.source)
    out = work / "videos" / (f"{a.n:02d}-thumb-{a.variant}.jpg" if a.variant else f"{a.n:02d}-thumb.jpg")
    out.parent.mkdir(exist_ok=True)
    thumb.make(a.source, a.at, a.text, out, a.accent or "")
    print(f"thumbnail -> {out.resolve()}")


def main():
    ap = argparse.ArgumentParser(prog="chessvod", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["doctor", "scan", "plan", "cut", "frames", "thumb", "run"])
    ap.add_argument("source", nargs="?", help="the VOD file")
    ap.add_argument("n", nargs="?", type=int, help="frames, thumb: the video number")
    ap.add_argument("--chesscom", help="scan: chess.com username, to line the games up with its history "
                                       "(or set CHESSVOD_CHESSCOM)")
    ap.add_argument("--month", help="scan: the month of the stream, YYYY-MM, if it's older than two months")
    ap.add_argument("--stream-start", help='scan: when the video starts, your local time ("2026-12-05 19:00"), '
                                           "if the games alone don't line up with the history")
    ap.add_argument("--short", type=float, default=15, help="plan: games shorter than this many minutes are joined")
    ap.add_argument("--target", type=float, default=20, help="plan: until joined games reach this many minutes")
    ap.add_argument("--reencode", action="store_true", help="cut: cut on the exact frame instead of copying")
    ap.add_argument("--encoder", default="libx264", help="cut --reencode: e.g. h264_nvenc")
    ap.add_argument("--count", type=int, default=6, help="frames: how many candidate frames")
    ap.add_argument("--at", type=float, help="thumb: the frame, in seconds of the stream")
    ap.add_argument("--variant", type=int, help="thumb: number of this thumbnail when there are several "
                                                "(writes NN-thumb-K.jpg)")
    ap.add_argument("--text", help="thumb: the big text")
    ap.add_argument("--accent", help="thumb: a second line in yellow")
    a = ap.parse_args()
    if a.cmd == "doctor":
        return doctor(a)
    if not a.source or not Path(a.source).exists():
        raise SystemExit(f"video not found: {a.source}")
    if a.cmd in ("frames", "thumb") and not a.n:
        raise SystemExit(f"{a.cmd} needs the video number, e.g. chessvod {a.cmd} {a.source} 1")
    if a.cmd == "thumb" and (a.at is None or not a.text):
        raise SystemExit("thumb needs --at <seconds> and --text \"...\"")
    if a.cmd == "run":
        scan(a), plan(a), cut_all(a)
        return
    {"scan": scan, "plan": plan, "cut": cut_all, "frames": frames, "thumb": make_thumb}[a.cmd](a)


if __name__ == "__main__":
    main()
