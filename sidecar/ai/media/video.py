"""Video footage from YouTube via yt-dlp, for experiments: low resolution and short sections only.

- search(): YouTube search (flat, fast), filtered to normal-length videos.
- download_clip(): only `length` seconds, taken around the video's "most replayed" peak when YouTube
  has that data (skips intros and logos), at most `max_height` pixels tall, H.264 preferred.

Downloading may break YouTube's terms and other people's footage is copyrighted: each clip keeps its
source and license so the user can tell what is safe to publish.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "sidecar" / ".tools"
EXE = ".exe" if sys.platform == "win32" else ""


def _ensure_tools() -> str:
    """yt-dlp needs ffmpeg *and* ffprobe on PATH for section downloads; the project ships both via npm.
    Hard links into one folder (no copies), put on PATH for this process."""
    TOOLS.mkdir(parents=True, exist_ok=True)
    plat = {"win32": "win32-x64", "darwin": "darwin-arm64" if os.uname().machine == "arm64" else "darwin-x64"}.get(sys.platform, "linux-x64") if sys.platform != "win32" else "win32-x64"
    for name, src in (
        (f"ffmpeg{EXE}", ROOT / "node_modules" / "ffmpeg-static" / f"ffmpeg{EXE}"),
        (f"ffprobe{EXE}", ROOT / "node_modules" / "@ffprobe-installer" / plat / f"ffprobe{EXE}"),
    ):
        dst = TOOLS / name
        if not dst.exists() and src.exists():
            try:
                os.link(src, dst)
            except OSError:
                import shutil

                shutil.copy2(src, dst)
    if str(TOOLS) not in os.environ.get("PATH", ""):
        os.environ["PATH"] = str(TOOLS) + os.pathsep + os.environ.get("PATH", "")
    return str(TOOLS)


def frames(path: str, times: list[float], width: int = 640) -> list[tuple[float, str]]:
    """JPEG frames (base64) from a local clip at the given times, for the vision checks."""
    import base64
    import subprocess

    tools = _ensure_tools()
    out: list[tuple[float, str]] = []
    for t in times:
        r = subprocess.run(
            [str(Path(tools) / f"ffmpeg{EXE}"), "-v", "error", "-ss", f"{t:.2f}", "-i", path, "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "4", "-f", "image2", "pipe:1"],
            capture_output=True,
            timeout=30,
            creationflags=0x08000000 if sys.platform == "win32" else 0,  # no console window
        )
        if r.returncode == 0 and r.stdout:
            out.append((t, base64.b64encode(r.stdout).decode()))
    return out


def frames_every(path: str, step: float = 1.0, width: int = 320) -> list[tuple[float, "object"]]:
    """All frames at `step`-second intervals in one ffmpeg pass (PIL images), for CLIP scoring."""
    import io
    import subprocess

    from PIL import Image

    tools = _ensure_tools()
    r = subprocess.run(
        [str(Path(tools) / f"ffmpeg{EXE}"), "-v", "error", "-i", path, "-vf", f"fps={1 / step:.4f},scale={width}:-2", "-q:v", "5", "-f", "image2pipe", "-c:v", "mjpeg", "pipe:1"],
        capture_output=True,
        timeout=180,
        creationflags=0x08000000 if sys.platform == "win32" else 0,
    )
    data, out, i = r.stdout, [], 0
    # Split the MJPEG stream on JPEG start/end markers.
    while True:
        a = data.find(b"\xff\xd8", i)
        if a < 0:
            break
        b = data.find(b"\xff\xd9", a)
        if b < 0:
            break
        try:
            out.append((len(out) * step + step / 2, Image.open(io.BytesIO(data[a : b + 2])).convert("RGB")))
        except Exception:
            pass
        i = b + 2
    return out


def gray_frames(path: str, fps: float = 10.0, ss: float | None = None, t: float | None = None, size: tuple[int, int] = (64, 36)):
    """Tiny grayscale frames as a float32 array [n, h*w], one ffmpeg pass: for frame alignment, motion and cut detection."""
    import subprocess

    import numpy as np

    tools = _ensure_tools()
    w, h = size
    trim = ([*(["-ss", f"{ss:.3f}"] if ss is not None else [])], [*(["-t", f"{t:.3f}"] if t is not None else [])])
    r = subprocess.run(
        [str(Path(tools) / f"ffmpeg{EXE}"), "-v", "error", *trim[0], "-i", path, *trim[1], "-an", "-vf", f"fps={fps},scale={w}:{h},format=gray", "-f", "rawvideo", "pipe:1"],
        capture_output=True,
        timeout=120,
        creationflags=0x08000000 if sys.platform == "win32" else 0,
    )
    data = np.frombuffer(r.stdout, dtype=np.uint8)
    n = len(data) // (w * h)
    return data[: n * w * h].reshape(n, w * h).astype(np.float32)


def download_section(video: dict, start: float, length: float, max_height: int = 480) -> dict:
    """Download [start, start+length] of a video (picture only: films make their own sound). Returns the local file and provenance."""
    import yt_dlp
    from yt_dlp.utils import download_range_func

    tools = _ensure_tools()
    out_dir = Path(tempfile.mkdtemp(prefix="lr-clip-"))
    h = int(max_height)
    opts = {
        "format": f"bv*[height<={h}][vcodec^=avc1]/bv*[height<={h}]/b[height<={h}]",
        "merge_output_format": "mp4",
        "outtmpl": str(out_dir / "%(id)s.%(ext)s"),
        "download_ranges": download_range_func(None, [(start, start + length)]),
        "ffmpeg_location": tools,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
    }
    with yt_dlp.YoutubeDL(opts) as y:
        info = y.extract_info(video["url"], download=True)
    files = [f for f in out_dir.iterdir() if f.suffix in (".mp4", ".webm", ".mkv")]
    if not files:
        raise RuntimeError("download produced no file")
    lic = (info or {}).get("license") or ""
    cc = "creative commons" in lic.lower()
    title = ((info or {}).get("title") or video["title"])[:70]
    channel = (info or {}).get("channel") or video["channel"]
    return {
        "path": str(files[0]),
        "dir": str(out_dir),
        "start": round(start, 2),
        "title": title,
        "license": "CC BY (YouTube)" if cc else "YouTube standard license",
        "credit": f'Footage: "{title}" by {channel}' + (", CC BY, via YouTube" if cc else ", YouTube"),
        "source": video["url"] + f"&t={int(start)}",
    }


def search(query: str, n: int = 8, max_minutes: int = 40) -> list[dict]:
    import yt_dlp

    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True}) as y:
        r = y.extract_info(f"ytsearch{n + 4}:{query}", download=False) or {}
    out = []
    for e in r.get("entries") or []:
        d = e.get("duration") or 0
        if not e.get("id") or d < 8 or d > max_minutes * 60:
            continue
        out.append({
            "id": e["id"], "title": e.get("title") or "", "channel": e.get("channel") or e.get("uploader") or "",
            "duration": d, "url": f"https://www.youtube.com/watch?v={e['id']}", "thumb": f"https://i.ytimg.com/vi/{e['id']}/hqdefault.jpg",
        })
        if len(out) >= n:
            break
    return out


def download_clip(video: dict, length: float = 12, max_height: int = 480) -> dict:
    """Download `length` seconds around the most-replayed moment. Returns the local file and provenance."""
    import yt_dlp
    from yt_dlp.utils import download_range_func

    tools = _ensure_tools()
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True}) as y:
        info = y.extract_info(video["url"], download=False)
    dur = float(info.get("duration") or video.get("duration") or 60)
    heat = info.get("heatmap") or []
    # Skip the first and last 5%: intros, logos, end screens often top the replay chart.
    heat = [h for h in heat if dur * 0.05 < h["start_time"] < dur * 0.92]
    start = (max(heat, key=lambda h: h["value"])["start_time"] - length * 0.25) if heat else dur * 0.3
    start = max(0.0, min(start, max(0.0, dur - length - 1)))
    out_dir = Path(tempfile.mkdtemp(prefix="lr-clip-"))
    h = int(max_height)
    opts = {
        "format": f"bv*[height<={h}][vcodec^=avc1]+ba/bv*[height<={h}]+ba/b[height<={h}]",  # video + its audio (engine sound), merged
        "merge_output_format": "mp4",
        "outtmpl": str(out_dir / "%(id)s.%(ext)s"),
        "download_ranges": download_range_func(None, [(start, start + length)]),
        "ffmpeg_location": tools,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
    }
    with yt_dlp.YoutubeDL(opts) as y:
        y.download([video["url"]])
    files = [f for f in out_dir.iterdir() if f.suffix in (".mp4", ".webm", ".mkv")]
    if not files:
        raise RuntimeError("download produced no file")
    lic = info.get("license") or ""
    cc = "creative commons" in lic.lower()
    title = (info.get("title") or video["title"])[:70]
    channel = info.get("channel") or video["channel"]
    return {
        "path": str(files[0]),
        "start": round(start, 2),
        "title": title,
        "license": "CC BY (YouTube)" if cc else "YouTube standard license",
        "credit": f'Footage: "{title}" by {channel}' + (", CC BY, via YouTube" if cc else ", YouTube"),
        "source": video["url"] + f"&t={int(start)}",
    }
