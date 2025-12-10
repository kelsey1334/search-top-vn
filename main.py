import logging
import os
from typing import List, Dict
from urllib.parse import urlparse

import requests
from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

# =========================
# Logging
# =========================
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# =========================
# ENV
# =========================
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
SERPER_API_KEY = os.getenv("SERPER_API_KEY")

# 🇻🇳 Việt Nam mặc định
DEFAULT_GL = "vn"   # country = Vietnam
DEFAULT_HL = "vi"   # language = Vietnamese

SERPER_ENDPOINT = "https://google.serper.dev/search"


# =========================
# Serper API
# =========================
def serper_search(query: str, gl: str = DEFAULT_GL, hl: str = DEFAULT_HL, num: int = 20) -> List[Dict]:
    """
    Gọi Serper Search API, trả về list organic results.

    Kết quả chuẩn hoá: {position, link}
    (title/snippet có nhưng ta không dùng).
    """
    if not SERPER_API_KEY:
        raise RuntimeError("SERPER_API_KEY is not set.")

    headers = {
        "X-API-KEY": SERPER_API_KEY,
        "Content-Type": "application/json",
    }

    payload = {
        "q": query,
        "gl": gl,
        "hl": hl,
        "num": num,  # lấy nhiều hơn 10 để đủ 10 domain sau khi lọc trùng
    }

    try:
        resp = requests.post(
            SERPER_ENDPOINT,
            headers=headers,
            json=payload,
            timeout=15,
        )
        resp.raise_for_status()
    except requests.RequestException as e:
        logger.exception("Serper API error: %s", e)
        raise RuntimeError(f"Serper API error: {e}")

    data = resp.json()
    organic = data.get("organic") or data.get("organic_results") or []

    results = []
    for item in organic:
        link = item.get("link")
        pos = item.get("position")
        if not link:
            continue
        results.append({
            "position": pos,
            "link": link,
        })

    return results


def extract_domain(url: str) -> str:
    """
    Lấy domain từ URL, bỏ www.
    """
    try:
        parsed = urlparse(url)
        host = parsed.netloc or parsed.path
        host = host.lower()
        if host.startswith("www."):
            host = host[4:]
        return host
    except Exception:
        return url


# =========================
# BOT COMMANDS
# =========================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "🇻🇳 Bot check thứ hạng Google (Việt Nam).\n\n"
        "Cách dùng rất đơn giản:\n"
        "➡️ Chỉ cần nhắn từ khóa, ví dụ:\n"
        "<code>hi88</code>\n"
        "<code>nhà cái hi88</code>\n\n"
        "Bot sẽ tự động search và trả về:\n"
        "🏆 Top 1: domain.com\n"
        "⭐ Top 2: domain.com\n"
        "⭐ Top 3: domain.com ...\n\n"
        "Không cần dùng lệnh /s nữa."
    )
    await update.message.reply_text(text, parse_mode="HTML")


# =========================
# TEXT HANDLER (auto search)
# =========================
async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Người dùng chỉ cần nhắn: hi88
    → bot tự search Google VN với từ khóa đó.
    """
    message = update.message
    if not message:
        return

    keyword = (message.text or "").strip()
    if not keyword:
        return

    # Bỏ qua nếu user gửi command (đã có handler riêng cho /start, /help...)
    if keyword.startswith("/"):
        return

    chat_id = update.effective_chat.id
    logger.info("Chat %s keyword: %s", chat_id, keyword)

    msg = await message.reply_text("⏳ Đang lấy kết quả Google Việt Nam...")

    try:
        results = serper_search(keyword)
    except RuntimeError as e:
        await msg.edit_text(f"⚠️ Lỗi API:\n<code>{e}</code>", parse_mode="HTML")
        return

    if not results:
        await msg.edit_text(
            f"Không tìm thấy kết quả cho từ khóa: <b>{keyword}</b>",
            parse_mode="HTML",
        )
        return

    seen = set()
    domain_positions = []

    # Lọc domain, giữ thứ tự theo position
    for r in results:
        domain = extract_domain(r["link"])
        pos = r.get("position")

        if domain in seen:
            continue
        seen.add(domain)

        if not isinstance(pos, int):
            pos = len(domain_positions) + 1

        domain_positions.append((pos, domain))

        if len(domain_positions) >= 10:
            break

    if not domain_positions:
        await msg.edit_text(
            f"Không lấy được domain hợp lệ cho từ khóa: <b>{keyword}</b>",
            parse_mode="HTML",
        )
        return

    # Sắp xếp theo vị trí tăng dần
    domain_positions.sort(key=lambda x: x[0])

    # Format: chỉ domain, không title/snippet
    lines = []
    header = (
        "🇻🇳 <b>Google Việt Nam SERP</b>\n"
        f"🔎 Từ khóa: <code>{keyword}</code>\n\n"
    )
    lines.append(header)

    for pos, domain in domain_positions:
        if pos == 1:
            icon = "🏆"
        elif pos in (2, 3):
            icon = "⭐"
        else:
            icon = "•"
        lines.append(f"{icon} Top {pos}: <code>{domain}</code>")

    text = "\n".join(lines)
    if len(text) > 4000:
        text = text[:3990] + "\n...(cắt bớt)..."

    await msg.edit_text(text, parse_mode="HTML", disable_web_page_preview=True)


# =========================
# MAIN
# =========================
def main():
    if not TELEGRAM_BOT_TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN not set")

    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    # Nếu muốn có /help thì có thể map về start hoặc viết riêng:
    # app.add_handler(CommandHandler("help", start))

    # Mọi tin nhắn text (không phải command) đều là keyword để search
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    app.run_polling()


if __name__ == "__main__":
    main()
