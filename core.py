import asyncio
import concurrent.futures
import datetime
import glob
import os
import re
import shutil
import subprocess
import time

import aiofiles
import aiohttp
import cloudscraper
import requests
from pyrogram import enums
from pyrogram.errors import FloodWait
from pyrogram.types import Message
from yt_dlp import YoutubeDL

from logs import LOGGER
from utils import progress_bar


def sanitize_filename(name: str, max_len: int = 60) -> str:
    """Remove special/forbidden filesystem characters and clamp length."""
    cleaned = re.sub(r"https?://\S+", "", str(name))
    cleaned = re.sub(r'[<>:"/\\|?*\[\]\t\r\n]+', " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    cleaned = cleaned[:max_len].strip(" .")
    return cleaned or "file"


def duration(filename: str) -> float:
    """Safely read media duration in seconds using ffprobe."""
    if not filename or not os.path.isfile(filename):
        return 0.0
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                filename,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            LOGGER.warning("ffprobe failed for %s: %s", filename, result.stderr.strip())
            return 0.0
        output = result.stdout.strip()
        return float(output) if output else 0.0
    except (ValueError, subprocess.SubprocessError, OSError) as exc:
        LOGGER.warning("Could not get duration for %s: %s", filename, exc)
        return 0.0


def run_cmd(cmd: list[str], timeout: int = 60) -> str:
    """Run an external command safely without a shell."""
    process = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout,
    )
    return process.stdout


def pull_run(work: int, cmds: list[list[str]]) -> list[str]:
    with concurrent.futures.ThreadPoolExecutor(max_workers=work) as executor:
        return list(executor.map(run_cmd, cmds))


async def download_file(url: str, dest_path: str, timeout_sec: int = 120) -> str | None:
    """Stream-download a file asynchronously using aiohttp."""
    os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
    timeout = aiohttp.ClientTimeout(total=timeout_sec)
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        )
    }
    try:
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
            async with session.get(url, allow_redirects=True) as resp:
                if resp.status != 200:
                    LOGGER.warning("Download failed (%s) for %s", resp.status, url)
                    return None
                async with aiofiles.open(dest_path, mode="wb") as f:
                    async for chunk in resp.content.iter_chunked(64 * 1024):
                        await f.write(chunk)
        if os.path.isfile(dest_path) and os.path.getsize(dest_path) > 0:
            return dest_path
        if os.path.exists(dest_path):
            os.remove(dest_path)
        return None
    except Exception as exc:
        LOGGER.warning("aiohttp download error for %s: %s", url, exc)
        if os.path.exists(dest_path):
            os.remove(dest_path)
        return None


def download_with_cloudscraper(url: str, dest_path: str, timeout_sec: int = 60) -> str | None:
    """Fallback synchronous download using cloudscraper (call via asyncio.to_thread)."""
    os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
    try:
        scraper = cloudscraper.create_scraper()
        resp = scraper.get(url, stream=True, timeout=timeout_sec)
        if resp.status_code != 200:
            LOGGER.warning("cloudscraper failed (%s) for %s", resp.status_code, url)
            return None
        with open(dest_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=64 * 1024):
                if chunk:
                    f.write(chunk)
        if os.path.isfile(dest_path) and os.path.getsize(dest_path) > 0:
            return dest_path
        if os.path.exists(dest_path):
            os.remove(dest_path)
        return None
    except Exception as exc:
        LOGGER.warning("cloudscraper error for %s: %s", url, exc)
        if os.path.exists(dest_path):
            os.remove(dest_path)
        return None


def old_download(url: str, file_name: str, chunk_size: int = 64 * 1024) -> str:
    if os.path.exists(file_name):
        os.remove(file_name)
    r = requests.get(url, allow_redirects=True, stream=True, timeout=60)
    r.raise_for_status()
    with open(file_name, "wb") as fd:
        for chunk in r.iter_content(chunk_size=chunk_size):
            if chunk:
                fd.write(chunk)
    return file_name


async def aio(url: str, name: str) -> str | None:
    return await download_file(url, f"{name}.pdf")


async def download(url: str, name: str) -> str | None:
    return await download_file(url, f"{name}.pdf")


def parse_vid_info(info: str) -> list[tuple[str, str]]:
    lines = info.strip().split("\n")
    new_info: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw in lines:
        line = re.sub(r"\s+", " ", str(raw)).strip()
        if not line or "[" in line or "---" in line:
            continue
        parts = line.split("|")[0].strip().split(" ", 2)
        if len(parts) >= 3 and "RESOLUTION" not in parts[2] and "audio" not in parts[2].lower():
            if parts[2] not in seen:
                seen.add(parts[2])
                new_info.append((parts[0], parts[2]))
    return new_info


def vid_info(info: str) -> dict[str, str]:
    return {res: fmt_id for fmt_id, res in parse_vid_info(info)}


def human_readable_size(size: float, decimal_places: int = 2) -> str:
    if not size or size <= 0:
        return "0.00 B"
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if size < 1024.0 or unit == "PB":
            return f"{size:.{decimal_places}f} {unit}"
        size /= 1024.0
    return f"{size:.{decimal_places}f} PB"


def time_name() -> str:
    now = datetime.datetime.now()
    return f"{now.strftime('%Y-%m-%d %H%M%S')}.mp4"


def get_all_videos(channel_url: str) -> tuple[str | None, list[tuple[str, str]]]:
    """Fetch playlist or channel entries using yt-dlp (no pytube required)."""
    ydl_opts = {
        "quiet": True,
        "extract_flat": True,
        "skip_download": True,
        "ignoreerrors": True,
    }
    try:
        with YoutubeDL(ydl_opts) as ydl:
            result = ydl.extract_info(channel_url, download=False)
        if not result or "entries" not in result:
            return None, []
        title = result.get("title") or "playlist"
        videos: list[tuple[str, str]] = []
        for entry in result.get("entries") or []:
            if not entry:
                continue
            raw_url = entry.get("url") or entry.get("id")
            if not raw_url:
                continue
            if raw_url.startswith(("http://", "https://")):
                full_url = raw_url
            elif raw_url.startswith("/"):
                full_url = f"https://www.youtube.com{raw_url}"
            else:
                full_url = f"https://www.youtube.com/watch?v={raw_url}"
            vid_title = (entry.get("title") or "Unknown Title").strip()
            videos.append((vid_title, full_url))
        return title, videos
    except Exception as exc:
        LOGGER.error("Error extracting playlist/channel %s: %s", channel_url, exc)
        return None, []


def get_playlist_videos(playlist_url: str) -> tuple[str | None, dict[str, str]]:
    title, items = get_all_videos(playlist_url)
    return title, {t: u for t, u in items}


def save_to_file(videos, name: str, output_dir: str = "downloads") -> str:
    os.makedirs(output_dir, exist_ok=True)
    safe_name = sanitize_filename(name)
    filename = os.path.join(output_dir, f"{safe_name}.txt")
    pairs = videos.items() if isinstance(videos, dict) else videos
    with open(filename, "w", encoding="utf-8") as file:
        for title, url in pairs:
            if not title or title == "Unknown Title":
                file.write(f"{url}\n")
            else:
                file.write(f"{title}: {url}\n")
    return filename


def find_downloaded_file(base_path: str) -> str | None:
    """Locate downloaded media file safely even if title contains brackets."""
    skip_exts = {".part", ".ytdl", ".temp", ".jpg", ".jpeg", ".png", ".webp", ".aria2"}
    if os.path.isfile(base_path):
        return base_path

    candidates: list[str] = []
    for ext in ("mp4", "mkv", "webm", "ts", "mov", "m4a", "mp3", "flv"):
        path = f"{base_path}.{ext}"
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            candidates.append(path)

    for path in glob.glob(f"{glob.escape(base_path)}.*"):
        _, ext = os.path.splitext(path)
        if ext.lower() not in skip_exts and os.path.isfile(path) and os.path.getsize(path) > 0:
            if path not in candidates:
                candidates.append(path)

    if not candidates:
        return None
    candidates.sort(key=lambda p: os.path.getsize(p), reverse=True)
    return candidates[0]


async def _run_subprocess(cmd: list[str]) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    return (
        proc.returncode or 0,
        stdout.decode(errors="replace"),
        stderr.decode(errors="replace"),
    )


async def download_video(
    cmd: list[str],
    base_path: str,
    use_aria2: bool = True,
) -> str | None:
    """Download video via yt-dlp asynchronously, falling back if aria2c fails."""
    attempts: list[list[str]] = []
    if use_aria2 and shutil.which("aria2c"):
        aria_cmd = [
            cmd[0],
            "--external-downloader",
            "aria2c",
            "--external-downloader-args",
            "aria2c:-x 16 -j 32",
            *cmd[1:],
        ]
        attempts.append(aria_cmd)
    attempts.append(cmd)

    for idx, attempt_cmd in enumerate(attempts, start=1):
        LOGGER.info("Running download attempt %d: %s", idx, " ".join(attempt_cmd))
        try:
            code, _, stderr = await _run_subprocess(attempt_cmd)
        except Exception as exc:
            LOGGER.warning("Download subprocess error on attempt %d: %s", idx, exc)
            continue
        found = find_downloaded_file(base_path)
        if code == 0 and found:
            return found
        LOGGER.warning("Attempt %d ended with code %s: %s", idx, code, stderr[-500:].strip())

    return find_downloaded_file(base_path)


def create_thumbnail(filename: str) -> str | None:
    """Extract a thumbnail frame from a video using ffmpeg without a shell."""
    thumb_path = f"{filename}.jpg"
    for seek in ("00:00:05", "00:00:01", "00:00:00"):
        try:
            result = subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-ss",
                    seek,
                    "-i",
                    filename,
                    "-vframes",
                    "1",
                    thumb_path,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=30,
            )
            if result.returncode == 0 and os.path.isfile(thumb_path) and os.path.getsize(thumb_path) > 0:
                return thumb_path
        except (subprocess.SubprocessError, OSError):
            continue
    return None


async def send_doc(m: Message, file_path: str, caption: str) -> bool:
    """Send a document with FloodWait handling and safe cleanup."""
    if not file_path or not os.path.isfile(file_path):
        return False
    reply = await m.reply_text("<b>📤 Uploading document...</b>", parse_mode=enums.ParseMode.HTML)
    try:
        for attempt in range(2):
            try:
                await m.reply_document(
                    document=file_path,
                    caption=caption,
                    parse_mode=enums.ParseMode.HTML,
                )
                return True
            except FloodWait as exc:
                if attempt == 1:
                    raise
                await asyncio.sleep(exc.value)
        return False
    finally:
        try:
            await reply.delete()
        except Exception:
            pass
        if os.path.exists(file_path):
            os.remove(file_path)


async def send_vid(
    m: Message,
    caption: str,
    filename: str,
    thumb: str,
    name: str,
    prog: Message | None = None,
) -> bool:
    """Upload a video (or fall back to document) with safe thumbnail cleanup."""
    if not filename or not os.path.isfile(filename):
        return False

    if prog:
        try:
            await prog.delete()
        except Exception:
            pass

    reply = await m.reply_text(
        f"<b>📤 Uploading:</b> <code>{name}</code>",
        parse_mode=enums.ParseMode.HTML,
    )

    generated_thumb = False
    thumbnail: str | None = None
    if thumb != "no" and os.path.isfile(thumb):
        thumbnail = thumb
    else:
        thumbnail = await asyncio.to_thread(create_thumbnail, filename)
        generated_thumb = thumbnail is not None

    dur = int(duration(filename))
    start_time = time.monotonic()

    try:
        for attempt in range(2):
            try:
                await m.reply_video(
                    video=filename,
                    caption=caption,
                    supports_streaming=True,
                    height=720,
                    width=1280,
                    thumb=thumbnail,
                    duration=dur,
                    parse_mode=enums.ParseMode.HTML,
                    progress=progress_bar,
                    progress_args=(reply, start_time),
                )
                return True
            except FloodWait as exc:
                if attempt == 1:
                    raise
                await asyncio.sleep(exc.value)
            except Exception as exc:
                LOGGER.warning("reply_video failed for %s, falling back to document: %s", filename, exc)
                break

        for attempt in range(2):
            try:
                await m.reply_document(
                    document=filename,
                    caption=caption,
                    parse_mode=enums.ParseMode.HTML,
                    progress=progress_bar,
                    progress_args=(reply, start_time),
                )
                return True
            except FloodWait as exc:
                if attempt == 1:
                    raise
                await asyncio.sleep(exc.value)
        return False
    finally:
        if os.path.exists(filename):
            os.remove(filename)
        if generated_thumb and thumbnail and os.path.exists(thumbnail):
            os.remove(thumbnail)
        try:
            await reply.delete()
        except Exception:
            pass
