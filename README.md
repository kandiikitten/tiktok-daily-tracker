# TikTok Daily Feed Tracker 📱

A Python script that scrapes your TikTok **Following** feed every day and sends a summary to your **Telegram** — including new videos and any sounds trending across multiple creators.

Designed to run as a cron job on a server (e.g. Digital Ocean).

---

## What it does

- Logs into your TikTok account (saves session cookies so it only needs to log in once)
- Scans your Following feed for videos posted in the last 24 hours
- Detects sounds used in multiple videos
- Sends a formatted daily recap to your Telegram bot at 8 AM

---

## Requirements

- Python 3.10+
- A Telegram bot (free, takes 2 minutes to set up)
- A TikTok account

---

## Setup

### 1. Clone the repo

```bash
git clone https://github.com/kandiikitten/tiktok-daily-tracker.git
cd tiktok-daily-tracker
```

### 2. Create your Telegram bot

1. Open Telegram and search for **@BotFather**
2. Send `/newbot` and follow the prompts — you'll get a **bot token**
3. Message **@userinfobot** to get your personal **chat ID**
4. Search for your new bot and press **Start**

### 3. Configure environment variables

```bash
cp .env.example .env
nano .env
```

Fill in your values:

```
TELEGRAM_BOT_TOKEN=your_bot_token_here
TELEGRAM_CHAT_ID=your_chat_id_here
TIKTOK_USERNAME=your_tiktok_email_or_phone
TIKTOK_PASSWORD=your_tiktok_password
```

### 4. Install dependencies

```bash
pip3 install -r requirements.txt
python3 -m playwright install chromium
python3 -m playwright install-deps chromium
```

### 5. Run it once to test

```bash
python3 tiktok_tracker.py
```

You should receive a Telegram message within about a minute.

### 6. Schedule the daily cron job

```bash
crontab -e
```

Add this line to run at **8 AM UTC** every day:

```
0 8 * * * cd /root/tiktok-daily-tracker && /usr/bin/python3 tiktok_tracker.py >> /var/log/tiktok_tracker.log 2>&1
```

---

## Files

| File | Description |
|------|-------------|
| `tiktok_tracker.py` | Main script |
| `requirements.txt` | Python dependencies |
| `.env.example` | Environment variable template |
| `.gitignore` | Keeps your secrets out of git |

---

## ⚠️ Important

- **Never commit your `.env` file** -- it contains your passwords
- **Never commit `tiktok_cookies.json`** -- it contains your active session
- Both are excluded by `.gitignore` automatically
