#!/usr/bin/env python3
"""Download one or more YouTube videos as local MP4 files.

Wraps yt-dlp with the environment-specific fixes discovered in practice:
automatic local-proxy detection, YouTube anti-bot bypass (android client),
download-archive based deduplication, and ffprobe validation after download.

Usage:
    python download_youtube.py URL [URL ...] [options]

Examples:
    python download_youtube.py https://www.youtube.com/watch?v=xxxx
    python download_youtube.py ID1 ID2 ID3 --output-dir D:/videos
    python download_youtube.py URL1 URL2 --proxy http://127.0.0.1:7890
    python download_youtube.py URL --info-only
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from typing import Optional

YTDLP = shutil.which("yt-dlp") or "yt-dlp"
FFPROBE = shutil.which("ffprobe") or "ffprobe"

# Client workaround: web/mweb/tv/ios often return "This video is not available"; android works.
CLIENT = ["--extractor-args", "youtube:player_client=android"]

# Local proxy ports to probe, in priority order (Clash-style proxies are common on 7890).
PROXY_CANDIDATES = [
    "http://127.0.0.1:7890",
    "http://127.0.0.1:7897",
    "http://127.0.0.1:10809",
    "http://127.0.0.1:1080",
    "http://127.0.0.1:33210",
]
TEST_URL = "https://www.youtube.com"


def log(msg: str) -> None:
    print(msg, flush=True)


def test_proxy(proxy: Optional[str], timeout: float = 5.0) -> bool:
    """Return True when YouTube is reachable via proxy, or directly if proxy is None."""
    handler = (
        urllib.request.ProxyHandler({"http": proxy, "https": proxy})
        if proxy
        else urllib.request.ProxyHandler({})
    )
    opener = urllib.request.build_opener(handler)
    try:
        resp = opener.open(TEST_URL, timeout=timeout)
        return getattr(resp, "status", 0) == 200
    except Exception:
        return False


def detect_proxy(explicit: Optional[str], no_proxy: bool) -> Optional[str]:
    """Pick the first working proxy, or None for a direct connection."""
    if explicit:
        return explicit if test_proxy(explicit) else None
    if no_proxy:
        return None
    env_proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    candidates = list(PROXY_CANDIDATES)
    if env_proxy and env_proxy not in candidates:
        candidates.append(env_proxy)
    for proxy in candidates:
        if test_proxy(proxy):
            log(f"[proxy] Using {proxy}")
            return proxy
    log("[proxy] No local proxy responded; falling back to direct connection")
    return None


def build_env(proxy: Optional[str]) -> dict:
    """Build a subprocess env where proxy variables match the chosen route."""
    env = os.environ.copy()
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
        env.pop(key, None)
    if proxy:
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            env[key] = proxy
    return env


def normalize_url(raw: str) -> str:
    """Accept full URLs, youtu.be links, or bare 11-character video IDs."""
    s = raw.strip()
    if s.startswith("http://") or s.startswith("https://"):
        return s
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", s):
        return f"https://www.youtube.com/watch?v={s}"
    return s


def get_info(url: str, env: dict) -> Optional[dict]:
    """Fetch video metadata without downloading."""
    cmd = [YTDLP, "--no-warnings", *CLIENT, "--dump-single-json", "--skip-download", url]
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if proc.returncode != 0 or not proc.stdout.strip():
        log(f"[error] Cannot read info for {url}: {proc.stderr.strip()[-400:]}")
        return None
    try:
        return json.loads(proc.stdout.strip().splitlines()[-1])
    except Exception as exc:
        log(f"[error] Invalid metadata for {url}: {exc}")
        return None


def sanitized_title(title: str) -> str:
    """Mirror yt-dlp's Windows filename sanitization (illegal chars -> fullwidth)."""
    trans = str.maketrans(
        {":": "：", "?": "？", "*": "＊", "|": "｜", "<": "＜", ">": "＞", '"': "＂", "/": "／", "\\": "＼"}
    )
    return title.translate(trans)


def find_output(title: str, output_dir: str) -> Optional[str]:
    """Locate the downloaded file by title, tolerating Windows fullwidth chars."""
    for base in dict.fromkeys([title, sanitized_title(title)]):
        for ext in ("mp4", "mkv", "webm", "mov"):
            path = os.path.join(output_dir, f"{base}.{ext}")
            if os.path.isfile(path):
                return path
    return None


def verify(path: Optional[str]) -> dict:
    """Use ffprobe to confirm the file is complete and readable."""
    if not path or not os.path.isfile(path):
        return {"ok": False, "error": "file not found"}
    cmd = [
        FFPROBE, "-v", "error",
        "-show_entries", "format=duration,size",
        "-show_entries", "stream=codec_name,width,height",
        "-of", "json", path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        return {"ok": False, "error": proc.stderr.strip()[-200:]}
    try:
        data = json.loads(proc.stdout)
        fmt = data["format"]
        video = next((s for s in data["streams"] if s.get("width")), {})
        return {
            "ok": True,
            "duration": round(float(fmt.get("duration", 0)), 1),
            "size": int(fmt.get("size", 0)),
            "codec": video.get("codec_name"),
            "width": video.get("width"),
            "height": video.get("height"),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def download(url: str, output_dir: str, env: dict, archive: str, fmt: str, merge: str) -> bool:
    """Run yt-dlp with dedup archive and merged MP4 output."""
    template = os.path.join(output_dir, "%(title)s.%(ext)s")
    cmd = [
        YTDLP, "--no-warnings", *CLIENT,
        "-f", fmt, "--merge-output-format", merge,
        "--download-archive", archive,
        "-o", template, url,
    ]
    log(f"[download] {url}")
    return subprocess.run(cmd, env=env).returncode == 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Download YouTube videos as local MP4 files.")
    ap.add_argument("urls", nargs="+", help="YouTube URLs, youtu.be links, or 11-char video IDs")
    ap.add_argument("--output-dir", default="downloads", help="Output directory (default: ./downloads)")
    ap.add_argument("--proxy", help="Force a proxy, e.g. http://127.0.0.1:7890")
    ap.add_argument("--no-proxy", action="store_true", help="Skip proxy detection and connect directly")
    ap.add_argument("--format", default="bv*+ba/b", help="yt-dlp format selector")
    ap.add_argument("--merge-format", default="mp4", help="Container for merged streams")
    ap.add_argument("--info-only", action="store_true", help="Print metadata only; do not download")
    args = ap.parse_args()

    proxy = detect_proxy(args.proxy, args.no_proxy)
    env = build_env(proxy)
    output_dir = os.path.abspath(args.output_dir)
    os.makedirs(output_dir, exist_ok=True)
    archive = os.path.join(output_dir, ".youtube-download-archive.txt")

    ok = fail = skip = 0
    results = []
    for raw in args.urls:
        url = normalize_url(raw)
        info = get_info(url, env)
        if not info:
            fail += 1
            continue
        title = info.get("title") or info.get("id") or url
        duration = info.get("duration")
        availability = info.get("availability", "unknown")
        if args.info_only:
            log(f"[info] {title} | id={info.get('id')} | duration={duration}s | availability={availability}")
            continue
        if availability not in ("public", None):
            log(f"[skip] {title}: availability={availability}")
            skip += 1
            continue
        success = download(url, output_dir, env, archive, args.format, args.merge_format)
        path = find_output(title, output_dir)
        check = verify(path) if success else {"ok": False, "error": "download failed"}
        if check["ok"]:
            ok += 1
            log(f"[ok] {title} | {check['duration']}s | {check['size'] / 1048576:.1f}MiB | "
                f"{check['width']}x{check['height']} {check['codec']} | {path}")
        else:
            fail += 1
            log(f"[fail] {title}: {check.get('error')}")
        results.append({"title": title, "path": path, "status": check})

    if not args.info_only:
        log(f"\n[summary] downloaded={ok} skipped={skip} failed={fail} output={output_dir}")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
