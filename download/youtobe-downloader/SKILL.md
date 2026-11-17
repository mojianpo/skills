---
name: youtobe-downloader
description: Download one or more YouTube videos to local MP4 files, given a single link, multiple links, or bare video IDs. This skill should be used when the user asks to download/save YouTube videos (e.g. "下载这个视频", "继续下载", "download these links"). It handles the local proxy setup, YouTube anti-bot workaround, deduplication, and post-download validation automatically.
agent_created: true
---

# Youtobe Downloader

## Overview

Download YouTube videos to the local filesystem as MP4 files. A single command handles one
or many links, auto-detects a working local proxy, bypasses YouTube's "video not available"
anti-bot response, skips already-downloaded videos, and validates each file with ffprobe.

This workflow was distilled from repeatedly downloading a video course; the environment-specific
tricks below are the reason a plain `yt-dlp URL` would fail here. Preserve them.

## When to Use

- The user provides one or more YouTube links (or 11-character video IDs) and asks to download/save them.
- The user says "继续下载" followed by a link during an ongoing batch.
- The user wants a playlist of links downloaded into one folder.

Do not use for non-YouTube sources or for streaming-only / live content.

## Quick Start

Run the bundled script from the skill directory. It prints one line per video plus a summary.

```bash
python "C:/Users/mojianpo/.workbuddy/skills/youtobe-downloader/scripts/download_youtube.py" "<url1>" "<url2>"
```

Accepted inputs (mix freely):
- Full URL: `https://www.youtube.com/watch?v=xxxxx` (with `&t=3s` is fine)
- Short URL: `https://youtu.be/xxxxx`
- Bare 11-char ID: `x_INcUcHsic`

Common options:
- `--output-dir DIR` — destination folder (default: `downloads` under the current working directory)
- `--proxy URL` — force a proxy, e.g. `http://127.0.0.1:7890`
- `--no-proxy` — skip proxy detection, connect directly
- `--format SPEC` — yt-dlp format selector (default `bv*+ba/b`)
- `--info-only` — only print title/duration/availability, no download

## Workflow

1. Collect all links from the user. If a link was already downloaded earlier, the script's
   download-archive will skip it automatically; confirm with the user only if they seem to have
   pasted a duplicate by mistake.
2. Run the script with the links and an `--output-dir` (use an absolute path; Windows + bash
   prefers forward slashes).
3. Read the `[ok]` / `[fail]` / `[skip]` lines and the `[summary]`.
4. Present each downloaded MP4 file back to the user and report title, duration, size, resolution.

## Key Environment Notes (do not remove)

- **Proxy**: the system default proxy on port `55564` (from env vars) cannot reach YouTube —
  requests fail with `Tunnel connection failed: 502`. The working local proxy is on port `7890`.
  The script probes `7890, 7897, 10809, 1080, 33210` and falls back to direct; keep this probe.
  If all fail, check with `curl -x http://127.0.0.1:7890 -o /dev/null -w "%{http_code}" https://www.youtube.com`.
- **Anti-bot bypass**: default/web clients return `This video is not available`. Always pass
  `--extractor-args "youtube:player_client=android"`. The android player API JSON works reliably.
- **Format**: use `-f "bv*+ba/b" --merge-output-format mp4`. For many videos only combined
  format 18 (640x360 H.264 + AAC) is exposed through the android client; this is acceptable.
- **Deduplication**: the script writes `.youtube-download-archive.txt` inside the output dir,
  so re-running the same link skips it instead of re-downloading.
- **Windows filenames**: yt-dlp converts `:` to fullwidth `：` in titles (Windows forbids `:` in
  filenames). The `find_output` helper mirrors this so validation finds the file.
- **Transient network dips**: yt-dlp retries automatically (e.g. "bytes read ... more expected,
  Retrying"); a 100% line followed by a valid ffprobe duration means the file is intact.
- **Validation**: always confirm with ffprobe (duration/size/codec/resolution) before telling
  the user the download succeeded.

## Fallback: manual commands

If the script cannot run, reproduce a single download step by step:

```bash
export HTTP_PROXY=http://127.0.0.1:7890 HTTPS_PROXY=http://127.0.0.1:7890 \
       http_proxy=http://127.0.0.1:7890 https_proxy=http://127.0.0.1:7890

# 1. Inspect
yt-dlp --no-warnings --extractor-args "youtube:player_client=android" \
  --print "%(title)s | %(duration)s s | %(availability)s" "$URL"

# 2. Download
yt-dlp --no-warnings --extractor-args "youtube:player_client=android" \
  -f "bv*+ba/b" --merge-output-format mp4 \
  -o "<downloads>/%(title)s.%(ext)s" "$URL"

# 3. Validate
ffprobe -v error -show_entries format=duration,size \
  -show_entries stream=codec_name,width,height -of default=noprint_wrappers=1 "<file>"
```

## Resources

### scripts/
- `download_youtube.py` — the main batch downloader; call this for all download requests.
