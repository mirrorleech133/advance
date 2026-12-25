import asyncio
import math
import time

from pyrogram import enums
from pyrogram.errors import FloodWait, MessageNotModified


def hrb(value: float, digits: int = 2, delim: str = "", postfix: str = "") -> str:
    """Convert bytes into a human-readable size string."""
    if not value or value <= 0:
        return f"0{delim}B{postfix}"
    chosen_unit = "B"
    for unit in ("KiB", "MiB", "GiB", "TiB"):
        if value >= 1024:
            value /= 1024
            chosen_unit = unit
        else:
            break
    return f"{value:.{digits}f}{delim}{chosen_unit}{postfix}"


def hrt(seconds: float, precision: int = 0) -> str:
    """Convert seconds into a compact human-readable duration string."""
    if not seconds or seconds < 0:
        return "0s"
    total_seconds = int(seconds)
    pieces = []
    for label, divisor in (("d", 86400), ("h", 3600), ("m", 60), ("s", 1)):
        if total_seconds >= divisor:
            amount, total_seconds = divmod(total_seconds, divisor)
            pieces.append(f"{amount}{label}")
    if not pieces:
        return "0s"
    if precision > 0:
        return " ".join(pieces[:precision])
    return " ".join(pieces)


class _ProgressTracker:
    def __init__(self, interval: float = 5.0) -> None:
        self.interval = interval
        self.last_update: dict[int, float] = {}

    def should_update(self, message_id: int, done: bool) -> bool:
        now = time.monotonic()
        last = self.last_update.get(message_id, 0.0)
        if done:
            self.last_update.pop(message_id, None)
            return True
        if now - last >= self.interval:
            if len(self.last_update) > 500:
                self.last_update.clear()
            self.last_update[message_id] = now
            return True
        return False


_tracker = _ProgressTracker(interval=5.0)


async def progress_bar(current: int, total: int, reply, start: float) -> None:
    """Throttled async Pyrogram upload progress callback."""
    done = bool(total and current >= total)
    if not _tracker.should_update(reply.id, done):
        return

    now = time.monotonic()
    elapsed = max(now - start, 0.001)
    speed = current / elapsed
    pct = (current * 100.0 / total) if total > 0 else 0.0

    filled = min(10, max(0, math.floor(pct / 10)))
    bar = "█" * filled + "░" * (10 - filled)
    eta = ((total - current) / speed) if (total > current and speed > 0) else 0.0

    text = (
        f"<b>📤 Uploading...</b>\n"
        f"<code>[{bar}] {pct:.1f}%</code>\n"
        f"<b>Done:</b> <code>{hrb(current)} / {hrb(total)}</code>\n"
        f"<b>Speed:</b> <code>{hrb(speed)}/s</code>\n"
        f"<b>ETA:</b> <code>{hrt(eta, precision=2)}</code>"
    )
    try:
        await reply.edit_text(text, parse_mode=enums.ParseMode.HTML)
    except FloodWait as exc:
        await asyncio.sleep(exc.value)
    except MessageNotModified:
        pass
    except Exception:
        pass
