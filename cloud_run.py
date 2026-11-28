#!/usr/bin/env python3
# language: Python 3.11+, file: outputs/livevault-cloud/cloud_run.py
# Free GitHub Actions recorder: polls channels, records live segments with ffmpeg,
# and uploads each finished segment to Google Drive through rclone. No laptop required.
# Required env: RCLONE_CONFIG=<path to rclone.conf>; secret RCLONE_CONF is written by the workflow.

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "work"
LOGS = ROOT / "logs"
REMOTE = os.environ.get("RCLONE_REMOTE", "gdrive:LiveVault").rstrip("/")
CHANNELS_FILE = Path(os.environ.get("CHANNELS_FILE", str(ROOT / "channels.json")))
SEGMENT_SECONDS = max(60, int(os.environ.get("SEGMENT_SECONDS", "3000")))
CONCURRENCY = max(1, min(6, int(os.environ.get("MAX_WORKERS", "4"))))
COOKIE_FILE = Path(os.environ.get("YT_COOKIES_PATH", ""))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/152.0 Safari/537.36"
PRINT_LOCK = threading.Lock()


def log(message: str) -> None:
    with PRINT_LOCK:
        print(f"[{datetime.now(timezone.utc).isoformat(timespec='seconds')}] {message}", flush=True)


def safe_name(value: str, limit: int = 90) -> str:
    value = re.sub(r"[^A-Za-z0-9_.\-]+", "_", value or "").strip("._")
    return (value[:limit] or "stream")


def http_json(url: str, headers: dict | None = None, data: bytes | None = None, method: str | None = None):
    base = {
        "User-Agent": UA,
        "Accept": "application/json",
        "Origin": "https://kick.com",
        "Referer": "https://kick.com/",
        "x-app-platform": "web",
    }
    if headers:
        base.update(headers)
    req = urllib.request.Request(url, data=data, headers=base, method=method)
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode("utf-8", "replace"))


def rclone(args: list[str], timeout: int = 600):
    exe = shutil.which("rclone") or "rclone"
    return subprocess.run([exe, *args], capture_output=True, text=True, timeout=timeout)


def youtube_url(ident: str) -> str:
    if ident.startswith("@"):
        return f"https://www.youtube.com/{ident}/live"
    if ident.startswith("UC") and len(ident) > 10:
        return f"https://www.youtube.com/channel/{ident}/live"
    return f"https://www.youtube.com/@{ident}/live"


def has_cookies() -> bool:
    return bool(COOKIE_FILE and COOKIE_FILE.exists() and COOKIE_FILE.stat().st_size > 0)


def streamlink_probe(url: str) -> str:
    cmd = [sys.executable, "-m", "streamlink", "--stream-url",
           "--default-stream", "best"]
    if has_cookies():
        cmd += ["--http-cookies", str(COOKIE_FILE)]
    cmd += [url, "best"]
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    except Exception as exc:
        log(f"streamlink probe failed: {exc}")
        return ""
    for line in done.stdout.splitlines():
        candidate = line.strip()
        if candidate.startswith("http://") or candidate.startswith("https://"):
            return candidate
    detail = (done.stderr or "").strip().replace("\n", " ")[-220:]
    if detail:
        log(f"streamlink probe detail: {detail}")
    return ""


def detect_youtube(ident: str) -> dict | None:
    url = youtube_url(ident)
    attempts = [
        ("default", ""),
        ("tv", "youtube:player_client=tv"),
        ("android_vr", "youtube:player_client=android_vr"),
        ("web_safari", "youtube:player_client=web_safari"),
        ("ios", "youtube:player_client=ios"),
        ("mweb", "youtube:player_client=mweb"),
    ]
    info: dict = {}
    last_status = ""

    for label, extractor_args in attempts:
        cmd = [sys.executable, "-m", "yt_dlp", "--dump-single-json", "--skip-download",
               "--no-warnings"]
        if has_cookies():
            cmd += ["--cookies", str(COOKIE_FILE)]
        if extractor_args:
            cmd += ["--extractor-args", extractor_args]
        cmd.append(url)
        try:
            done = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
            if done.returncode == 0 and done.stdout.strip():
                info = json.loads(done.stdout)
                last_status = str(info.get("live_status") or "")
                if last_status == "is_live":
                    log(f"youtube live for {ident} via yt-dlp client={label}")
                    return {
                        "platform": "youtube",
                        "id": str(info.get("id") or ""),
                        "title": str(info.get("title") or ident),
                        "url": url,
                        "slug": ident,
                    }
        except Exception as exc:
            log(f"youtube metadata client={label} failed for {ident}: {exc}")

    probe = streamlink_probe(url)
    if not probe:
        log(f"youtube offline for {ident} (yt-dlp status={last_status or 'none'}; streamlink=no stream; cookies={'yes' if has_cookies() else 'no'})")
        return None

    log(f"youtube live for {ident} via streamlink fallback (yt-dlp status={last_status or 'none'}; cookies={'yes' if has_cookies() else 'no'})")
    return {
        "platform": "youtube",
        "id": str(info.get("id") or ""),
        "title": str(info.get("title") or ident),
        "url": url,
        "slug": ident,
    }


def detect_kick(ident: str) -> dict | None:
    try:
        obj = http_json(f"https://web.kick.com/api/v1/channels/{ident}/livestream")
    except Exception as exc:
        log(f"kick detect failed for {ident}: {exc}")
        return None
    data = obj.get("data")
    if not isinstance(data, dict) or not data.get("id"):
        return None
    return {
        "platform": "kick",
        "id": str(data.get("id") or ""),
        "title": str(data.get("title") or ident),
        "url": f"https://kick.com/{ident}",
        "slug": ident,
    }


def playback_body(page_type: str, url_path: str) -> dict:
    return {
        "video_player": {
            "player": {
                "player_name": "web",
                "player_version": "web",
                "player_software": "IVS Player",
                "player_software_version": "1.56.1",
            },
            "mux_sdk": {"sdk_available": False},
            "pal_sdk": {"sdk_available": False, "nonce": ""},
            "datazoom_sdk": {"sdk_available": False},
            "google_ads_sdk": {"sdk_available": False},
        },
        "video_session": {
            "page_type": page_type,
            "player_remote_played": False,
            "enable_sampling": False,
            "url_path": url_path,
            "autoplay_behaviour": "auto",
            "play_muted": False,
            "viewer_connection_type": "",
        },
        "user_session": {
            "session_id": os.urandom(16).hex(),
            "player_device_id": os.urandom(16).hex(),
            "browser_lang": "en",
            "non_personalised_ads": False,
        },
    }


def find_m3u8(tree, depth: int = 0) -> str:
    if depth > 5:
        return ""
    if isinstance(tree, str):
        return tree if "m3u8" in tree else ""
    if isinstance(tree, dict):
        for key in ("dvr", "live", "vod", "playback_url", "source", "url"):
            if key in tree:
                found = find_m3u8(tree[key], depth + 1)
                if found:
                    return found
        for value in tree.values():
            found = find_m3u8(value, depth + 1)
            if found:
                return found
    elif isinstance(tree, list):
        for value in tree:
            found = find_m3u8(value, depth + 1)
            if found:
                return found
    return ""


def resolve_kick(info: dict) -> str:
    stream_id = info.get("id") or info.get("slug")
    for page_type in ("channel", "video"):
        try:
            obj = http_json(
                f"https://web.kick.com/api/v1/stream/{stream_id}/playback",
                headers={"Content-Type": "application/json"},
                data=json.dumps(playback_body(page_type, info.get("slug", ""))).encode(),
                method="POST",
            )
            found = find_m3u8(obj)
            if found:
                return found
        except Exception as exc:
            log(f"kick playback resolve failed ({page_type}): {exc}")
    return ""


def resolve_youtube(info: dict) -> str:
    cmd = [sys.executable, "-m", "yt_dlp", "-g", "--no-warnings",
           "-f", "best[protocol*=m3u8]/best", info["url"]]
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    except Exception as exc:
        log(f"youtube resolve failed: {exc}")
        return ""
    lines = [line.strip() for line in done.stdout.splitlines() if line.startswith("http")]
    return next((line for line in lines if "m3u8" in line), lines[0] if lines else "")


def next_segment(base: str) -> int:
    done = rclone(["lsjson", REMOTE], 180)
    if done.returncode != 0:
        log(f"remote list failed; starting segment 1: {(done.stderr or done.stdout)[-300:]}")
        return 1
    try:
        entries = json.loads(done.stdout or "[]")
    except Exception:
        return 1
    prefix = base + "_part"
    numbers = []
    for entry in entries:
        name = str(entry.get("Path") or "")
        match = re.fullmatch(re.escape(prefix) + r"(\d+)\.mp4", name)
        if match:
            numbers.append(int(match.group(1)))
    return max(numbers, default=0) + 1


def stream_headers(platform: str) -> str:
    if platform == "kick":
        return f"Referer: https://kick.com/\r\nOrigin: https://kick.com\r\nUser-Agent: {UA}\r\n"
    return f"Referer: https://www.youtube.com/\r\nOrigin: https://www.youtube.com\r\nUser-Agent: {UA}\r\n"


def record_one(channel: dict) -> dict:
    ident = str(channel.get("ident") or "").strip()
    platform = str(channel.get("platform") or "").lower()
    label = str(channel.get("name") or ident)
    if not ident or platform not in ("kick", "youtube"):
        return {"channel": label, "status": "error", "detail": "bad channel entry"}

    info = detect_kick(ident) if platform == "kick" else detect_youtube(ident)
    if not info:
        log(f"[{label}] offline")
        return {"channel": label, "status": "offline"}

    log(f"[{label}] LIVE: {info.get('title')}")
    stream_url = ""
    if platform == "kick":
        stream_url = resolve_kick(info)
        if not stream_url:
            return {"channel": label, "status": "error", "detail": "no playback URL"}

    title = info.get("title") or label
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    key = safe_name(info.get("id") or title, 45)
    base = f"{stamp}_{safe_name(ident, 40)}_{key}_{safe_name(title, 45)}"[:150]
    part_no = next_segment(base)
    filename = f"{base}_part{part_no:02d}.mp4"
    tmp = WORK / (filename[:-4] + ".part.mp4")
    final = WORK / filename
    logfile = LOGS / (filename + ".ffmpeg.log")

    if platform == "kick":
        cmd = [
            shutil.which("ffmpeg") or "ffmpeg", "-hide_banner", "-loglevel", "warning",
            "-headers", stream_headers(platform), "-i", stream_url,
            "-t", str(SEGMENT_SECONDS),
            "-map", "0:v:0", "-map", "0:a?", "-c", "copy",
            "-bsf:a", "aac_adtstoasc",
            "-f", "mp4", "-movflags", "+frag_keyframe+empty_moov+default_base_moof",
            "-y", str(tmp),
        ]
    else:
        cmd = [
            sys.executable, "-m", "streamlink", "--hls-live-restart",
            "--stream-segmented-duration", str(SEGMENT_SECONDS),
            "--default-stream", "best", "-o", str(tmp), info["url"], "best",
        ]
    log(f"[{label}] recording segment {part_no:02d} for up to {SEGMENT_SECONDS}s")
    with logfile.open("wb") as err:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=err)
        try:
            rc = proc.wait(timeout=SEGMENT_SECONDS + 180)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
            rc = 124
            log(f"[{label}] hard timeout reached; uploading partial segment")

    size = tmp.stat().st_size if tmp.exists() else 0
    if size <= 0:
        log(f"[{label}] no bytes captured (recorder exit {rc}); see {logfile.name}")
        return {"channel": label, "status": "error", "detail": "empty capture"}

    remux = [
        shutil.which("ffmpeg") or "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-i", str(tmp), "-c", "copy", "-movflags", "+faststart", "-y", str(final),
    ]
    try:
        done = subprocess.run(remux, capture_output=True, timeout=300)
        if done.returncode != 0 or not final.exists():
            shutil.move(str(tmp), str(final))
    except Exception:
        shutil.move(str(tmp), str(final))

    target = f"{REMOTE}/{filename}"
    uploaded = rclone(["copyto", str(final), target], 3600)
    if uploaded.returncode != 0:
        detail = (uploaded.stderr or uploaded.stdout or "rclone failed").strip()[-400:]
        log(f"[{label}] upload failed: {detail}")
        return {"channel": label, "status": "error", "detail": detail}

    verify = rclone(["lsjson", target], 180)
    if verify.returncode != 0 or filename not in verify.stdout:
        return {"channel": label, "status": "error", "detail": "remote verification failed"}

    mb = final.stat().st_size / 1048576
    log(f"[{label}] uploaded {filename} ({mb:.1f} MiB) to {REMOTE}")
    for path in (tmp, final):
        try:
            path.unlink(missing_ok=True)
        except Exception:
            pass
    return {"channel": label, "status": "uploaded", "file": filename, "bytes": int(mb * 1048576)}


def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)

    if not CHANNELS_FILE.exists():
        log(f"channels file missing: {CHANNELS_FILE}")
        return 1
    channels = json.loads(CHANNELS_FILE.read_text(encoding="utf-8"))
    if not isinstance(channels, list) or not channels:
        log("channels.json must be a non-empty list")
        return 1

    config = os.environ.get("RCLONE_CONFIG", "")
    if not config or not Path(config).exists():
        log("RCLONE_CONFIG missing; set the RCLONE_CONF secret in GitHub")
        return 1

    made = rclone(["mkdir", REMOTE], 180)
    if made.returncode != 0:
        log(f"rclone mkdir failed: {(made.stderr or made.stdout)[-400:]}")
        return 1

    log(f"polling {len(channels)} channels; segment={SEGMENT_SECONDS}s workers={CONCURRENCY}")
    with ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
        results = list(pool.map(record_one, channels))

    results_file = ROOT / ".site-results.json"
    results_file.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    uploaded = [r for r in results if r.get("status") == "uploaded"]
    offline = [r for r in results if r.get("status") == "offline"]
    errors = [r for r in results if r.get("status") == "error"]
    log(f"summary: uploaded={len(uploaded)} offline={len(offline)} errors={len(errors)}")
    for err in errors:
        log(f"ERROR {err.get('channel')}: {err.get('detail')}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
