import numpy as np
import pytest

from chessvod import board, games, thumb
from chessvod.cut import cut
from chessvod.video import probe
from tests import fakevod


@pytest.fixture(scope="session")
def vod(tmp_path_factory):
    path = tmp_path_factory.mktemp("vod") / "stream.mp4"
    truth = fakevod.make(path)
    return path, truth


@pytest.fixture(scope="session")
def scanned(vod):
    path, _ = vod
    return games.scan(str(path))


def test_reads_the_starting_position_and_every_piece():
    rd = board.Reader()
    occ = rd.read(0, fakevod.draw(fakevod.start_position()))
    assert board.is_start(occ) and board.count(occ) == 32
    pos = fakevod.play(9, 5)[-1]
    occ = rd.read(1, fakevod.draw(pos))
    assert occ == sum(1 << (r * 8 + c) for r, c in pos)
    assert rd.read(2, fakevod.draw(None)) is None   # no board on screen


def test_start_position_reads_the_same_from_both_sides():
    assert board.is_start(board.START)
    one_off = board.START ^ (1 << 8)
    assert board.is_start(one_off) and not board.is_start(one_off ^ (1 << 20))


S = board.START


def moved(bits, frm, to):
    return (bits & ~(1 << frm)) | (1 << to)


def test_interruptions_only_end_a_game_when_no_move_follows():
    p1 = moved(S, 52, 36)              # e4-ish
    p2 = moved(p1, 12, 28)
    p3 = moved(p2, 62, 45)
    p4 = moved(p3 & ~(1 << 28), 36, 28)  # a capture
    covered = p2 | (1 << 40) | (1 << 41)  # an alert makes empty squares look busy
    samples = [(0, None), (2, S), (4, p1), (6, p2), (8, covered), (10, covered), (12, None),
               (14, p3), (16, p4), (18, p4), (20, p4 | (1 << 33) | (1 << 34)), (22, None), (24, S)]
    (g,) = games.segment(samples)
    assert g["first_change"] == 4 and g["last_change"] == 16 and g["changes"] == 4
    assert g["back"] == 20 and g["ended_by"] == "a new game started"


def test_aborted_games_and_unrelated_boards_are_not_games():
    p1 = moved(S, 52, 36)
    assert games.segment([(0, S), (2, p1), (4, moved(p1, 12, 28)), (6, S)]) == []   # 2 moves, then a new game
    far = sum(1 << k for k in range(0, 64, 3))   # some other position, no start before it
    assert games.segment([(0, None), (2, far), (4, far ^ 1), (6, far ^ 3)]) == []


def test_grouping_joins_short_games_and_drops_the_rest():
    def g(minutes):
        return {"cut": [0, minutes * 60]}
    videos, left = games.group([g(5), g(6), g(10), g(16), g(4), g(3)])
    assert videos == [[0, 1, 2], [3]] and left == [4, 5]
    videos, left = games.group([g(5), g(16), g(30)])
    assert videos == [[1], [2]] and left == [0]   # a short game before a long one is dropped


def test_scan_finds_every_move(vod, scanned):
    _, truth = vod
    found, _ = scanned
    assert len(found) == len(truth)   # the aborted game is left out
    for g, (first, last) in zip(found, truth):
        assert abs(g["first_move"] - first) <= 0.3 and abs(g["last_move"] - last) <= 0.3
        assert g["cut"][0] <= first - 5 and g["cut"][1] >= last + 2   # nothing of the game is cut off
    assert found[0]["cut"][1] <= truth[0][1] + 9   # the analysis after game A is left out


def test_cut_joins_games_and_reports_where_each_starts(vod, scanned, tmp_path):
    path, _ = vod
    found, _ = scanned
    spans = [found[0]["cut"], found[2]["cut"]]
    out = tmp_path / "joined.mp4"
    starts = cut(str(path), spans, out)
    total = probe(str(out))["duration"]
    expected = sum(e - s for s, e in spans)
    assert starts[0] == 0 and abs(starts[1] - (spans[0][1] - spans[0][0])) <= 2.5
    assert expected - 0.5 <= total <= expected + 5   # copying starts at the keyframe before: never shorter


def test_thumbnail_has_board_facecam_and_text():
    frame = fakevod.draw(fakevod.play(6, 7)[-1])
    big = np.repeat(np.repeat(frame, 2, axis=0), 2, axis=1)   # 1920x1080
    img = thumb.compose(big, [500, 80, 920], [1480, 40, 400, 240], [1640, 120, 50, 64], "Blunder!", "Ein Zug alles weg")
    assert img.size == (1280, 720)
    px = np.asarray(img)
    assert px[50:670, 630:1250].std() > 20     # the board is there
    assert px[40:230, 40:600].max() > 240      # and white text
