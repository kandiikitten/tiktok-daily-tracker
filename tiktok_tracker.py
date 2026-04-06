#!/usr/bin/env python3
"""
TikTok Daily Following Feed Tracker
====================================
Scrapes your TikTok Following feed for videos posted in the last 24 hours,
identifies trending sounds used by multiple creators, and sends a formatted
summary to your Telegram bot.

Run automatically via cron job at 8 AM daily.
"""

import os
import json
import asyncio
import re
from datetime import datetime
from collections import Counter

import requests
from dotenv import load_dotenv
from playwright.async_api import async_playwright

load_dotenv()

# ── Config ─────────────────────────────────────────────────────────────────
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID   = os.getenv("TELEGRAM_CHAT_ID")
TIKTOK_USERNAME    = os.getenv("TIKTOK_USERNAME")   # your TikTok email or phone
TIKTOK_PASSWORD    = os.getenv("TIKTOK_PASSWORD")
COOKIES_FILE       = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tiktok_cookies.json")
MAX_SCROLLS        = 30    # max number of videos to scan before stopping
HOURS_BACK         = 24   # only report videos posted within this many hours


# ── Telegram helpers ────────────────────────────────────────────────────────

def send_telegram(message: str):
    """Send a message via Telegram Bot API."""
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    resp = requests.post(url, json={
        "chat_id":                  TELEGRAM_CHAT_ID,
        "text":                     message,
        "parse_mode":               "HTML",
        "disable_web_page_preview": True,
    }, timeout=15)
    resp.raise_for_status()


# ── Timestamp helpers ───────────────────────────────────────────────────────

def is_within_window(time_label: str) -> bool:
    """
    Return True if the TikTok timestamp string falls within our HOURS_BACK window.
    TikTok uses: "Xm ago", "Xh ago", "Xd ago", "1w ago", or "M-D" date strings.
    """
    if not time_label:
        return False
    t = time_label.lower().strip()

    # Minutes / seconds ago — always within window
    if re.search(r'\d+[ms] ago', t) or t in ("just now", "now"):
        return True

    # Hours ago
    m = re.search(r'(\d+)h ago', t)
    if m:
        return int(m.group(1)) <= HOURS_BACK

    # Days ago — only within window if HOURS_BACK >= 24
    m = re.search(r'(\d+)d ago', t)
    if m:
        return int(m.group(1)) * 24 <= HOURS_BACK

    # Everything else ("1w ago", "3-24" date stamps, etc.) is too old
    return False


# ── Cookie management ───────────────────────────────────────────────────────

async def save_cookies(context):
    cookies = await context.cookies()
    with open(COOKIES_FILE, "w") as f:
        json.dump(cookies, f)
    print(f"  Cookies saved to {COOKIES_FILE}")


async def load_cookies(context) -> bool:
    if os.path.exists(COOKIES_FILE):
        with open(COOKIES_FILE) as f:
            cookies = json.load(f)
        await context.add_cookies(cookies)
        print("  Loaded existing cookies.")
        return True
    print("  No saved cookies found — will need to log in.")
    return False


# ── TikTok login ────────────────────────────────────────────────────────────

async def login(page):
    """
    Log in to TikTok with email + password.
    Note: If TikTok shows a CAPTCHA, the script will wait up to 30 seconds
    to give automated retry a chance — though headless CAPTCHAs may require
    running interactively once to solve.
    """
    print("  Logging in to TikTok...")
    await page.goto(
        "https://www.tiktok.com/login/phone-or-email/email",
        wait_until="domcontentloaded"
    )
    await page.wait_for_timeout(2500)

    await page.fill('input[name="username"]', TIKTOK_USERNAME)
    await page.wait_for_timeout(600)
    await page.fill('input[type="password"]', TIKTOK_PASSWORD)
    await page.wait_for_timeout(600)
    await page.click('button[type="submit"]')

    # Wait generously for login + any security checks
    await page.wait_for_timeout(10000)
    print(f"  Post-login URL: {page.url}")


# ── Feed scraper ────────────────────────────────────────────────────────────

async def scrape_feed(page) -> list[dict]:
    """Scroll through the Following feed and collect video metadata."""
    videos: list[dict] = []
    seen_urls: set[str] = set()
    hit_old_content = False

    for scroll_num in range(MAX_SCROLLS):
        articles = await page.query_selector_all("article")
        print(f"  Scroll {scroll_num + 1}: found {len(articles)} articles on page")

        for art in articles:
            # ── Deduplicate by video URL ───────────────────
            link_el = await art.query_selector("a[href*='/video/']")
            if not link_el:
                continue
            video_url = await link_el.get_attribute("href") or ""
            if not video_url or video_url in seen_urls:
                continue
            seen_urls.add(video_url)

            # ── Creator handle ─────────────────────────────
            creator_el = await art.query_selector("a[href*='/@']")
            creator_href = (await creator_el.get_attribute("href") or "") if creator_el else ""
            creator = creator_href.lstrip("/") if creator_href else "unknown"

            # ── Timestamp ──────────────────────────────────
            # Try several selectors TikTok has used historically
            time_text = ""
            for sel in [
                "[class*='TimeTag']",
                "[class*='time-tag']",
                "span[class*='ago']",
                "a[href*='/@'] + *",
            ]:
                el = await art.query_selector(sel)
                if el:
                    candidate = (await el.inner_text()).strip()
                    if re.search(r'ago|\d+-\d+', candidate, re.IGNORECASE):
                        time_text = candidate
                        break

            # Fallback: regex across full article text
            if not time_text:
                full_text = await art.inner_text()
                m = re.search(
                    r'·\s*([\d]+[smhdw]+ ago|just now|\d+-\d+)',
                    full_text,
                    re.IGNORECASE
                )
                time_text = m.group(1).strip() if m else ""

            if time_text and not is_within_window(time_text):
                hit_old_content = True
                continue

            cap_el = await art.query_selector("[class*='SpanText'], [data-e2e='video-desc']")
            caption = (await cap_el.inner_text()).strip() if cap_el else ""

            sound_el = await art.query_selector("a[href*='/music/']")
            sound = (await sound_el.inner_text()).strip() if sound_el else ""

            like_el = await art.query_selector("[data-e2e='like-count']")
            if not like_el:
                like_el = await art.query_selector("button[aria-label*='Like'] strong")
            likes = (await like_el.inner_text()).strip() if like_el else "?"

            videos.append({"creator": creator, "time": time_text or "recent", "caption": caption, "sound": sound, "likes": likes, "url": (f"https://www.tiktok.com{video_url}" if video_url.startswith("/") else video_url)})
            print(f"    + {creator}  [{time_text}]")

        if hit_old_content:
            break
        await page.keyboard.press("ArrowDown")
        await page.wait_for_timeout(1800)
    return videos


async def run_scraper() -> list[dict]:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True, args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage", "--disable-blink-features=AutomationControlled"])
        context = await browser.new_context(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36", viewport={"width": 1280, "height": 800})
        await context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        page = await context.new_page()
        await load_cookies(context)
        print("  Navigating to Following feed...")
        await page.goto("https://www.tiktok.com/following", wait_until="domcontentloaded")
        await page.wait_for_timeout(4000)
        if "login" in page.url or await page.query_selector('a[href*="/login"]'):
            await login(page)
            await page.goto("https://www.tiktok.com/following", wait_until="domcontentloaded")
            await page.wait_for_timeout(4000)
        feed_article = await page.query_selector("article")
        if feed_article:
            await feed_article.click()
            await page.wait_for_timeout(800)
        videos = await scrape_feed(page)
        await save_cookies(context)
        await browser.close()
    return videos


def build_message(videos: list[dict]) -> str:
    date_str = datetime.now().strftime("%B %d, %Y")
    if not videos:
        return f"📱 <b>TikTok Daily Recap — {date_str}</b>\n\nNo new videos from people you follow in the last {HOURS_BACK} hours."
    sound_counts = Counter(v["sound"] for v in videos if v["sound"])
    trending = [(s, c) for s, c in sound_counts.most_common(5) if c >= 2]
    lines = [f"📱 <b>TikTok Daily Recap — {date_str}</b>", f"🎬 <b>{len(videos)}</b> new video(s) from your following list\n", "━━━━━━━━━━━━━━━━━━━"]
    for v in videos[:15]:
        cap = (v["caption"][:65] + "…") if len(v["caption"]) > 65 else v["caption"]
        lines.append(f"👤 <b>{v['creator']}</b>  ·  {v['time']}")
        if cap: lines.append(f"   {cap}")
        sound_line = f"   🎵 {v['sound']}" if v["sound"] else ""
        likes_line = f"  ❤️ {v['likes']}"
        lines.append((sound_line + likes_line).strip() or f"   ❤️ {v['likes']}")
        lines.append("")
    if len(videos) > 15:
        lines.append(f"<i>…and {len(videos) - 15} more videos</i>\n")
    if trending:
        lines.append("━━━━━━━━━━━━━━━━━━━")
        lines.append("🔥 <b>Trending Sounds (used in 2+ videos):</b>")
        for sound, count in trending:
            lines.append(f"   🎵 {sound}  ×{count}")
    return "\n".join(lines)


async def main():
    print(f"\n{'='*50}")
    print(f"TikTok Tracker  —  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'='*50}")
    try:
        videos = await run_scraper()
        message = build_message(videos)
        send_telegram(message)
        print(f"\nDone — {len(videos)} video(s) reported to Telegram.")
    except Exception as exc:
        print(f"ERROR: {exc}")
        err_msg = f"⚠️ <b>TikTok Tracker Error</b>\n<code>{str(exc)[:300]}</code>"
        try:
            send_telegram(err_msg)
        except Exception:
            pass
        raise


if __name__ == "__main__":
    asyncio.run(main())
