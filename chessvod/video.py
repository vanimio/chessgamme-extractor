"""Reading frames from the VOD with ffmpeg."""
import json
import queue
import re
import subprocess
import threading

import numpy as np

from chessvod.board import READ_W


def probe(path: str) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-of", "json", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,r_frame_rate:format=duration:format_tags=creation_time", path],
                         capture_output=True, check=True, text=True).stdout
    info = json.loads(out)
    v = info["streams"][0]
    return {"width": int(v["width"]), "height": int(v["height"]),
            "duration": float(info["format"]["duration"]),
            "created": info["format"].get("tags", {}).get("creation_time")}


def _size(info: dict) -> tuple[int, int]:
    h = round(info["height"] * READ_W / info["width"] / 2) * 2
    return READ_W, h


def keyframes(path: str, info: dict | None = None):
    """Every keyframe as (seconds, colour frame READ_W wide, BGR). Decoding only keyframes is many times
    faster than decoding everything; Twitch VODs have one every 2 seconds."""
    info = info or probe(path)
    w, h = _size(info)
    proc = subprocess.Popen(["ffmpeg", "-v", "info", "-nostats", "-skip_frame", "nokey", "-i", path,
                             "-an", "-vf", f"scale={w}:{h},format=bgr24,showinfo", "-fps_mode", "passthrough",
                             "-f", "rawvideo", "-"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    times: queue.Queue = queue.Queue()

    def stamps():
        for line in proc.stderr:
            m = re.search(rb"pts_time:\s*([\d.]+)", line)
            if m and b"showinfo" in line:
                times.put(float(m.group(1)))
        times.put(None)

    threading.Thread(target=stamps, daemon=True).start()
    n = w * h * 3
    try:
        while True:
            buf = proc.stdout.read(n)
            if len(buf) < n:
                break
            t = times.get()
            if t is None:
                break
            yield t, np.frombuffer(buf, np.uint8).reshape(h, w, 3)
    finally:
        proc.kill()
        proc.stdout.close()
        proc.wait()


def window(path: str, start: float, end: float, fps: float = 4.0, info: dict | None = None):
    """Frames from start to end at a steady rate, as (seconds, colour frame READ_W wide, BGR)."""
    info = info or probe(path)
    w, h = _size(info)
    start = max(start, 0.0)
    proc = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-i", path,
                             "-an", "-vf", f"fps={fps},scale={w}:{h},format=bgr24", "-f", "rawvideo", "-"],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    n, k = w * h * 3, 0
    try:
        while len(buf := proc.stdout.read(n)) == n:
            yield start + k / fps, np.frombuffer(buf, np.uint8).reshape(h, w, 3)
            k += 1
    finally:  # also when the caller stops early
        proc.kill()
        proc.stdout.close()
        proc.wait()


def frame(path: str, t: float) -> np.ndarray | None:
    """One full-size colour frame (BGR) at t seconds."""
    import cv2

    cap = cv2.VideoCapture(path)
    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
    ok, img = cap.read()
    cap.release()
    return img if ok else None
