# Abri Spotify Bot

Private Telegram bot that turns Spotify track, album and playlist links into MP3 files, using [spotDL](https://github.com/spotDL/spotify-downloader).

Sample Bot: https://t.me/abrispotifybot 

Songs are matched on YouTube Music by spotDL and sent back as MP3 files with metadata and cover art. Access is limited to the Telegram accounts you list, so strangers cannot use your server.

## Features

- Send a Spotify **track, album or playlist** link and get the MP3 files back.
- **Allowlist:** only Telegram user IDs in `ALLOWED_USERS` can use the bot. Anyone else is shown their own ID.
- **Instant repeats:** after a single track is sent, Telegram's `file_id` is saved in `cache.json`. Asking for the same track again resends it with no download.
- **Import existing songs:** forward music files to the bot in a private chat and it adds them to the cache (Spotify link in the caption, or matched by artist and title).
- **Group or channel indexing:** songs posted in the chats listed in `INDEX_CHATS` are saved to the cache automatically.
- One download at a time, with a 30-minute limit per link, so a stuck download cannot block the bot forever.
- Optional HTTP proxy and YouTube cookies.

## Requirements

- Ubuntu server (any Linux works), Python 3.10 or newer
- `ffmpeg`
- [Deno](https://deno.com) (some YouTube downloads fail without it)
- A bot token from [@BotFather](https://t.me/BotFather)

## Install

```bash
sudo apt update && sudo apt install -y python3-venv ffmpeg unzip curl

curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh

git clone https://github.com/unmoein/Abri-Spotify-Bot.git abri-spotify-bot
cd abri-spotify-bot

python3 -m venv venv
venv/bin/pip install -r requirements.txt
```

## Configure

Copy `.env.example` to `.env` and fill it in:

```bash
cp .env.example .env
chmod 600 .env
nano .env
```

| Variable | Required | Meaning |
|---|---|---|
| `BOT_TOKEN` | yes | Token from @BotFather |
| `ALLOWED_USERS` | yes | Comma-separated Telegram user IDs. Send `/start` to the bot to see yours. |
| `INDEX_CHATS` | no | Comma-separated IDs of groups or channels (the bot must be an admin) whose songs are saved automatically. Send `/id` in a group to get its ID. |
| `PROXY` | no | HTTP proxy, for example `http://127.0.0.1:10809` |
| `COOKIE_FILE` | no | Path to a YouTube `cookies.txt` (Netscape format), needed if YouTube says "Sign in to confirm you're not a bot" |

## Run

Try it first:

```bash
set -a; . ./.env; set +a
venv/bin/python bot.py
```

To keep it running, use the systemd unit in `abri-spotify-bot.service.example`. Edit the paths and user in it, then:

```bash
sudo cp abri-spotify-bot.service.example /etc/systemd/system/abri-spotify-bot.service
sudo systemctl daemon-reload
sudo systemctl enable --now abri-spotify-bot
journalctl -u abri-spotify-bot -f
```

## Updating

```bash
venv/bin/pip install -U spotdl yt-dlp yt-dlp-ejs
sudo systemctl restart abri-spotify-bot
```

Keeping spotDL and yt-dlp current fixes most "download failed" errors.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `Sign in to confirm you're not a bot` | YouTube is blocking the server's IP. Set `COOKIE_FILE` (use a spare account). |
| Downloads fail or hang | Update spotDL and yt-dlp, and check that Deno and ffmpeg are installed. |
| Album or playlist reads very slowly | spotDL does extra work per song. Test with `spotdl save <link> --save-file x.spotdl`. |
| `Conflict: terminated by other getUpdates request` | The bot is running twice. Stop the extra copy. |

## Notes

- The audio comes from YouTube, not Spotify, so quality is usually about 128 kbps.
- Telegram bots can upload files up to 50 MB.
- `cache.json` holds Telegram file IDs. They only work with the same bot token, so delete the file if you switch bots.
- The sample bot runs a newer private version of this project, so it might work faster than the code in this repository.
- Use it only for music you have the right to download. You are responsible for how you use it.
