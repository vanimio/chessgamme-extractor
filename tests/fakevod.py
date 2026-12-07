"""A scripted chess stream for tests, with known game boundaries.

lobby | A: 12 moves, then analysis stepping back | lobby | B: 18 moves with a 30 s scene change
in the middle, then a result popup | lobby | C: aborted after 2 moves | D: 10 moves with an alert
over the board, until the video ends
"""
import random
import subprocess
from pathlib import Path

import cv2
import numpy as np

W, H, FPS = 960, 540, 4
BX, BY, BS = 250, 40, 460
LIGHT, DARK = (181, 217, 240), (99, 136, 181)


def start_position() -> dict:
    return {(r, c): ("b" if r < 2 else "w") for r in (0, 1, 6, 7) for c in range(8)}


def play(n: int, seed: int) -> list[dict]:
    """n moves from the start: positions after each move (captures now and then)."""
    rnd = random.Random(seed)
    pos, out, side = start_position(), [], "w"
    for k in range(n):
        mine = [s for s, col in pos.items() if col == side]
        theirs = [s for s, col in pos.items() if col != side]
        empty = [(r, c) for r in range(8) for c in range(8) if (r, c) not in pos]
        frm = rnd.choice(mine)
        to = rnd.choice(theirs) if k >= 4 and rnd.random() < 0.3 else rnd.choice(empty)  # no early captures
        pos = dict(pos)
        del pos[frm]
        pos[to] = side
        out.append(pos)
        side = "b" if side == "w" else "w"
    return out


def draw(pos: dict | None, popup: bool = False, alert: bool = False) -> np.ndarray:
    img = np.full((H, W, 3), (24, 26, 28), np.uint8)
    cv2.rectangle(img, (10, 40), (230, 500), (40, 43, 46), -1)
    for i in range(9):
        cv2.putText(img, f"{i + 1}. e4 e5", (20, 70 + 45 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1)
    cv2.rectangle(img, (740, 20), (940, 140), (70, 85, 100), -1)            # facecam
    cv2.ellipse(img, (840, 90), (24, 32), 0, 0, 360, (150, 170, 210), -1)
    if pos is None:  # lobby: no board
        cv2.putText(img, "Looking for an opponent...", (300, 270), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (220, 220, 220), 2)
        return img
    c = BS / 8
    for r in range(8):
        for q in range(8):
            x0, y0 = int(BX + q * c), int(BY + r * c)
            cv2.rectangle(img, (x0, y0), (int(BX + (q + 1) * c) - 1, int(BY + (r + 1) * c) - 1),
                          LIGHT if (r + q) % 2 == 0 else DARK, -1)
            if (r, q) in pos:
                centre = (int(x0 + c / 2), int(y0 + c / 2))
                cv2.circle(img, centre, int(c * 0.34), (240, 240, 240) if pos[(r, q)] == "w" else (30, 30, 30), -1)
                cv2.circle(img, centre, int(c * 0.34), (10, 10, 10), 2)
    if popup:
        cv2.rectangle(img, (BX + 60, BY + 120), (BX + BS - 60, BY + BS - 140), (250, 250, 250), -1)
        cv2.putText(img, "White won", (BX + 120, BY + 220), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (40, 40, 40), 3)
    if alert:  # a follower alert sliding over part of the board
        cv2.rectangle(img, (BX + 40, BY + 300), (BX + 330, BY + 380), (200, 60, 160), -1)
        cv2.putText(img, "new follower!", (BX + 60, BY + 350), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
    return img


def script() -> tuple[list[tuple[float, dict | None, bool]], list[tuple[float, float]]]:
    """Scenes as (until seconds, position, popup, alert), and the true (first move, last move) times."""
    s, t, truth = [], 0.0, []

    def hold(sec, pos, popup=False, alert=False):
        nonlocal t
        t += sec
        s.append((t, pos, popup, alert))

    hold(8, None)
    a = play(12, 1)
    hold(6, start_position())
    first = t
    for p in a:
        hold(2.5, p)
    truth.append((first, t - 2.5))
    hold(6, a[-1])
    for p in (a[-4], a[-7], a[-10]):  # analysis, stepping back
        hold(2, p)
    hold(4, None)
    b = play(18, 2)
    hold(4, start_position())
    first = t
    for k, p in enumerate(b):
        hold(2, p)
        if k == 8:
            hold(30, None)  # a scene change mid-game: the board is gone for 30 s
    truth.append((first, t - 2))
    hold(4, b[-1])
    hold(6, b[-1], popup=True)
    hold(4, None)
    hold(4, start_position())
    for p in play(2, 3):  # aborted
        hold(2, p)
    d = play(10, 4)
    hold(4, start_position())
    first = t
    for k, p in enumerate(d):
        hold(2, p)
        if k == 4:
            hold(6, p, alert=True)
    truth.append((first, t - 2))
    hold(12, d[-1])
    return s, truth


def make(out: Path) -> list[tuple[float, float]]:
    scenes, truth = script()
    raw = out.with_suffix(".avi")
    vw = cv2.VideoWriter(str(raw), cv2.VideoWriter_fourcc(*"MJPG"), FPS, (W, H))
    k = 0
    for until, pos, popup, alert in scenes:
        img = draw(pos, popup, alert)
        while k / FPS < until:
            vw.write(img)
            k += 1
    vw.release()
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-f", "lavfi", "-i", "sine=frequency=220",
                    "-c:v", "libx264", "-preset", "veryfast", "-g", str(2 * FPS), "-keyint_min", str(2 * FPS),
                    "-sc_threshold", "0", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)], check=True)
    raw.unlink()
    return truth


if __name__ == "__main__":
    import sys

    print(make(Path(sys.argv[1])))
