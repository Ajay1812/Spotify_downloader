#!/usr/bin/env python3

import os
import csv
import re
import time
import argparse
import subprocess
import logging
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
from datetime import timedelta

# ─── CONFIG ───────────────────────────────────────────────────────────────────

OUTPUT_DIR    = Path("./downloads")
AUDIO_FORMAT  = "opus"
AUDIO_QUALITY = "0"
MAX_WORKERS   = 4
BROWSER       = "firefox"

# ─── LOGGING ──────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(OUTPUT_DIR / "downloader.log", encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────

print_lock = Lock()
stats_lock = Lock()

completed = 0
passed    = 0
failed    = 0
skipped   = 0
start_time = None

def format_duration(seconds: float) -> str:
    return str(timedelta(seconds=int(seconds)))

def print_eta(total: int):
    global completed, start_time
    elapsed = time.time() - start_time
    avg_per = elapsed / completed if completed > 0 else 0
    eta_seconds = avg_per * (total - completed)
    with print_lock:
        print(
            f"     ├─ Progress : {completed}/{total} songs"
            f"  |  Elapsed: {format_duration(elapsed)}"
            f"  |  ETA: ~{format_duration(eta_seconds)} remaining"
        )

def clean_artist(raw_artist: str) -> str:
    artist = re.split(r"[;,/&×]|\bfeat\.?\b|\bft\.?\b|\bwith\b|–", raw_artist, flags=re.IGNORECASE)[0]
    return artist.strip()

def ensure_output_dir():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    logger.info(f"Saving songs to: {OUTPUT_DIR.resolve()}")

def is_already_downloaded(artist: str, song_name: str) -> bool:
    safe_title = f"{artist} - {song_name}".replace("/", "-").replace("\\", "-")
    extensions = ["mp3", "m4a", "opus", "flac", "wav", "ogg", "webm"]
    for ext in extensions:
        if (OUTPUT_DIR / f"{safe_title}.{ext}").exists():
            return True
    return False

def load_playlist(filepath: str) -> list[dict]:
    songs = []
    with open(filepath, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []
        if "Track Name" in headers:
            name_col, artist_col = "Track Name", "Artist Name(s)"
        elif "name" in headers:
            name_col, artist_col = "name", "artist"
        else:
            logger.error(f"Unknown CSV format. Headers: {headers}")
            exit(1)

        for row in reader:
            name = row.get(name_col, "").strip()
            raw_artist = row.get(artist_col, "").strip()
            artist = clean_artist(raw_artist)
            if name and artist:
                songs.append({"name": name, "artist": artist})
    return songs

def try_download(command: list, label: str = "") -> bool:
    try:
        subprocess.run(command, check=True, capture_output=True, text=True)
        return True
    except subprocess.CalledProcessError as e:
        logger.error(f"FAILED: {label}\nCMD: {' '.join(command[-3:])}\nERR: {e.stderr.strip()}")
        return False

def download_song(song_name: str, artist: str, index: int, total: int, browser: str) -> tuple[str, dict]:
    global completed, passed, failed, skipped
    song = {"name": song_name, "artist": artist}

    if is_already_downloaded(artist, song_name):
        with stats_lock:
            completed += 1
            skipped += 1
        with print_lock:
            logger.info(f"[{index:>3}/{total}] ⏭  Already exists: {artist} — {song_name}")
        print_eta(total)
        return "skipped", song

    safe_title = f"{artist} - {song_name}".replace("/", "-").replace("\\", "-")
    output_path = str(OUTPUT_DIR / f"{safe_title}.%(ext)s")

    with print_lock:
        logger.info(f"[{index:>3}/{total}] ⬇  Downloading: {artist} — {song_name}")

    base_flags = [
        "yt-dlp",
        "--extract-audio",
        "--audio-format", AUDIO_FORMAT,
        "--audio-quality", AUDIO_QUALITY,
        "--output", output_path,
        "--embed-thumbnail",
        "--add-metadata",
        "--no-playlist",
        "--quiet",
        "--no-warnings",
        "--cookies-from-browser", browser,
        "--geo-bypass",
        "--sleep-requests", "1"
    ]

    label = f"{artist} — {song_name}"
    
    # Attempting downloads...
    queries = [
        f"ytsearch1:{artist} - {song_name} audio",
        f"ytsearch1:{artist} {song_name}",
        f"ytsearch1:{song_name} official audio"
    ]

    success = False
    for i, query in enumerate(queries, 1):
        if try_download(base_flags + [query], label=f"[{i}] {label}"):
            success = True
            break
        if i < len(queries):
            with print_lock:
                logger.info(f"[{index:>3}/{total}] ↺  Retrying ({i+1}): {artist} — {song_name}")

    with stats_lock:
        completed += 1
        if success:
            passed += 1
            logger.info(f"[{index:>3}/{total}] ✓  Done: {artist} — {song_name}")
        else:
            failed += 1
            logger.error(f"[{index:>3}/{total}] ✗  Failed: {artist} — {song_name}")

    print_eta(total)
    return ("passed" if success else "failed"), song

def save_failed(failed_songs: list[dict]):
    retry_path = OUTPUT_DIR / "failed_songs.csv"
    with open(retry_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["name", "artist"])
        writer.writeheader()
        writer.writerows(failed_songs)
    logger.info(f"Failed songs saved to: {retry_path}")

def main():
    global start_time
    parser = argparse.ArgumentParser(description="Download Spotify playlist songs via yt-dlp")
    parser.add_argument("--file", required=True, help="Path to Exportify CSV")
    parser.add_argument("--workers", type=int, default=MAX_WORKERS, help="Parallel downloads")
    parser.add_argument("--browser", default=BROWSER, help="Browser for cookies (firefox/chrome/etc)")
    args = parser.parse_args()

    if not os.path.exists(args.file):
        logger.error(f"File not found: {args.file}")
        exit(1)

    ensure_output_dir()
    songs = load_playlist(args.file)
    if not songs:
        logger.error("No songs found.")
        exit(1)

    total = len(songs)
    logger.info(f"Found {total} songs. Workers: {args.workers}. Browser: {args.browser}")
    start_time = time.time()

    failed_songs = []
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {
            executor.submit(download_song, song["name"], song["artist"], i, total, args.browser): song
            for i, song in enumerate(songs, start=1)
        }
        for future in as_completed(futures):
            status, song = future.result()
            if status == "failed":
                failed_songs.append(song)

    total_time = time.time() - start_time
    logger.info(f"Download complete. Total time: {format_duration(total_time)}")
    
    if failed_songs:
        save_failed(failed_songs)

if __name__ == "__main__":
    main()
