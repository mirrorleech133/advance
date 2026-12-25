import os
from dotenv import load_dotenv

load_dotenv()


def _parse_int(name: str, default: int = 0) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"Environment variable {name} must be an integer, got: {raw!r}") from exc


def _parse_int_list(raw: str) -> list[int]:
    ids: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            ids.append(int(part))
        except ValueError:
            continue
    return ids


API_ID = _parse_int("API_ID", 0)
API_HASH = os.getenv("API_HASH", "").strip()
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()

OWNER_ID = _parse_int("OWNER_ID", 0)
SUDO_USERS = _parse_int_list(os.getenv("SUDO_USERS", ""))
if OWNER_ID and OWNER_ID not in SUDO_USERS:
    SUDO_USERS.append(OWNER_ID)

AUTH_CHANNELS = _parse_int_list(os.getenv("AUTH_CHANNELS", ""))
COOKIES_FILE_PATH = os.getenv("COOKIES_FILE_PATH", "youtube_cookies.txt").strip() or "youtube_cookies.txt"
