# راهنمای سریع اجرای ReClip شخصی با آپلود فایل‌های بزرگ

این نسخه مخصوص یک حساب تلگرام است. ربات با `BOT_TOKEN` از BotFather احراز هویت می‌شود و برای رفع سقف ۵۰ مگابایتی، از **Local Bot API Server** رسمی تلگرام استفاده می‌کند. سرور محلی برای اجرا به `TELEGRAM_API_ID` و `TELEGRAM_API_HASH` نیاز دارد؛ این دو مقدار شناسهٔ برنامه هستند و به معنی استفاده از نشست اکانت شخصی یا MTProto userbot نیستند.

سرور محلی تلگرام آپلود فایل تا **۲۰۰۰ مگابایت** را پشتیبانی می‌کند. مقدار پیش‌فرض این پروژه `1900 MB` است تا کمی حاشیهٔ اطمینان وجود داشته باشد. در صورت نیاز می‌توانی آن را تا `2000` افزایش بدهی.

## ۱) دریافت شناسه‌های تلگرام

1. وارد [my.telegram.org](https://my.telegram.org/apps) شو.
2. بخش **API development tools** را باز کن.
3. یک App بساز یا اطلاعات App موجود را بردار.
4. مقدار `api_id` و `api_hash` را ذخیره کن.

این‌ها در کنار توکن BotFather، ورودی‌های برنامه هستند. API ID و Hash را در کد یا فایل عمومی Repository قرار نده.

## ۲) ساخت Secretهای GitHub Codespaces

در GitHub به مسیر `Profile → Settings → Codespaces → Secrets → New secret` برو و دسترسی Repository را فعال کن.

این Secretها را بساز:

| نام Secret | مقدار |
|---|---|
| `BOT_TOKEN` | توکن ربات از `@BotFather` |
| `OWNER_ID` | شناسهٔ عددی حساب تلگرامت |
| `TELEGRAM_API_ID` | مقدار `api_id` از my.telegram.org |
| `TELEGRAM_API_HASH` | مقدار `api_hash` از my.telegram.org |
| `DASHBOARD_PASSWORD` | رمز قوی داشبورد |
| `DASHBOARD_SECRET_KEY` | کلید تصادفی حداقل ۳۲ کاراکتری |
| `DASHBOARD_EVENT_SECRET` | کلید تصادفی جداگانه برای API داخلی داشبورد |

برای ساخت کلیدهای تصادفی:

```bash
openssl rand -hex 32
```

دو بار اجرا کن و دو خروجی جداگانه را برای دو Secret مربوطه بگذار. اگر بعد از ساخته‌شدن Codespace، Secret اضافه کردی، Codespace را Stop و دوباره Start کن.

## ۳) ساخت Codespace

1. وارد Repository شو.
2. `Code → Codespaces → Create codespace on main` را انتخاب کن.
3. پس از آماده‌شدن محیط، Terminal را از ریشهٔ Repository باز کن.
4. مطمئن شو Secretها در محیط موجودند؛ مقادیرشان را چاپ نکن:

```bash
test -n "$BOT_TOKEN" && echo "BOT_TOKEN: OK"
test -n "$OWNER_ID" && echo "OWNER_ID: OK"
test -n "$TELEGRAM_API_ID" && echo "TELEGRAM_API_ID: OK"
test -n "$TELEGRAM_API_HASH" && echo "TELEGRAM_API_HASH: OK"
test -n "$DASHBOARD_PASSWORD" && echo "DASHBOARD_PASSWORD: OK"
test -n "$DASHBOARD_SECRET_KEY" && echo "DASHBOARD_SECRET_KEY: OK"
test -n "$DASHBOARD_EVENT_SECRET" && echo "DASHBOARD_EVENT_SECRET: OK"
```

## ۴) مهاجرت یک‌باره از Bot API ابری به Local Bot API

تلگرام می‌خواهد پیش از انتقال ربات به سرور محلی، ربات از سرور Bot API ابری خارج شود. این مرحله فقط **یک بار برای هر توکن ربات** انجام می‌شود.

اگر نسخهٔ قبلی ربات روشن است، ابتدا آن را متوقف کن. سپس:

```bash
docker compose down
docker compose build bot
docker compose run --rm --no-deps bot python migrate_to_local.py
```

این اسکریپت با آدرس پیش‌فرض `https://api.telegram.org` متد `logOut` را اجرا می‌کند. اگر موفق شد، پیام `Success` می‌بینی. اگر خطا داد، قبل از شروع نسخهٔ محلی خطا را بررسی کن. هنگام اجرای این مرحله نباید نسخهٔ دیگری از ربات در حال polling باشد. بعد از موفقیت می‌توانی بلافاصله روی سرور محلی وارد شوی؛ بازگشت به Bot API ابری تا ۱۰ دقیقه ممکن نیست.

**این دستور را در هر بار راه‌اندازی تکرار نکن.** پس از انتقال موفق، سرور Local Bot API وضعیت ربات را در Volume خودش نگه می‌دارد.

## پشتیبانی اختیاری از کوکی و خطای 403 سایت‌ها

برای خطای YouTube با متن `Sign in to confirm you're not a bot`، باید کوکی معتبر حسابی که به YouTube وارد شده‌ای در اختیار yt-dlp قرار بگیرد. ReClip اکنون این فایل را به‌شکل امن و فقط‌خواندنی از مسیر `secrets/cookies.txt` می‌خواند. پوشه را بساز و فایل `cookies.txt` را از File Explorer در Codespaces داخل آن آپلود کن:

```bash
mkdir -p secrets
```

طبق راهنمای فعلی yt-dlp، بهتر است فقط کوکی‌های `youtube.com` را از یک پنجرهٔ خصوصی/Incognito صادر کنی: در همان پنجره وارد YouTube شو، در همان تب `https://www.youtube.com/robots.txt` را باز کن، کوکی‌های YouTube را خروجی بگیر و سپس پنجرهٔ خصوصی را ببند و آن نشست را دوباره در مرورگر استفاده نکن. استفاده از کوکی حساب ممکن است ریسک محدودشدن حساب داشته باشد؛ فقط در صورت نیاز انجام بده. [راهنمای رسمی yt-dlp برای کوکی YouTube](https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies).

**فایل کوکی رمز ورود به نشست حساب است.** آن را در GitHub پوش نکن، در چت نفرست و داخل ZIP عمومی نگذار؛ پوشهٔ `secrets/` در `.gitignore` قرار دارد.

برای خطای `HTTP 403` در سایت‌های دیگر، ReClip اکنون از browser impersonation در generic extractor استفاده می‌کند. بعضی سایت‌ها علاوه بر آن به کوکی تازه و User-Agent همان مرورگر نیاز دارند. اگر لازم بود، `YT_DLP_USER_AGENT` را با User-Agent کامل و به‌روز همان مرورگر و `YT_DLP_PROXY` را با Proxy مجاز خودت در `.env` تنظیم کن. در بعضی محدودیت‌های Cloudflare، کوکی و User-Agent باید از همان IP عمومی سرور دانلود باشند؛ IP Codespaces ممکن است با IP گوشی/مرورگرت فرق کند. بنابراین 403 ناشی از مسدودشدن IP یا محدودیت خود سایت، راه‌حل تضمینی ندارد.

پس از آپلود یا به‌روزرسانی فایل کوکی، ReClip را مجدداً بساز:

```bash
docker compose up -d --build reclip
```

## ۵) روشن‌کردن کل پروژه

از ریشهٔ Repository اجرا کن:

```bash
docker compose up -d --build
```

وضعیت سرویس‌ها:

```bash
docker compose ps
```

لاگ ربات:

```bash
docker compose logs -f bot
```

لاگ Local Bot API:

```bash
docker compose logs -f telegram-bot-api
```

برای اجرای صحیح، چهار سرویس `telegram-bot-api`، `reclip`، `dashboard` و `bot` باید فعال باشند. پورت Local Bot API به اینترنت منتشر نشده و فقط داخل شبکهٔ Docker در دسترس است.

## ۶) آزمایش آپلود فایل بزرگ

در تلگرام به ربات خودت `/start` بفرست و یک لینک ویدئویی عمومی با حجم بیش از ۵۰ مگابایت بفرست. کیفیت را انتخاب کن. فایل باید به‌صورت **یک ویدئو/سند واحد** به تلگرام برسد؛ دیگر فایل به قطعات ۴۷ مگابایتی تقسیم نمی‌شود.

پیش‌فرض پروژه ۱۹۰۰ مگابایت است. برای استفاده از کل سقف مستند ۲۰۰۰ مگابایت، در GitHub Codespaces یک Variable به نام `TELEGRAM_UPLOAD_MAX_MB` با مقدار `2000` بساز و Codespace را Restart کن.

توجه: برای فایل ۱ تا ۲ گیگابایتی باید فضای آزاد کافی روی Volume `downloads` و پهنای‌باند مناسب در Codespace/VPS داشته باشی. برای تست‌های سنگین یا استفادهٔ دائمی بهتر است از VPS با فضای دیسک کافی استفاده شود.

## ۷) داشبورد

در Codespaces تب `Ports` را باز کن و پورت `8080` را انتخاب کن. ورود با نام کاربری `admin` (مگر اینکه `DASHBOARD_USER` را تغییر داده باشی) و رمز `DASHBOARD_PASSWORD` انجام می‌شود.

## ۸) دستورات ربات

- `/start` و `/help` برای شروع و راهنما
- ارسال لینک برای نمایش عنوان، سایت، مدت، تصویر بندانگشتی و انتخاب کیفیت
- `/mp4 <link>` برای دانلود مستقیم ویدئو
- `/mp3 <link>` برای استخراج MP3
- `/best <link>` برای بهترین کیفیت موجود
- `/platforms`، `/settings`، `/setquality`، `/setformat` و `/stats`

## ۹) توقف سرویس‌ها

```bash
docker compose down
```

Volumeها حذف نمی‌شوند و تنظیمات، تاریخچه، فایل‌ها و داده‌های Local Bot API حفظ خواهند شد. برای حذف همهٔ داده‌ها هم از `docker compose down -v` استفاده نکن؛ مگر اینکه عمداً بخواهی همه‌چیز پاک شود.

## منابع رسمی

- [Telegram Bot API - Local Bot API Server](https://core.telegram.org/bots/api#using-a-local-bot-api-server)
- [TDLib telegram-bot-api README](https://github.com/tdlib/telegram-bot-api#usage)
- [python-telegram-bot - local_mode](https://docs.python-telegram-bot.org/en/stable/telegram.bot.html)
- [دریافت api_id و api_hash](https://my.telegram.org/apps)
