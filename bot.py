"""Private Telegram bot: send a Spotify link, get MP3 files back."""
import asyncio
import json
import logging
import os
import re
import signal
import sys
import tempfile
from pathlib import Path

from telegram import Update
from telegram.error import BadRequest
from telegram.ext import (Application, CommandHandler, ContextTypes,
                          MessageHandler, filters)

TOKEN = os.environ["BOT_TOKEN"]
ALLOWED = {int(x) for x in os.environ.get("ALLOWED_USERS", "").split(",") if x.strip()}
INDEX_CHATS = {int(x) for x in os.environ.get("INDEX_CHATS", "").split(",") if x.strip()}
PROXY = os.environ.get("PROXY", "").strip()  # optional HTTP proxy
COOKIES = os.environ.get("COOKIE_FILE", "").strip()  # optional YouTube cookies
TIMEOUT = 30 * 60  # seconds per link
MAX_BYTES = 50 * 1000 * 1000  # Telegram bot upload limit

LINK = re.compile(
    r"https://open\.spotify\.com/(?:intl-[a-zA-Z-]+/)?"
    r"(?:track|album|playlist)/[A-Za-z0-9]+")

lock = asyncio.Lock()  # one download at a time

# track ID -> Telegram file_id
CACHE_FILE = Path(__file__).with_name("cache.json")
try:
    cache = json.loads(CACHE_FILE.read_text())
except (OSError, ValueError):
    cache = {}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # keeps the token out of logs
log = logging.getLogger("bot")


async def run_spotdl(link: str, folder: str) -> tuple[int, str]:
    args = [sys.executable, "-m", "spotdl", "download", link,
            "--format", "mp3", "--output", "{artists} - {title}.{output-ext}"]
    env = dict(os.environ, PYTHONUTF8="1")
    env.pop("BOT_TOKEN", None)
    if PROXY:
        args += ["--proxy", PROXY]
        env.update(HTTP_PROXY=PROXY, HTTPS_PROXY=PROXY)
    if COOKIES:
        args += ["--cookie-file", COOKIES]

    process = await asyncio.create_subprocess_exec(
        *args, cwd=folder, env=env, start_new_session=True,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        output, _ = await asyncio.wait_for(process.communicate(), TIMEOUT)
    except asyncio.TimeoutError:
        os.killpg(process.pid, signal.SIGKILL)  # also stops ffmpeg
        await process.wait()
        return -1, "Timed out."
    return process.returncode, output.decode(errors="replace")


async def find_track_id(query: str) -> tuple[str, str] | None:
    """Ask spotDL to match 'artist - title' to a Spotify track."""
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "q.spotdl"
        args = [sys.executable, "-m", "spotdl", "save", query, "--save-file", str(out)]
        env = dict(os.environ, PYTHONUTF8="1")
        env.pop("BOT_TOKEN", None)
        if PROXY:
            args += ["--proxy", PROXY]
            env.update(HTTP_PROXY=PROXY, HTTPS_PROXY=PROXY)
        process = await asyncio.create_subprocess_exec(
            *args, cwd=folder, env=env, start_new_session=True,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        try:
            await asyncio.wait_for(process.wait(), 120)
        except asyncio.TimeoutError:
            os.killpg(process.pid, signal.SIGKILL)
            return None
        try:
            song = json.loads(out.read_text())[0]
            return song["song_id"], f'{song["artist"]} - {song["name"]}'
        except (OSError, ValueError, KeyError, IndexError):
            return None


async def index_audio(message) -> tuple[bool, str]:
    """Save a received audio file in the cache. Returns (saved, text)."""
    audio = message.audio
    link = LINK.search(message.caption or "")
    if link and "/track/" in link.group(0):
        track_id, label = link.group(0).rsplit("/", 1)[1], "from caption link"
    elif audio.performer and audio.title:
        async with lock:
            found = await find_track_id(f"{audio.performer} - {audio.title}")
        if not found:
            return False, (f"No match for {audio.performer} - {audio.title}. "
                           "Put the Spotify track link in the caption.")
        track_id, label = found[0], f"matched to {found[1]}"
    else:
        return False, "No artist/title tags. Put the Spotify track link in the caption."
    cache[track_id] = audio.file_id
    CACHE_FILE.write_text(json.dumps(cache))
    return True, f"Saved ({label}). Cache size: {len(cache)}"


async def import_audio(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Forward existing songs to the bot's private chat to add them."""
    if update.effective_user.id not in ALLOWED:
        await start(update, context)
        return
    _, text = await index_audio(update.message)
    await update.message.reply_text(text)


async def index_chat_audio(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Songs posted in an INDEX_CHATS group or channel are saved automatically."""
    message = update.effective_message
    saved, text = await index_audio(message)
    log.info("index chat %s: %s", message.chat_id, text)
    if not saved and message.chat.type != "channel":
        await message.reply_text(text)  # tell the group; channels stay quiet


async def chat_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(f"Chat ID: {update.effective_chat.id}")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id in ALLOWED:
        await update.message.reply_text("Send me a Spotify track, album or playlist link.")
    else:
        await update.message.reply_text(f"Private bot. Your user ID is {user_id}")


async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ALLOWED:
        await start(update, context)
        return

    match = LINK.search(update.message.text)
    if not match:
        await update.message.reply_text("That is not a Spotify track, album or playlist link.")
        return

    link = match.group(0)
    # only single tracks are cached
    track_id = link.rsplit("/", 1)[1] if "/track/" in link else None
    if track_id in cache:
        try:
            await update.message.reply_audio(cache[track_id])
            return
        except BadRequest:
            del cache[track_id]  # no longer valid, download again

    status = await update.message.reply_text("Queued…" if lock.locked() else "Downloading…")
    async with lock:
        with tempfile.TemporaryDirectory() as folder:
            if status.text != "Downloading…":  # was queued
                await status.edit_text("Downloading…")
            code, output = await run_spotdl(link, folder)
            log.info("spotdl exit %s\n%s", code, output[-3000:])

            files = sorted(Path(folder).rglob("*.mp3"))
            if not files:
                await status.edit_text(f"Download failed:\n{output[-1500:]}")
                return

            sent = 0
            for path in files:
                if path.stat().st_size > MAX_BYTES:
                    await update.message.reply_text(f"Too big for Telegram: {path.name}")
                    continue
                try:
                    with path.open("rb") as audio:
                        message = await update.message.reply_audio(
                            audio, filename=path.name,
                            read_timeout=300, write_timeout=300)
                    sent += 1
                    if track_id and message.audio:
                        cache[track_id] = message.audio.file_id
                        CACHE_FILE.write_text(json.dumps(cache))
                except Exception:
                    log.exception("Upload failed")
                    await update.message.reply_text(f"Could not upload: {path.name}")

            note = "" if code == 0 else " Some songs may be missing."
            await status.edit_text(f"Done. Sent {sent} of {len(files)}.{note}")


def main():
    builder = Application.builder().token(TOKEN).concurrent_updates(True)
    if PROXY:
        builder = builder.proxy(PROXY).get_updates_proxy(PROXY)
    app = builder.build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("id", chat_id))
    if INDEX_CHATS:
        app.add_handler(MessageHandler(
            filters.AUDIO & filters.Chat(chat_id=list(INDEX_CHATS)), index_chat_audio))
    app.add_handler(MessageHandler(filters.AUDIO & filters.ChatType.PRIVATE, import_audio))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle))
    app.run_polling()


if __name__ == "__main__":
    main()
