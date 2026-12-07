"""Thumbnails: a frame from the video rebuilt as facecam + board + big text, 1280x720.

The face is found with YuNet and the facecam as the straight-edged box around it (both adapted
from the vertical layout in vanimio/agentclip, MIT); the board as in chessvod.board."""
import urllib.request
from pathlib import Path

import numpy as np

from chessvod import board, video

W, H = 1280, 720
DETECT_W = 960
YUNET = "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
FONTS = ["C:/Windows/Fonts/impact.ttf", "C:/Windows/Fonts/arialbd.ttf", "/System/Library/Fonts/Supplemental/Impact.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"]
ACCENT = (255, 212, 0)


def face_model() -> Path:
    model = Path.home() / ".cache" / "chessvod" / "yunet.onnx"
    if not model.exists():
        model.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(YUNET, model)
    return model


def find_face(frames: list[np.ndarray], avoid=None) -> list[float] | None:
    """The face seen in most frames as the median [x, y, w, h], or None. Faces on the board don't count."""
    import cv2

    h, w = frames[0].shape[:2]
    det = cv2.FaceDetectorYN.create(str(face_model()), "", (w, h), 0.7)
    seen = []
    for k, f in enumerate(frames):
        found = det.detect(f)[1]
        for x, y, fw, fh in (found[:, :4] if found is not None else []):
            cx, cy = x + fw / 2, y + fh / 2
            if avoid and avoid[0] <= cx <= avoid[0] + avoid[2] and avoid[1] <= cy <= avoid[1] + avoid[2]:
                continue
            seen.append((k, x, y, fw, fh))
    groups: list[list[tuple]] = []
    for d in seen:
        cx = d[1] + d[3] / 2
        for g in groups:
            if abs(np.median([q[1] + q[3] / 2 for q in g]) - cx) < 0.08 * w:
                g.append(d)
                break
        else:
            groups.append([d])
    best = max(groups, key=lambda g: len({q[0] for q in g}), default=None)
    if not best:
        return None
    return [float(np.median([q[i] for q in best])) for i in range(1, 5)]


def _lines(cons: np.ndarray, lo: int, hi: int, nearest_first: bool) -> list[int]:
    idx = [p for p in range(max(lo, 0), min(hi, len(cons))) if cons[p] >= 0.8]
    merged = []
    for p in idx:
        if merged and p - merged[-1][-1] <= 2:
            merged[-1].append(p)
        else:
            merged.append([p])
    return sorted([max(run, key=lambda q: cons[q]) for run in merged], reverse=nearest_first)


def find_cam(frames: list[np.ndarray], face: list[float], avoid=None) -> list[float]:
    """The facecam: the straight-edged box around the face, or a box estimated from the face."""
    import cv2

    h, w = frames[0].shape[:2]
    grays = [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32) for f in frames]
    gx = np.median([np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)) for g in grays], axis=0)
    gy = np.median([np.abs(cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)) for g in grays], axis=0)
    t = 60.0
    fx, fy, fw, fh = face
    vy = slice(int(max(fy - 0.8 * fh, 0)), int(min(fy + 1.8 * fh, h)))
    hx = slice(int(max(fx - 0.8 * fw, 0)), int(min(fx + 1.8 * fw, w)))
    col, row = (gx[vy] > t).mean(axis=0), (gy[:, hx] > t).mean(axis=1)
    lefts = _lines(col, 1, int(fx - 0.3 * fw), True)[:4] + [0]
    rights = _lines(col, int(fx + 1.3 * fw), w - 1, False)[:4] + [w]
    tops = _lines(row, 1, int(fy - 0.3 * fh), True)[:4] + [0]
    bottoms = _lines(row, int(fy + 1.3 * fh), h - 1, False)[:4] + [h]

    def support(x0, y0, x1, y1) -> float:
        sides = []
        if x0 > 0:
            sides.append((gx[y0:y1, max(x0 - 1, 0):x0 + 2].max(axis=1) > t).mean())
        if x1 < w:
            sides.append((gx[y0:y1, x1 - 2:x1 + 1].max(axis=1) > t).mean())
        if y0 > 0:
            sides.append((gy[max(y0 - 1, 0):y0 + 2, x0:x1].max(axis=0) > t).mean())
        if y1 < h:
            sides.append((gy[y1 - 2:y1 + 1, x0:x1].max(axis=0) > t).mean())
        return min(sides) if sides else 1.0

    best = None
    for x0 in lefts:
        for x1 in rights:
            for y0 in tops:
                for y1 in bottoms:
                    bw, bh = x1 - x0, y1 - y0
                    if not (0.75 <= bw / bh <= 2.4 and 0.08 <= fw / bw <= 0.65 and 0.1 <= fh / bh <= 0.8):
                        continue
                    if avoid and x0 < avoid[0] + avoid[2] and avoid[0] < x1 and y0 < avoid[1] + avoid[2] and avoid[1] < y1:
                        continue
                    s = support(x0, y0, x1, y1)
                    if s >= 0.6 and (best is None or (round(s, 1), -bw * bh) > best[0]):
                        best = ((round(s, 1), -bw * bh), [x0, y0, bw, bh])
    if best:
        x0, y0, bw, bh = best[1]
        ins = 0.04
        return [x0 + bw * ins * (x0 > 0), y0 + bh * ins * (y0 > 0),
                bw * (1 - ins * ((x0 > 0) + (x0 + bw < w))), bh * (1 - ins * ((y0 > 0) + (y0 + bh < h)))]
    bw = min(4.2 * fw, w)
    bh = min(bw / 1.6, h)
    return [min(max(fx + fw / 2 - bw / 2, 0), w - bw), min(max(fy + fh / 2 - 0.42 * bh, 0), h - bh), bw, bh]


def _fit_crop(box, face, aspect: float, w: int, h: int) -> list[float]:
    """The part of box with the given width/height ratio, centred on the face."""
    x, y, bw, bh = box
    fx, fy = (face[0] + face[2] / 2, face[1] + face[3] / 2) if face else (x + bw / 2, y + bh / 2)
    if bw / bh > aspect:
        cw = bh * aspect
        return [min(max(fx - cw / 2, x), x + bw - cw), y, cw, bh]
    ch = bw / aspect
    return [x, min(max(fy - 0.45 * ch, y), y + bh - ch), bw, ch]


def _font(size: int):
    from PIL import ImageFont

    for f in FONTS:
        if Path(f).exists():
            return ImageFont.truetype(f, size)
    return ImageFont.load_default(size)


def _wrap(draw, text: str, size: int, width: int) -> list[str]:
    words, lines = text.split(), []
    for word in words:
        if lines and draw.textlength(f"{lines[-1]} {word}", font=_font(size)) <= width:
            lines[-1] += f" {word}"
        else:
            lines.append(word)
    return lines


def _text(draw, text: str, accent: str, box: tuple[int, int, int, int]):
    """Big outlined text, as large as fits in box; the accent line in yellow below it."""
    x0, y0, x1, y1 = box
    rows = [(t, (255, 255, 255)) for t in [text.upper()] if t] + [(t, ACCENT) for t in [accent.upper()] if t]
    for size in range(150, 20, -4):
        lines = [(ln, col) for t, col in rows for ln in _wrap(draw, t, size, x1 - x0)]
        lh = int(size * 1.08)
        if len(lines) * lh <= y1 - y0 and all(draw.textlength(ln, font=_font(size)) <= x1 - x0 for ln, _ in lines):
            break
    font, y = _font(size), y0
    for ln, col in lines:
        draw.text((x0, y), ln, font=font, fill=col, stroke_width=max(size // 14, 3), stroke_fill=(0, 0, 0))
        y += lh


def compose(img: np.ndarray, board_box, cam_box, face, text: str, accent: str = ""):
    """The thumbnail from a full-size frame (BGR) and boxes in its pixels. Returns a PIL image."""
    import cv2
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

    h, w = img.shape[:2]
    rgb = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    k = max(W / w, H / h)
    bg = rgb.resize((int(w * k) + 1, int(h * k) + 1)).crop((0, 0, W, H))
    canvas = ImageEnhance.Brightness(bg.filter(ImageFilter.GaussianBlur(18))).enhance(0.45)
    draw = ImageDraw.Draw(canvas)

    def paste(region, size, at):
        x, y, rw, rh = [int(v) for v in region]
        tile = rgb.crop((x, y, x + rw, y + rh)).resize(size)
        draw.rectangle((at[0] - 6, at[1] - 6, at[0] + size[0] + 5, at[1] + size[1] + 5), fill=(255, 255, 255))
        canvas.paste(tile, at)

    if board_box:
        m = board_box[2] * 0.02
        x0, y0 = max(board_box[0] - m, 0), max(board_box[1] - m, 0)
        side = min(board_box[2] + 2 * m, w - x0, h - y0)
        paste([x0, y0, side, side], (620, 620), (630, 50))
    if cam_box:
        paste(_fit_crop(cam_box, face, 560 / 430, w, h), (560, 430), (40, 260))
        _text(draw, text, accent, (40, 25, 600, 235))
    else:
        _text(draw, text, accent, (40, 60, 600, 660))
    return canvas


def detect(path: str, t: float) -> tuple[np.ndarray | None, list | None, list | None, list | None]:
    """A full-size frame at t, and the board, facecam and face in its pixels (each may be None)."""
    import cv2

    img = video.frame(path, t)
    if img is None:
        return None, None, None, None
    k = img.shape[1] / DETECT_W
    small = lambda f: cv2.resize(f, (DETECT_W, round(f.shape[0] / k)))  # noqa: E731
    near = [small(f) for f in (video.frame(path, t + d) for d in (-2, -1, 0, 1, 2)) if f is not None]
    found = board.find(cv2.cvtColor(near[2] if len(near) > 2 else small(img), cv2.COLOR_BGR2GRAY))
    try:
        face = find_face(near, avoid=found)
    except OSError as err:  # the face model couldn't be downloaded: board and text only
        print(f"no face detection ({err}); the thumbnail gets the board and the text")
        face = None
    cam = find_cam(near, face, avoid=found) if face else None
    up = lambda b: [v * k for v in b] if b else None  # noqa: E731
    return img, up(found), up(cam), up(face)


def make(path: str, t: float, text: str, out: Path, accent: str = "") -> Path:
    img, board_box, cam_box, face = detect(path, t)
    if img is None:
        raise SystemExit(f"no frame at {t:.1f} s")
    compose(img, board_box, cam_box, face, text, accent).save(out, quality=92)
    return out


def sheet(path: str, times: list[tuple[str, float]], out: Path) -> Path:
    """Candidate frames side by side, labelled, to choose a thumbnail from."""
    import cv2
    from PIL import Image, ImageDraw

    tiles = []
    for label, t in times:
        img = video.frame(path, t)
        if img is None:
            continue
        tile = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)).resize((640, 360))
        d = ImageDraw.Draw(tile)
        d.rectangle((0, 0, 640, 40), fill=(0, 0, 0))
        d.text((10, 6), f"{label}", font=_font(26), fill=(255, 255, 255))
        tiles.append(tile)
    cols = 2 if len(tiles) <= 8 else 3
    grid = Image.new("RGB", (640 * cols, 360 * ((len(tiles) + cols - 1) // cols)), (0, 0, 0))
    for i, tile in enumerate(tiles):
        grid.paste(tile, ((i % cols) * 640, (i // cols) * 360))
    grid.save(out, quality=88)
    return out
