"""Cutting games out of the VOD with ffmpeg and joining them."""
import shutil
import subprocess
from pathlib import Path

from chessvod.video import probe


def stamp(t: float) -> str:
    t = int(round(t))
    return f"{t // 3600}:{t // 60 % 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60:02d}:{t % 60:02d}"


def cut(src: str, spans: list[list[float]], out: Path, reencode: bool = False, enc: str = "libx264") -> list[float]:
    """Cut each [start, end] span out of src and join them into out. Returns where each span
    starts in out, in seconds.

    By default the streams are copied: fast and lossless, and the cut starts at the keyframe just
    before each start, so it only ever begins a little earlier, never later. `reencode` cuts on
    the exact frame instead, at the cost of time and a generation of quality."""
    tmp = out.parent / f".{out.stem}-parts"
    tmp.mkdir(parents=True, exist_ok=True)
    parts, starts, pos = [], [], 0.0
    if reencode:
        quality = ["-preset", "p5", "-cq", "19"] if enc.endswith("nvenc") else ["-preset", "veryfast", "-crf", "18"]
        codec = ["-c:v", enc, *quality, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"]
    else:
        codec = ["-c", "copy", "-avoid_negative_ts", "make_zero"]
    for k, (s, e) in enumerate(spans):
        part = tmp / f"{k:02d}{out.suffix}"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{s:.3f}", "-to", f"{e:.3f}", "-i", src,
                        "-map", "0:v:0", "-map", "0:a:0?", *codec, str(part)], check=True)
        parts.append(part)
        starts.append(round(pos, 2))
        pos += probe(str(part))["duration"]
    if len(parts) == 1:
        shutil.move(parts[0], out)
    else:
        listing = tmp / "parts.txt"
        listing.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
                        "-c", "copy", "-movflags", "+faststart", str(out)], check=True)
    shutil.rmtree(tmp, ignore_errors=True)
    return starts
