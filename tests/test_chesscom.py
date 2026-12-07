"""The chess.com part, with made-up history that matches the synthetic stream."""
from datetime import datetime, timezone

from chessvod import board, chesscom, games
from chessvod.video import probe
from tests import fakevod

PGN = """[Event "Live Chess"]
[Site "Chess.com"]
[Date "2026.12.05"]
[White "vanimio"]
[Black "someone"]
[Result "1-0"]
[UTCDate "2026.12.05"]
[UTCTime "18:03:12"]
[WhiteElo "1210"]
[BlackElo "1185"]
[TimeControl "600"]
[Termination "vanimio won by resignation"]
[StartTime "18:03:12"]
[EndDate "2026.12.05"]
[EndTime "18:10:40"]
[Link "https://www.chess.com/game/live/1"]

1. e4 {[%clk 0:09:58.5]} 1... e5 {[%clk 0:09:57.1]} 2. Nf3 {[%clk 0:09:50]} 2... Nc6 {[%clk 0:09:49]} 3. Bb5 {[%clk 0:09:41]} 1-0
"""
START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
D0 = datetime(2026, 12, 5, 18, 0, tzinfo=timezone.utc).timestamp()  # when the synthetic stream "started"


def fen(pos: dict) -> str:
    rows = []
    for r in range(8):
        row, empty = "", 0
        for c in range(8):
            if (r, c) in pos:
                row += (str(empty) if empty else "") + ("P" if pos[(r, c)] == "w" else "p")
                empty = 0
            else:
                empty += 1
        rows.append(row + (str(empty) if empty else ""))
    return "/".join(rows) + " w - - 0 1"


def api_game(start, end, final, n=1, **kw):
    return {"url": f"https://www.chess.com/game/live/{n}", "start": start, "end": end, "fen": final,
            "white": "vanimio", "black": f"opponent{n}", "white_rating": 1200, "black_rating": 1190,
            "result": "1-0", "termination": "vanimio won by resignation", "my_result": "win", "color": "white",
            "time_control": "600", "plies": 20, **kw}


def test_reads_chesscom_pgn():
    h = chesscom.headers(PGN)
    assert h["White"] == "vanimio" and h["TimeControl"] == "600"
    assert chesscom.moves(PGN) == ["e4", "e5", "Nf3", "Nc6", "Bb5"]
    assert chesscom.clocks(PGN) == [598.5, 597.1, 590.0, 589.0, 581.0]
    end = datetime(2026, 12, 5, 18, 10, 40, tzinfo=timezone.utc).timestamp()
    assert chesscom.started(h, end, PGN) == datetime(2026, 12, 5, 18, 3, 12, tzinfo=timezone.utc).timestamp()
    # without a start time in the PGN: worked back from the clocks (white used 19 s, black 11 s)
    bare = {k: v for k, v in h.items() if k not in ("UTCDate", "UTCTime", "StartTime")}
    assert chesscom.started(bare, end, PGN) == end - 30.0


def test_fen_occupancy_from_both_sides():
    assert chesscom.occupancy(START_FEN) == board.START == chesscom.occupancy(START_FEN, flip=True)
    after_e4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
    assert chesscom.occupancy(after_e4) >> 36 & 1 and not chesscom.occupancy(after_e4) >> 52 & 1
    assert chesscom.occupancy(after_e4, flip=True) >> 27 & 1   # seen with black at the bottom
    assert chesscom.matches_fen(chesscom.occupancy(after_e4, flip=True), after_e4)
    assert not chesscom.matches_fen(chesscom.occupancy(after_e4), "8/8/8/4k3/8/8/8/4K3 w - - 0 1")
    assert not chesscom.matches_fen(None, after_e4)


def test_fetch_keeps_live_standard_games_in_range(monkeypatch):
    end = int(D0) + 600
    pgn = PGN.replace("18:03:12", "18:00:00")
    def g(**kw):
        return {"url": "u", "fen": START_FEN, "pgn": pgn, "end_time": end, "rules": "chess", "time_class": "rapid",
                "time_control": "600", "white": {"username": "Someone", "rating": 1, "result": "win"},
                "black": {"username": "VaniMio", "rating": 2, "result": "resigned"}, **kw}
    archive = {"games": [g(), g(rules="chess960"), g(time_class="daily", time_control="1/86400"),
                         g(end_time=end - 5 * 86400, pgn="")]}
    asked = []
    monkeypatch.setattr(chesscom, "_get", lambda url: asked.append(url) or archive)
    found = chesscom.fetch("vanimio", D0 - 3600, D0 + 7200)
    assert asked == ["https://api.chess.com/pub/player/vanimio/games/2026/12"]
    assert len(found) == 1
    assert found[0]["start"] == D0 and found[0]["end"] == end and found[0]["color"] == "black"
    assert found[0]["my_result"] == "resigned" and found[0]["plies"] == 5


def test_months_span_the_new_year():
    a = datetime(2026, 12, 30, tzinfo=timezone.utc).timestamp()
    b = datetime(2027, 1, 2, tzinfo=timezone.utc).timestamp()
    assert chesscom.months(a, b) == [(2026, 12), (2027, 1)]


def test_one_game_alone_is_ambiguous():
    seen = [{"start_run": 100.0, "first_move": 104.0, "last_move": 400.0}]
    api = [api_game(D0 + 100, D0 + 400, START_FEN, 1), api_game(D0 + 5000, D0 + 5300, START_FEN, 2)]
    d, hits, ambiguous = chesscom.align(seen, api)
    assert hits == 1 and ambiguous
    d, hits, ambiguous = chesscom.align(seen, api, near=D0, spread=600)
    assert d == D0 and not ambiguous


def test_history_lines_up_and_checks_the_final_position(vod, scanned):
    path, truth = vod
    seen = scanned[0]
    finals = [fakevod.play(12, 1)[-1], fakevod.play(18, 2)[-1], fakevod.play(10, 4)[-1]]
    post = [3.0, 0.5, 3.0]      # resigned 3 s after the last move, mate, resigned
    drift = [0.0, 0.0, 40.0]    # 40 s of the video went missing before the last game (a reconnect)
    runs = [g["start_run"] for g in seen]
    api = [api_game(D0 + run + dr + 1.0, D0 + last + p + dr, fen(f), k)
           for k, (run, (_, last), f, p, dr) in enumerate(zip(runs, truth, finals, post, drift), 1)]
    api.append(api_game(D0 - 3000, D0 - 2500, START_FEN, 8))     # earlier that day, before the stream
    api.append(api_game(D0 - 200, D0 + 5, START_FEN, 9))         # started before the video did
    api.append(api_game(D0 + 9000, D0 + 9300, START_FEN, 10))    # after the video
    api[1]["fen"] = fen(finals[1]).replace("P", "1", 3)          # chess.com and the screen disagree

    d, hits, ambiguous = chesscom.align(seen, api)
    assert hits == 3 and not ambiguous and abs(d - D0) < 3
    res = games.with_history(str(path), seen, api, d, probe(str(path)))
    found = res["games"]
    assert [g["url"][-1] for g in found] == ["1", "2", "3"]
    assert [g["black"] for g in res["partial"]] == ["opponent9"] and res["not_in_history"] == []
    for g, (first, last), p in zip(found, truth, post):
        assert abs(g["first_move"] - first) <= 0.3
        assert abs(g["game_end"] - (last + p)) <= 2.5        # the keyframe step
        assert g["cut"][0] <= first - 1 and g["cut"][1] >= last + p + 3
        assert g["seen"]
    assert [g["final_checked"] for g in found] == [True, False, True]
    assert all(a["cut"][1] <= b["cut"][0] for a, b in zip(found, found[1:]))
