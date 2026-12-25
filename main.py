import asyncio
import html
import os
import random
import re
import sys
import urllib.parse

from pyrogram import Client, enums, filters
from pyrogram.errors import FloodWait
from pyrogram.handlers import MessageHandler
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

import core as helper
from logs import LOGGER
from vars import (
    API_HASH,
    API_ID,
    AUTH_CHANNELS,
    BOT_TOKEN,
    COOKIES_FILE_PATH,
    OWNER_ID,
    SUDO_USERS,
)

DOWNLOAD_DIR = "downloads"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

if not API_ID or not API_HASH or not BOT_TOKEN:
    LOGGER.error(
        "Missing required environment variables: API_ID, API_HASH, and BOT_TOKEN must be set."
    )
    sys.exit(1)

if not OWNER_ID:
    LOGGER.warning("OWNER_ID is not set. Owner-only commands (/sudo, /yt2txt) will stay locked.")

bot = Client(
    "txt_uploader_bot",
    api_id=API_ID,
    api_hash=API_HASH,
    bot_token=BOT_TOKEN,
)

IMAGE_URLS = [
    "https://graph.org/file/996d4fc24564509244988-a7d93d020c96973ba8.jpg",
    "https://graph.org/file/96d25730136a3ea7e48de-b0a87a529feb485c8f.jpg",
    "https://graph.org/file/6593f76ddd8c735ae3ce2-ede9fa2df40079b8a0.jpg",
]

START_CAPTION = (
    "<b>Hello!</b>\n\n"
    "I am a TXT-to-Video & File Uploader Bot.\n"
    "• Use <code>/tushar</code> to process a <code>.txt</code> link list.\n"
    "• Use <code>/help</code> to view all commands."
)

START_KEYBOARD = InlineKeyboardMarkup(
    [
        [InlineKeyboardButton("Help", callback_data="show_help")],
    ]
)

HELP_TEXT = (
    "<b>Available Commands</b>\n\n"
    "• <code>/start</code> — Check if the bot is alive\n"
    "• <code>/help</code> — Show this help message\n"
    "• <code>/tushar</code> — Download & upload links from a .txt file (authorized)\n"
    "• <code>/e2t</code> — Sort and clean a .txt file (authorized)\n"
    "• <code>/cookies</code> — Upload YouTube cookies.txt in private chat (authorized)\n"
    "• <code>/yt2txt</code> — Export a YouTube playlist/channel to .txt (owner)\n"
    "• <code>/sudo add &lt;id&gt;</code> — Add sudo user (owner)\n"
    "• <code>/sudo remove &lt;id&gt;</code> — Remove sudo user (owner)\n"
    "• <code>/userlist</code> — List authorized users/channels (sudo/owner)\n"
    "• <code>/restart</code> / <code>/stop</code> — Restart the bot (authorized)\n"
    "• Send <code>/cancel</code> anytime during prompts to abort."
)

RES_MAP = {
    "144": ("256x144", "144"),
    "240": ("426x240", "240"),
    "360": ("640x360", "360"),
    "480": ("854x480", "480"),
    "720": ("1280x720", "720"),
    "1080": ("1920x1080", "1080"),
}


def is_owner(msg: Message) -> bool:
    return bool(OWNER_ID and msg.from_user and msg.from_user.id == OWNER_ID)


def is_sudo_or_owner(msg: Message) -> bool:
    return bool(msg.from_user and (msg.from_user.id == OWNER_ID or msg.from_user.id in SUDO_USERS))


def is_authorized(msg: Message) -> bool:
    if is_sudo_or_owner(msg):
        return True
    if msg.chat and msg.chat.id in AUTH_CHANNELS:
        return True
    return False


async def listen_message(
    client: Client,
    chat_id: int,
    user_id: int | None = None,
    timeout: int = 300,
) -> Message:
    """Wait for the next message in a chat without needing pyromod."""
    loop = asyncio.get_running_loop()
    future: asyncio.Future[Message] = loop.create_future()

    async def _on_reply(_: Client, msg: Message) -> None:
        if msg.chat.id != chat_id:
            return
        if user_id is not None and msg.from_user is not None and msg.from_user.id != user_id:
            return
        if not future.done():
            future.set_result(msg)

    handler = MessageHandler(_on_reply, filters.chat(chat_id))
    client.add_handler(handler, group=100)
    try:
        return await asyncio.wait_for(future, timeout=timeout)
    finally:
        client.remove_handler(handler, group=100)


def _is_cancel(msg: Message) -> bool:
    return (msg.text or "").strip().lower() == "/cancel"


def _extract_links(lines: list[str]) -> list[tuple[str, str]]:
    """Extract (title, url) pairs while keeping http/https schemes and title colons intact."""
    links: list[tuple[str, str]] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        match = re.search(r"https?://\S+", line)
        if not match:
            continue
        url = match.group(0).strip()
        title = line[: match.start()].rstrip(" :-\t").strip()
        if not title:
            title = f"Item {len(links) + 1}"
        links.append((title, url))
    return links


def _rewrite_drive_url(url: str) -> tuple[str, bool]:
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    if "drive.google.com" not in host:
        return url, False
    match = re.search(r"/file/d/([^/]+)", parsed.path)
    if match:
        return f"https://drive.google.com/uc?export=download&id={match.group(1)}", True
    return url, True


def _is_protected_stream(url: str) -> bool:
    lower = url.lower()
    path = urllib.parse.urlparse(lower).path
    return "/drm/" in lower or path.endswith(".mpd")


@bot.on_callback_query(filters.regex("^show_help$"))
async def help_callback(_, query):
    await query.answer()
    await query.message.reply_text(HELP_TEXT, parse_mode=enums.ParseMode.HTML)


@bot.on_message(filters.command(["start"]))
async def start_command(client: Client, message: Message):
    photo_url = random.choice(IMAGE_URLS)
    try:
        await client.send_photo(
            chat_id=message.chat.id,
            photo=photo_url,
            caption=START_CAPTION,
            reply_markup=START_KEYBOARD,
            parse_mode=enums.ParseMode.HTML,
        )
    except Exception:
        await message.reply_text(
            START_CAPTION,
            reply_markup=START_KEYBOARD,
            parse_mode=enums.ParseMode.HTML,
        )


@bot.on_message(filters.command(["help"]))
async def help_command(_, msg: Message):
    await msg.reply_text(HELP_TEXT, parse_mode=enums.ParseMode.HTML)


@bot.on_message(filters.command(["stop", "restart"]))
async def restart_handler(_, m: Message):
    if not is_authorized(m):
        await m.reply_text("🚫 You are not authorized to use this command.")
        return
    await m.reply_text("🔮 Restarting bot...", quote=True)
    os.execl(sys.executable, sys.executable, *sys.argv)


@bot.on_message(filters.command("sudo"))
async def sudo_command(_, message: Message):
    if not is_owner(message):
        await message.reply_text("🚫 Only the owner can manage sudo users.")
        return
    args = (message.text or "").split()
    if len(args) < 3:
        await message.reply_text(
            "<b>Usage:</b> <code>/sudo add &lt;user_id&gt;</code> or <code>/sudo remove &lt;user_id&gt;</code>",
            parse_mode=enums.ParseMode.HTML,
        )
        return
    action = args[1].lower()
    try:
        target_id = int(args[2])
    except ValueError:
        await message.reply_text("⚠️ User ID must be a valid integer.")
        return

    if action == "add":
        if target_id not in SUDO_USERS:
            SUDO_USERS.append(target_id)
            await message.reply_text(
                f"✅ User <code>{target_id}</code> added to sudo list (note: resets on restart unless set in SUDO_USERS env).",
                parse_mode=enums.ParseMode.HTML,
            )
        else:
            await message.reply_text(f"⚠️ User <code>{target_id}</code> is already in sudo list.", parse_mode=enums.ParseMode.HTML)
    elif action == "remove":
        if target_id == OWNER_ID:
            await message.reply_text("🚫 The owner cannot be removed.")
        elif target_id in SUDO_USERS:
            SUDO_USERS.remove(target_id)
            await message.reply_text(f"✅ User <code>{target_id}</code> removed from sudo list.", parse_mode=enums.ParseMode.HTML)
        else:
            await message.reply_text(f"⚠️ User <code>{target_id}</code> is not in sudo list.", parse_mode=enums.ParseMode.HTML)
    else:
        await message.reply_text(
            "<b>Usage:</b> <code>/sudo add &lt;user_id&gt;</code> or <code>/sudo remove &lt;user_id&gt;</code>",
            parse_mode=enums.ParseMode.HTML,
        )


@bot.on_message(filters.command("userlist"))
async def list_users(_, msg: Message):
    if not is_sudo_or_owner(msg):
        await msg.reply_text("🚫 You are not authorized to use this command.")
        return
    sudo_lines = "\n".join(f"• <code>{uid}</code>" for uid in SUDO_USERS) or "• None"
    chan_lines = "\n".join(f"• <code>{cid}</code>" for cid in AUTH_CHANNELS) or "• None"
    await msg.reply_text(
        f"<b>Owner ID:</b> <code>{OWNER_ID}</code>\n\n"
        f"<b>Sudo Users:</b>\n{sudo_lines}\n\n"
        f"<b>Authorized Channels:</b>\n{chan_lines}",
        parse_mode=enums.ParseMode.HTML,
    )


@bot.on_message(filters.command("cookies") & filters.private)
async def cookies_handler(client: Client, m: Message):
    if not is_authorized(m):
        await m.reply_text("🚫 You are not authorized to use this command.")
        return
    await m.reply_text("Please upload the cookies file (<code>.txt</code> format).", quote=True, parse_mode=enums.ParseMode.HTML)
    downloaded_path = None
    try:
        input_msg = await listen_message(client, m.chat.id, m.from_user.id if m.from_user else None)
        if _is_cancel(input_msg):
            await m.reply_text("Cancelled.")
            return
        if not input_msg.document or not (input_msg.document.file_name or "").lower().endswith(".txt"):
            await m.reply_text("⚠️ Invalid file type. Please upload a .txt file.")
            return
        downloaded_path = await input_msg.download(file_name=os.path.join(DOWNLOAD_DIR, "uploaded_cookies.txt"))
        with open(downloaded_path, "r", encoding="utf-8") as src:
            content = src.read()
        os.makedirs(os.path.dirname(COOKIES_FILE_PATH) or ".", exist_ok=True)
        with open(COOKIES_FILE_PATH, "w", encoding="utf-8") as dst:
            dst.write(content)
        await input_msg.reply_text(
            f"✅ Cookies updated and saved to <code>{html.escape(COOKIES_FILE_PATH)}</code>.",
            parse_mode=enums.ParseMode.HTML,
        )
    except asyncio.TimeoutError:
        await m.reply_text("⌛ Timed out waiting for cookies file.")
    except Exception as exc:
        await m.reply_text(f"⚠️ Error: {html.escape(str(exc))}", parse_mode=enums.ParseMode.HTML)
    finally:
        if downloaded_path and os.path.exists(downloaded_path):
            os.remove(downloaded_path)


@bot.on_message(filters.command("e2t"))
async def edit_txt(client: Client, message: Message):
    if not is_authorized(message):
        await message.reply_text("🚫 You are not authorized to use this command.")
        return
    uid = message.from_user.id if message.from_user else None
    await message.reply_text("📝 Please upload your <code>.txt</code> file.", parse_mode=enums.ParseMode.HTML)

    uploaded_path = None
    final_path = None
    try:
        input_msg = await listen_message(client, message.chat.id, uid)
        if _is_cancel(input_msg):
            await message.reply_text("Cancelled.")
            return
        if not input_msg.document or not (input_msg.document.file_name or "").lower().endswith(".txt"):
            await message.reply_text("⚠️ Please upload a valid .txt file.")
            return

        orig_name = os.path.splitext(input_msg.document.file_name)[0]
        uploaded_path = await input_msg.download(
            file_name=os.path.join(DOWNLOAD_DIR, f"{helper.sanitize_filename(orig_name)}_in.txt")
        )

        await message.reply_text("Send output file name, or send <code>d</code> for default.", parse_mode=enums.ParseMode.HTML)
        name_msg = await listen_message(client, message.chat.id, uid)
        if _is_cancel(name_msg):
            await message.reply_text("Cancelled.")
            return
        chosen = (name_msg.text or "d").strip()
        out_base = orig_name if chosen.lower() == "d" else chosen
        final_path = os.path.join(DOWNLOAD_DIR, f"{helper.sanitize_filename(out_base)}.txt")

        with open(uploaded_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()

        subjects: dict[str, dict[str, list[str]]] = {}
        current_subject: str | None = None
        for raw in lines:
            stripped = raw.strip()
            if not stripped:
                continue
            url_match = re.search(r"https?://\S+", stripped)
            if url_match:
                url = url_match.group(0).strip()
                title = stripped[: url_match.start()].rstrip(" :-\t").strip() or "Untitled"
                subjects.setdefault(title, {"links": [], "topics": []})
                subjects[title]["links"].append(url)
                current_subject = title
            elif stripped.startswith("-") and current_subject:
                subjects[current_subject]["topics"].append(stripped.lstrip("- ").strip())

        with open(final_path, "w", encoding="utf-8") as f:
            for title in sorted(subjects):
                data = subjects[title]
                for link in data["links"]:
                    f.write(f"{title}: {link}\n")
                for topic in sorted(data["topics"]):
                    f.write(f"- {topic}\n")

        await message.reply_document(document=final_path, caption="📥 Sorted .txt file ready.")
    except asyncio.TimeoutError:
        await message.reply_text("⌛ Timed out waiting for input.")
    except Exception as exc:
        await message.reply_text(f"⚠️ Error: {html.escape(str(exc))}", parse_mode=enums.ParseMode.HTML)
    finally:
        for path in (uploaded_path, final_path):
            if path and os.path.exists(path):
                os.remove(path)


@bot.on_message(filters.command("yt2txt"))
async def ytplaylist_to_txt(client: Client, message: Message):
    if not is_owner(message):
        await message.reply_text("🚫 This command is only for the owner.")
        return
    uid = message.from_user.id if message.from_user else None
    editable = await message.reply_text("📥 Send the YouTube playlist or channel URL:")
    file_path = None
    try:
        input_msg = await listen_message(client, message.chat.id, uid)
        if _is_cancel(input_msg):
            await editable.edit_text("Cancelled.")
            return
        youtube_url = (input_msg.text or "").strip()
        if not youtube_url.startswith(("http://", "https://")):
            await editable.edit_text("⚠️ Please send a valid HTTP/HTTPS URL.")
            return

        await editable.edit_text("⏳ Extracting video list...")
        title, videos = await asyncio.to_thread(helper.get_all_videos, youtube_url)
        if not videos:
            await editable.edit_text("⚠️ Unable to retrieve videos. Check the URL.")
            return

        file_path = helper.save_to_file(videos, title or "youtube_list", output_dir=DOWNLOAD_DIR)
        await message.reply_document(
            document=file_path,
            caption=f"<b>{html.escape(title or 'Playlist')}</b> ({len(videos)} items)",
            parse_mode=enums.ParseMode.HTML,
        )
        await editable.delete()
    except asyncio.TimeoutError:
        await editable.edit_text("⌛ Timed out waiting for URL.")
    except Exception as exc:
        await editable.edit_text(f"⚠️ Error: {html.escape(str(exc))}", parse_mode=enums.ParseMode.HTML)
    finally:
        if file_path and os.path.exists(file_path):
            os.remove(file_path)


@bot.on_message(filters.command(["tushar"]))
async def upload(client: Client, m: Message):
    if not is_authorized(m):
        await m.reply_text("🚫 You are not authorized to use this bot.")
        return
    uid = m.from_user.id if m.from_user else None

    editable = await m.reply_text("⚡ Send your <code>.txt</code> file.", parse_mode=enums.ParseMode.HTML)
    txt_path = None
    custom_thumb_path = None

    try:
        doc_msg = await listen_message(client, m.chat.id, uid)
        if _is_cancel(doc_msg):
            await editable.edit_text("Cancelled.")
            return
        if not doc_msg.document:
            await editable.edit_text("⚠️ Please upload a valid .txt document.")
            return

        orig_base = os.path.splitext(doc_msg.document.file_name or "batch")[0]
        txt_path = await doc_msg.download(
            file_name=os.path.join(DOWNLOAD_DIR, f"{helper.sanitize_filename(orig_base)}.txt")
        )
        try:
            await doc_msg.delete()
        except Exception:
            pass

        with open(txt_path, "r", encoding="utf-8", errors="replace") as f:
            links = _extract_links(f.read().splitlines())
        os.remove(txt_path)
        txt_path = None

        if not links:
            await editable.edit_text("⚠️ No valid HTTP/HTTPS links found in that file.")
            return

        pdf_count = img_count = zip_count = video_count = 0
        for _, url in links:
            path_lower = urllib.parse.urlparse(url).path.lower()
            if path_lower.endswith(".pdf"):
                pdf_count += 1
            elif path_lower.endswith((".png", ".jpeg", ".jpg", ".webp")):
                img_count += 1
            elif path_lower.endswith(".zip"):
                zip_count += 1
            else:
                video_count += 1

        await editable.edit_text(
            f"<b>Total links found:</b> <code>{len(links)}</code>\n"
            f"• Video: <code>{video_count}</code> | PDF: <code>{pdf_count}</code>\n"
            f"• Img: <code>{img_count}</code> | ZIP: <code>{zip_count}</code>\n\n"
            f"Send starting index (<code>1</code> to <code>{len(links)}</code>):",
            parse_mode=enums.ParseMode.HTML,
        )
        idx_msg = await listen_message(client, m.chat.id, uid)
        if _is_cancel(idx_msg):
            await editable.edit_text("Cancelled.")
            return
        try:
            start_idx = int((idx_msg.text or "1").strip())
        except ValueError:
            start_idx = 1
        start_idx = max(1, min(start_idx, len(links)))
        try:
            await idx_msg.delete()
        except Exception:
            pass

        await editable.edit_text("📚 Enter batch name (or send <code>1</code> for filename default):", parse_mode=enums.ParseMode.HTML)
        batch_msg = await listen_message(client, m.chat.id, uid)
        if _is_cancel(batch_msg):
            await editable.edit_text("Cancelled.")
            return
        raw_batch = (batch_msg.text or "1").strip()
        b_name = orig_base if raw_batch == "1" else raw_batch
        try:
            await batch_msg.delete()
        except Exception:
            pass

        await editable.edit_text(
            "📸 Enter resolution (<code>144</code>, <code>240</code>, <code>360</code>, <code>480</code>, <code>720</code>, <code>1080</code>):",
            parse_mode=enums.ParseMode.HTML,
        )
        res_msg = await listen_message(client, m.chat.id, uid)
        if _is_cancel(res_msg):
            await editable.edit_text("Cancelled.")
            return
        raw_res = (res_msg.text or "720").strip()
        res_label, height_limit = RES_MAP.get(raw_res, ("1280x720", "720"))
        try:
            await res_msg.delete()
        except Exception:
            pass

        await editable.edit_text(
            "📛 Enter credit name (<code>1</code> for default, or <code>Name, https://link</code>):",
            parse_mode=enums.ParseMode.HTML,
        )
        cr_msg = await listen_message(client, m.chat.id, uid)
        if _is_cancel(cr_msg):
            await editable.edit_text("Cancelled.")
            return
        raw_cr = (cr_msg.text or "1").strip()
        if raw_cr == "1":
            cr_html = "TXT Uploader"
        elif "," in raw_cr:
            name_part, link_part = raw_cr.split(",", 1)
            safe_name = html.escape(name_part.strip())
            clean_link = link_part.strip()
            if clean_link.startswith(("http://", "https://")):
                cr_html = f'<a href="{html.escape(clean_link, quote=True)}">{safe_name}</a>'
            else:
                cr_html = html.escape(raw_cr)
        else:
            cr_html = html.escape(raw_cr)
        try:
            await cr_msg.delete()
        except Exception:
            pass

        await editable.edit_text(
            "🖼 Send thumbnail image URL (HTTP/HTTPS), or send <code>no</code> for auto-thumbnail:",
            parse_mode=enums.ParseMode.HTML,
        )
        thumb_msg = await listen_message(client, m.chat.id, uid)
        if _is_cancel(thumb_msg):
            await editable.edit_text("Cancelled.")
            return
        raw_thumb = (thumb_msg.text or "no").strip()
        try:
            await thumb_msg.delete()
        except Exception:
            pass

        thumb = "no"
        if raw_thumb.lower().startswith(("http://", "https://")):
            dl_thumb = os.path.join(DOWNLOAD_DIR, f"batch_thumb_{m.id}.jpg")
            saved_thumb = await helper.download_file(raw_thumb, dl_thumb, timeout_sec=30)
            if saved_thumb:
                thumb = saved_thumb
                custom_thumb_path = saved_thumb

        await editable.delete()

        failed_count = 0
        succeeded_count = 0
        safe_batch = html.escape(b_name)

        for idx in range(start_idx - 1, len(links)):
            count = idx + 1
            raw_title, raw_url = links[idx]
            url, is_drive = _rewrite_drive_url(raw_url)
            safe_title = helper.sanitize_filename(raw_title, max_len=60)
            display_title = html.escape(raw_title[:80])
            base_path = os.path.join(DOWNLOAD_DIR, f"{str(count).zfill(3)}_{safe_title}")
            path_lower = urllib.parse.urlparse(url).path.lower()
            host_lower = (urllib.parse.urlparse(url).hostname or "").lower()

            cc_vid = (
                f"<b>[🎬] ID:</b> <code>{str(count).zfill(3)}</code>\n"
                f"<b>Title:</b> {display_title} ({res_label})\n"
                f"<pre>Batch: {safe_batch}</pre>\n"
                f"<b>By:</b> {cr_html}"
            )
            cc_doc = (
                f"<b>[📁] ID:</b> <code>{str(count).zfill(3)}</code>\n"
                f"<b>Title:</b> {display_title}\n"
                f"<pre>Batch: {safe_batch}</pre>\n"
                f"<b>By:</b> {cr_html}"
            )

            try:
                if _is_protected_stream(url):
                    await m.reply_text(
                        f"⏭ <b>Skipped protected/DRM stream #{count}:</b> {display_title}",
                        parse_mode=enums.ParseMode.HTML,
                    )
                    failed_count += 1
                    continue

                if is_drive or path_lower.endswith(".pdf"):
                    dest = f"{base_path}.pdf"
                    saved = await helper.download_file(url, dest)
                    if not saved:
                        saved = await asyncio.to_thread(helper.download_with_cloudscraper, url, dest)
                    if saved and await helper.send_doc(m, saved, cc_doc):
                        succeeded_count += 1
                    else:
                        raise RuntimeError("PDF/Drive download failed")

                elif path_lower.endswith((".jpg", ".jpeg", ".png", ".webp")):
                    ext = os.path.splitext(path_lower)[1] or ".jpg"
                    dest = f"{base_path}{ext}"
                    saved = await helper.download_file(url, dest)
                    if not saved:
                        saved = await asyncio.to_thread(helper.download_with_cloudscraper, url, dest)
                    if not saved:
                        raise RuntimeError("Image download failed")
                    try:
                        try:
                            await m.reply_photo(photo=saved, caption=cc_doc, parse_mode=enums.ParseMode.HTML)
                        except FloodWait as fw:
                            await asyncio.sleep(fw.value)
                            await m.reply_photo(photo=saved, caption=cc_doc, parse_mode=enums.ParseMode.HTML)
                        except Exception:
                            await m.reply_document(document=saved, caption=cc_doc, parse_mode=enums.ParseMode.HTML)
                        succeeded_count += 1
                    finally:
                        if os.path.exists(saved):
                            os.remove(saved)

                elif path_lower.endswith(".zip"):
                    dest = f"{base_path}.zip"
                    saved = await helper.download_file(url, dest, timeout_sec=300)
                    if saved and await helper.send_doc(m, saved, cc_doc):
                        succeeded_count += 1
                    else:
                        raise RuntimeError("ZIP download failed")

                else:
                    remaining = len(links) - count
                    prog = await m.reply_text(
                        f"<b>📥 Downloading ({count}/{len(links)})</b>\n"
                        f"<b>Name:</b> <code>{html.escape(safe_title)}</code>\n"
                        f"<b>Quality:</b> <code>{res_label}</code> | <b>Left:</b> <code>{remaining}</code>",
                        parse_mode=enums.ParseMode.HTML,
                    )
                    is_yt = "youtube.com" in host_lower or "youtu.be" in host_lower
                    if is_yt:
                        ytf = (
                            f"b[height<={height_limit}][ext=mp4]/"
                            f"bv[height<={height_limit}][ext=mp4]+ba[ext=m4a]/"
                            f"b[ext=mp4]/b"
                        )
                    else:
                        ytf = (
                            f"b[height<={height_limit}]/"
                            f"bv[height<={height_limit}]+ba/b/bv+ba"
                        )

                    cmd = [
                        "yt-dlp",
                        "-R",
                        "10",
                        "--fragment-retries",
                        "10",
                        "--no-playlist",
                        "-f",
                        ytf,
                        "-o",
                        f"{base_path}.%(ext)s",
                    ]
                    if is_yt and os.path.isfile(COOKIES_FILE_PATH) and os.path.getsize(COOKIES_FILE_PATH) > 0:
                        cmd.extend(["--cookies", COOKIES_FILE_PATH])
                    cmd.extend(["--", url])

                    filename = await helper.download_video(cmd, base_path, use_aria2=True)
                    if not filename:
                        try:
                            await prog.delete()
                        except Exception:
                            pass
                        raise RuntimeError("Video download failed")

                    ok = await helper.send_vid(m, cc_vid, filename, thumb, html.escape(safe_title), prog)
                    if ok:
                        succeeded_count += 1
                    else:
                        raise RuntimeError("Video upload failed")

                await asyncio.sleep(1)

            except FloodWait as exc:
                await asyncio.sleep(exc.value)
                failed_count += 1
            except Exception as exc:
                LOGGER.warning("Failed item #%d (%s): %s", count, url, exc)
                failed_count += 1
                await m.reply_text(
                    f"‼️ <b>Download Failed (#{count})</b>\n"
                    f"<b>Name:</b> {display_title}\n"
                    f"<b>Reason:</b> <code>{html.escape(str(exc))}</code>",
                    parse_mode=enums.ParseMode.HTML,
                )
                continue

        await m.reply_text(
            f"<b>✨ Batch Summary</b>\n"
            f"<b>Batch:</b> {safe_batch}\n"
            f"<b>Range:</b> <code>{start_idx} - {len(links)}</code>\n"
            f"<b>Uploaded:</b> <code>{succeeded_count}</code> | <b>Failed:</b> <code>{failed_count}</code>\n"
            f"<b>By:</b> {cr_html}",
            parse_mode=enums.ParseMode.HTML,
        )

    except asyncio.TimeoutError:
        await m.reply_text("⌛ Timed out waiting for your reply.")
    except Exception as exc:
        LOGGER.exception("Batch handler error")
        await m.reply_text(f"⚠️ Error: {html.escape(str(exc))}", parse_mode=enums.ParseMode.HTML)
    finally:
        if txt_path and os.path.exists(txt_path):
            os.remove(txt_path)
        if custom_thumb_path and os.path.exists(custom_thumb_path):
            os.remove(custom_thumb_path)


if __name__ == "__main__":
    LOGGER.info("Starting TXT Uploader Bot...")
    bot.run()
