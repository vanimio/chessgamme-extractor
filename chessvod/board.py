"""Find the chess board in a frame and read which squares hold a piece.

The board finder looks for the biggest 8x8 checker pattern (adapted from the vertical layout in
vanimio/agentclip, MIT). Reading the board doesn't tell pieces apart: a square is either empty
(flat colour) or occupied (a piece's outline makes it busy). That is enough to see the starting
position, every move, and when pieces come back (analysis, a new game, a popup)."""
import numpy as np

SEARCH_W = 480   # the board is searched for at this width
READ_W = 960     # and read at this one

# Squares occupied in the starting position: the two back ranks on both sides. Bit r*8+c.
START = sum(1 << (r * 8 + c) for r in (0, 1, 6, 7) for c in range(8))


def _patch_means(ii: np.ndarray, xs: np.ndarray, ys: np.ndarray, size: int) -> np.ndarray:
    x0, y0 = xs.astype(int), ys.astype(int)
    x1, y1 = x0 + size, y0 + size
    return (ii[y1, x1] - ii[y0, x1] - ii[y1, x0] + ii[y0, x0]) / (size * size)


def alternation(g: np.ndarray, ii: np.ndarray, x: float, y: float, c: float) -> tuple[float, float]:
    """How clearly the 8x8 cells at (x, y) with cell size c alternate between two colours:
    (separation of the two groups in pooled standard deviations, their difference in grey)."""
    size = max(int(c * 0.14), 1)
    j, i = np.meshgrid(np.arange(8), np.arange(8))
    means = []
    for ox, oy in ((0.12, 0.12), (0.74, 0.12), (0.12, 0.74), (0.74, 0.74)):  # near the corners,
        xs, ys = x + (j + ox) * c, y + (i + oy) * c                            # where pieces rarely are
        if xs.min() < 0 or ys.min() < 0 or xs.max() + size >= g.shape[1] or ys.max() + size >= g.shape[0]:
            return 0.0, 0.0
        means.append(_patch_means(ii, xs, ys, size))
    cell = np.median(means, axis=0)
    odd = (i + j) % 2 == 1
    a, b = cell[~odd], cell[odd]
    diff = abs(a.mean() - b.mean())
    return float(diff / np.sqrt((a.var() + b.var()) / 2 + 4.0)), float(diff)


def _snap(profile: np.ndarray, start: float, c: float) -> tuple[float, float]:
    """Fine-tune where the inner grid lines sit, from a profile of edge strength."""
    best = (-1.0, start, c)
    for cc in np.arange(c - 1.0, c + 1.01, 0.25):
        for x0 in np.arange(start - c / 2, start + c / 2 + 0.01, 0.5):
            pos = x0 + cc * np.arange(1, 8)
            if pos.min() < 0 or pos.max() >= len(profile) - 1:
                continue
            v = np.interp(pos, np.arange(len(profile)), profile).sum()
            if v > best[0]:
                best = (v, x0, cc)
    return best[1], best[2]


def find(gray: np.ndarray) -> list[float] | None:
    """The biggest 8x8 checker pattern in a grey frame, as [x, y, size] in that frame's pixels."""
    import cv2

    k = gray.shape[1] / SEARCH_W
    g = cv2.GaussianBlur(cv2.resize(gray, (SEARCH_W, round(gray.shape[0] / k))).astype(np.float32), (3, 3), 0)
    hh, ww = g.shape
    best = None
    for c in range(max(6, int(hh * 0.3 / 8)), int(hh / 8) + 2):
        # On a board, the cell one step right or down has the other colour, the one diagonally
        # across the same colour. Averaged over 7x7 cells, flat UI and moving video score low.
        base = g[:-c, :-c]
        m = np.minimum(np.abs(base - g[:-c, c:]), np.abs(base - g[c:, :-c])) - np.abs(base - g[c:, c:])
        span = 7 * c
        if m.shape[0] <= span or m.shape[1] <= span:
            continue
        ii = cv2.integral(m)
        win = ii[span:, span:] - ii[:-span, span:] - ii[span:, :-span] + ii[:-span, :-span]
        y, x = np.unravel_index(int(np.argmax(win)), win.shape)
        score = win[y, x] / (span * span)
        if best is None or score > best[0]:
            best = (score, float(x), float(y), float(c))
    if not best or best[0] < 8:
        return None
    _, x, y, c = best
    gx = np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3))
    gy = np.abs(cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3))
    rows = slice(int(max(y, 0)), int(min(y + 8 * c, hh)))
    cols = slice(int(max(x, 0)), int(min(x + 8 * c, ww)))
    x, cx = _snap(gx[rows].sum(axis=0), x, c)
    y, cy = _snap(gy[:, cols].sum(axis=1), y, c)
    c = (cx + cy) / 2
    sep, diff = alternation(g, cv2.integral(g), x, y, c)
    if sep < 2.5 or diff < 18:
        return None
    return [x * k, y * k, 8 * c * k]


def still_there(gray: np.ndarray, box: list[float]) -> bool:
    """Whether the board is still where it was: its cells alternate as before."""
    import cv2

    sep, diff = alternation(gray.astype(np.float32), cv2.integral(gray.astype(np.float32)),
                            box[0], box[1], box[2] / 8)
    return sep >= 2.0 and diff >= 15


def occupancy(img: np.ndarray, box: list[float], diff: float = 30.0, share: float = 0.12) -> int | None:
    """Which squares hold a piece, as 64 bits (bit r*8+c, r counted from the top of the screen),
    or None when the board can't be read. `img` is a colour frame (BGR).

    Each square is compared with its own corners, where pieces rarely reach: a square counts as
    occupied when enough of its middle differs in colour from them. Comparing with its own
    corners keeps last-move highlights and wooden board textures from looking like pieces."""
    c = box[2] / 8
    if box[0] < 0 or box[1] < 0 or box[0] + box[2] + 1 >= img.shape[1] or box[1] + box[2] + 1 >= img.shape[0]:
        return None
    f = img.astype(np.int16)
    cs = max(int(c * 0.12), 1)
    lo, hi = int(c * 0.25), int(c * 0.75)
    bits = 0
    for r in range(8):
        for q in range(8):
            x0, y0 = int(box[0] + q * c), int(box[1] + r * c)
            corners = [f[y0 + oy:y0 + oy + cs, x0 + ox:x0 + ox + cs].reshape(-1, 3).mean(axis=0)
                       for ox, oy in ((int(c * 0.05),) * 2, (int(c * 0.83), int(c * 0.05)),
                                      (int(c * 0.05), int(c * 0.83)), (int(c * 0.83),) * 2)]
            ref = np.median(corners, axis=0)
            middle = f[y0 + lo:y0 + hi, x0 + lo:x0 + hi]
            if (np.abs(middle - ref).max(axis=2) > diff).mean() > share:
                bits |= 1 << (r * 8 + q)
    return bits


def count(bits: int) -> int:
    return bin(bits).count("1")


def is_start(bits: int | None) -> bool:
    """The starting position, from either side, with at most one square misread."""
    return bits is not None and count(bits ^ START) <= 1


class Reader:
    """Reads the board frame after frame, finding it again when it moves or disappears."""

    def __init__(self, retry: float = 5.0):
        self.box: list[float] | None = None
        self.retry = retry
        self.tried = -1e9

    def read(self, t: float, img: np.ndarray) -> int | None:
        """The occupancy in a colour frame (BGR) at t seconds, or None."""
        import cv2

        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        if self.box is not None and not still_there(gray, self.box):
            self.box = None
        if self.box is None:
            if t - self.tried < self.retry:
                return None
            self.tried = t
            self.box = find(gray)
            if self.box is None:
                return None
        return occupancy(img, self.box)
