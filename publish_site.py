#!/usr/bin/env python3
# language: Python 3.11+, file: outputs/livevault-cloud/publish_site.py
# Builds static GitHub Pages data from the Drive archive and the latest runner results.
# It stores public Drive links in docs/links.json so rclone link is called only for new files.

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / "docs"
REMOTE = os.environ.get("RCLONE_REMOTE", "gdrive:LiveVault").rstrip("/")
RESULTS_FILE = Path(os.environ.get("LIVEVAULT_RESULTS", str(ROOT / ".site-results.json")))
CHANNELS_FILE = Path(os.environ.get("CHANNELS_FILE", str(ROOT / "channels.json")))
SEGMENT_SECONDS = max(60, int(os.environ.get("SEGMENT_SECONDS", "3000")))


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def rclone(args: list[str], timeout: int = 300) -> subprocess.CompletedProcess[str]:
    exe = shutil.which("rclone") or "rclone"
    return subprocess.run([exe, *args], capture_output=True, text=True, timeout=timeout)


def load_json(path: Path, fallback):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return fallback


def save_json(path: Path, value) -> None:
    DOCS.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def extract_drive_id(url: str) -> str:
    patterns = [
        r"/file/d/([^/]+)/",
        r"[?&]id=([^&]+)",
        r"/d/([^/]+)",
    ]
    for pattern in patterns:
        match = re.search(pattern, url or "")
        if match:
            return match.group(1)
    return ""


def public_link(remote_path: str, cache: dict[str, str]) -> str:
    if cache.get(remote_path):
        return cache[remote_path]
    done = rclone(["link", f"{REMOTE}/{remote_path}"], 180)
    for line in done.stdout.splitlines():
        candidate = line.strip()
        if candidate.startswith("http://") or candidate.startswith("https://"):
            cache[remote_path] = candidate
            return candidate
    return ""


def build_library(cache: dict[str, str]) -> list[dict]:
    done = rclone(["lsjson", "--recursive", REMOTE], 300)
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout or "rclone lsjson failed").strip()[-500:])
    try:
        entries = json.loads(done.stdout or "[]")
    except Exception as exc:
        raise RuntimeError("rclone lsjson returned invalid JSON") from exc

    files = [
        item for item in entries
        if not item.get("IsDir") and str(item.get("Name", "")).lower().endswith(".mp4")
    ]
    files.sort(key=lambda item: str(item.get("ModTime", "")), reverse=True)

    library: list[dict] = []
    for item in files:
        remote_path = str(item.get("Path") or item.get("Name") or "")
        if not remote_path:
            continue
        link = public_link(remote_path, cache)
        file_id = str(item.get("ID") or "") or extract_drive_id(link)
        library.append({
            "name": str(item.get("Name") or remote_path),
            "path": remote_path,
            "size": int(item.get("Size") or 0),
            "modified": str(item.get("ModTime") or ""),
            "id": file_id,
            "url": link,
            "download": f"https://drive.google.com/uc?export=download&id={file_id}" if file_id else link,
        })
    return library


def build_status() -> dict:
    results = load_json(RESULTS_FILE, [])
    channels = load_json(CHANNELS_FILE, [])
    by_label = {str(item.get("channel") or ""): item for item in results if isinstance(item, dict)}

    rendered: list[dict] = []
    summary = {"recorded": 0, "offline": 0, "errors": 0}
    for channel in channels if isinstance(channels, list) else []:
        label = str(channel.get("name") or channel.get("ident") or "")
        result = by_label.get(label, {})
        status = str(result.get("status") or "offline")
        if status == "uploaded":
            summary["recorded"] += 1
        elif status == "error":
            summary["errors"] += 1
        else:
            summary["offline"] += 1
        rendered.append({
            "name": label,
            "ident": str(channel.get("ident") or ""),
            "platform": str(channel.get("platform") or ""),
            "status": status,
            "detail": str(result.get("detail") or result.get("file") or ""),
            "bytes": int(result.get("bytes") or 0),
        })

    return {
        "generated_at": now_iso(),
        "runner": "GitHub Actions",
        "schedule": "every 30 minutes",
        "segment_seconds": SEGMENT_SECONDS,
        "remote": REMOTE,
        "summary": summary,
        "channels": rendered,
    }


def main() -> int:
    DOCS.mkdir(parents=True, exist_ok=True)
    cache = load_json(DOCS / "links.json", {})
    if not isinstance(cache, dict):
        cache = {}

    library = build_library(cache)
    status = build_status()

    save_json(DOCS / "links.json", cache)
    save_json(DOCS / "library.json", library)
    save_json(DOCS / "status.json", status)

    total = sum(item["size"] for item in library)
    print(f"site data: {len(library)} videos, {total / 1048576:.1f} MiB, {len(status['channels'])} channels")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
