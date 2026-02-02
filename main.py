import os
import re
import time
import logging
from flask import Flask, request

import telebot
from openai import OpenAI

# ---------- Env Vars ----------
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
RENDER_EXTERNAL_URL = os.getenv("RENDER_EXTERNAL_URL")  # مثل: https://your-service.onrender.com
ADMIN_CHAT_ID = os.getenv("ADMIN_CHAT_ID")  # اختیاری: آیدی عددی ادمین برای ارجاع به پشتیبان

if not TELEGRAM_TOKEN:
    raise RuntimeError("Missing env var: TELEGRAM_TOKEN")
if not OPENAI_API_KEY:
    raise RuntimeError("Missing env var: OPENAI_API_KEY")

logging.basicConfig(level=logging.INFO)

bot = telebot.TeleBot(TELEGRAM_TOKEN, parse_mode=None)
client = OpenAI(api_key=OPENAI_API_KEY)
app = Flask(__name__)

# ---------- FAQ مخصوص اشتراک پریمیوم (ویرایش کن مطابق کسب‌وکار خودت) ----------
FAQ = [
    {
        "patterns": [r"قیمت", r"هزینه", r"پلن", r"تعرفه", r"چنده", r"چقدر"],
        "answer": (
            "برای اعلام قیمت دقیق، لطفاً بفرمایید کدام اشتراک مدنظر شماست:\n"
            "1) ۱ ماهه\n2) ۳ ماهه\n3) ۶ ماهه\n4) ۱ ساله\n"
            "و اینکه روی کدام سرویس/اپ می‌خواهید فعال شود."
        ),
    },
    {
        "patterns": [r"فعال", r"اکتیو", r"فعال‌سازی", r"فعالسازی", r"نصب", r"راه\s*اندازی", r"راه‌اندازی"],
        "answer": (
            "برای فعال‌سازی اشتراک، لطفاً این موارد رو ارسال کنید:\n"
            "1) نام سرویس/اپ (مثلاً …)\n"
            "2) نوع پلن (۱ ماهه/…)\n"
            "3) رسید پرداخت یا شماره سفارش\n"
            "بعدش مرحله‌به‌مرحله راهنمایی‌تون می‌کنم."
        ),
    },
    {
        "patterns": [r"پرداخت", r"کارت", r"واریز", r"رسید", r"درگاه", r"ناموفق", r"ناموفق\s*بود", r"تراکنش"],
        "answer": (
            "اگر پرداخت ناموفق بوده یا پول کسر شده:\n"
            "لطفاً شماره پیگیری/تراکنش + زمان پرداخت + بانک/درگاه رو بفرستید تا بررسی کنیم."
        ),
    },
    {
        "patterns": [r"تمدید", r"renew", r"تمدید\s*اشتراک", r"تمدیدش", r"تمدید کنم"],
        "answer": (
            "برای تمدید، لطفاً شماره سفارش/شماره موبایل ثبت سفارش + نام سرویس رو بفرستید.\n"
            "اگر تاریخ پایان اشتراک رو هم دارید ارسال کنید تا سریع‌تر انجام بشه."
        ),
    },
    {
        "patterns": [r"کار\s*نمی", r"باز\s*نمی", r"ارور", r"خطا", r"problem", r"مشکل", r"لاگین", r"login", r"ورود"],
        "answer": (
            "برای بررسی مشکل/ارور لطفاً اینا رو بفرستید:\n"
            "1) نام سرویس\n"
            "2) متن دقیق ارور یا اسکرین‌شات\n"
            "3) مدل گوشی/سیستم‌عامل (Android/iOS/Windows)\n"
            "4) اینکه با VPN هستید یا نه\n"
            "تا دقیق راهنمایی کنم."
        ),
    },
    {
        "patterns": [r"دستگاه", r"چند\s*دستگاه", r"همزمان", r"family", r"شیر", r"share"],
        "answer": (
            "بستگی به نوع اشتراک دارد.\n"
            "لطفاً نام سرویس و نوع پلن رو بفرمایید تا تعداد دستگاه مجاز/همزمان رو دقیق اعلام کنم."
        ),
    },
    {
        "patterns": [r"ریفاند", r"بازگشت\s*وجه", r"پس\s*گرفتن", r"کنسل", r"لغو"],
        "answer": (
            "برای درخواست لغو/بازگشت وجه، لطفاً شماره سفارش + دلیل درخواست رو ارسال کنید.\n"
            "بر اساس وضعیت فعال‌سازی و قوانین سرویس، نتیجه رو اعلام می‌کنیم."
        ),
    },
]

def normalize_text(text: str) -> str:
    text = (text or "").strip().lower()
    text = re.sub(r"\s+", " ", text)
    return text

def match_faq(user_text: str):
    t = normalize_text(user_text)
    for item in FAQ:
        for p in item["patterns"]:
            if re.search(p, t, flags=re.IGNORECASE):
                return item["answer"]
    return None

SYSTEM_PROMPT = """
تو کارشناس پشتیبانی فروش «اشتراک‌های پریمیوم» هستی.
قواعد:
- خیلی مودب، کوتاه و کاربردی پاسخ بده.
- اگر اطلاعات کافی نداری، فقط 1 تا 3 سوال کوتاه بپرس (مثل: نام سرویس، نوع پلن، شماره سفارش/رسید).
- قیمت/تعداد دستگاه/قوانین دقیق را بدون داده کافی حدس نزن.
- اگر نیاز به بررسی انسانی/مالی بود، از کاربر «شماره سفارش یا رسید پرداخت» بخواه و بگو "ارجاع شد به پشتیبانی".
- هرجا لازم شد، از کاربر اسکرین‌شات خطا یا متن دقیق ارور را بخواه.
"""

def ask_gpt(user_text: str) -> str:
    resp = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_text},
        ],
        temperature=0.2,
        max_tokens=350,
    )
    return resp.choices[0].message.content.strip()

def maybe_escalate_to_admin(message, user_text: str):
    # ارجاع اختیاری: اگر ADMIN_CHAT_ID را تنظیم کنی، پیام‌های حساس می‌ره برای ادمین
    if not ADMIN_CHAT_ID:
        return

    sensitive = [
        r"ناموفق", r"کسر", r"تراکنش", r"رسید", r"پرداخت",
        r"ریفاند", r"بازگشت\s*وجه", r"پس\s*گرفتن", r"لغو",
        r"اکانت\s*قفل", r"هک", r"دزدیده", r"مجاز"
    ]
    t = normalize_text(user_text)
    if any(re.search(p, t, flags=re.IGNORECASE) for p in sensitive):
        try:
            info = (
                "🔔 ارجاع به پشتیبانی انسانی\n"
                f"User: @{message.from_user.username or '-'} | id: {message.from_user.id}\n"
                f"Name: {message.from_user.first_name or ''} {message.from_user.last_name or ''}\n"
                f"Text: {user_text}"
            )
            bot.send_message(int(ADMIN_CHAT_ID), info)
        except Exception:
            logging.exception("Failed to forward to admin")

@bot.message_handler(commands=["start", "help"])
def start(message):
    bot.reply_to(
        message,
        "سلام 👋\n"
        "من پشتیبانی اشتراک‌های پریمیوم هستم.\n"
        "لطفاً بفرمایید برای کدام سرویس/اشتراک پیام می‌دید و مشکل/درخواست‌تون چیه؟"
    )

@bot.message_handler(content_types=["text"])
def handle_text(message):
    user_text = message.text or ""

    faq_answer = match_faq(user_text)
    if faq_answer:
        bot.reply_to(message, faq_answer)
        maybe_escalate_to_admin(message, user_text)
        return

    try:
        answer = ask_gpt(user_text)
        bot.reply_to(message, answer)
        maybe_escalate_to_admin(message, user_text)
    except Exception as e:
        logging.exception("OpenAI error: %s", e)
        bot.reply_to(message, "الان به مشکل خوردیم. لطفاً چند دقیقه دیگه دوباره پیام بدید یا پیام‌تون رو برای پشتیبانی انسانی بفرستید.")

# ---------- Webhook endpoints ----------
@app.get("/")
def health():
    return "OK", 200

@app.post("/webhook")
def telegram_webhook():
    update = telebot.types.Update.de_json(request.get_data().decode("utf-8"))
    bot.process_new_updates([update])
    return "OK", 200

def setup_webhook():
    if not RENDER_EXTERNAL_URL:
        logging.warning("RENDER_EXTERNAL_URL not set. Webhook won't be configured automatically.")
        return
    webhook_url = RENDER_EXTERNAL_URL.rstrip("/") + "/webhook"
    bot.remove_webhook()
    time.sleep(0.5)
    bot.set_webhook(url=webhook_url)
    logging.info("Webhook set to: %s", webhook_url)

if __name__ == "__main__":
    setup_webhook()
    port = int(os.getenv("PORT", "10000"))
    app.run(host="0.0.0.0", port=port)
