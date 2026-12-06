# Hermes Bale Gateway

اتصال بات بله به Hermes، با استفاده از آداپتور Telegram نصب‌شده و یک لایهٔ مستقل برای تفاوت‌های بله.
کد اصلی Hermes و آداپتور Telegram تغییر نمی‌کند.

## قابلیت‌های نسخهٔ اول

- دریافت پیام متنی و دستورها در گفت‌وگوی خصوصی؛ از جمله `/new` و `/stop`.
- دکمه‌های تأیید اجرای دستور، تأیید دستورهای slash، سؤال و انتخاب مدل.
- پاسخ چندقسمتی، ویرایش پاسخ در جریان تولید و ارسال مستقل اعلان متنی.
- تبدیل MarkdownV2 و HTML تلگرام به متن خوانا در مرز API برای همهٔ مسیرهای ارسال.
- دسترسی فقط برای شناسه‌های عددی مشخص؛ کنترل مشترک پیام و دکمه، با رعایت رد شدن توسط Hermes.
- دریافت با Long Polling و استفاده از سازوکار تشخیص آپدیت تکراری و بازیابی اتصالِ آداپتور اصلی.
- آدرس ثابت HTTPS بله؛ بدون webhook، پراکسی محیط، تغییر متغیرهای Telegram یا حالت خواندن فایل محلی.

تاپیک، مینی‌اپ، ورودی صوت/تصویر/فایل، inline mode و قالب rich تلگرام در این نسخه فعال نیستند.
برای فایل ورودی، بات به صاحب حساب توضیح می‌دهد که درخواست را متنی بنویسد.
بله خودش Markdown بومی را رندر می‌کند؛ «متن خوانا» به معنی غیرفعال‌کردن Markdown در کلاینت بله نیست.

## گروه‌های مانیتورینگ

گروه‌ها به‌صورت پیش‌فرض غیرفعال‌اند. برای فعال کردن پاسخ به تگ مستقیم، زیر
`platforms.bale` در پروفایل مقصد تنظیمات زیر را اضافه کنید. فرستنده باید در
`allow_from` همان پروفایل باشد. برای تغییر تنظیمات گروه، گیت‌وی را بازراه‌اندازی کنید.

```yaml
mention_groups:
  "123456789":
    service: example-service
    monitoring:
      command: ["/absolute/path/to/read-only-grafana-mcp"]
      datasource_uid: prometheus
      firing_query: 'ALERTS{alertstate="firing",namespace="example",service="example-service"}'
      probes:
        ready_replicas: 'kube_deployment_status_replicas_ready{namespace="example",deployment="example-service"}'
    model:
      name: YOUR_MODEL
      base_url: "https://model.example.net/v1"
```

گیت‌وی وضعیت هشدارها را از MCP فقط‌خواندنی می‌خواند و هنگام هشدار فعال،
کوئری‌های ثابت `probes` را اجرا می‌کند. آخرین بررسی و شواهد رخداد اخیر در
حافظهٔ پروسه نگه داشته می‌شوند. پیام گروه کوئری، ابزار یا دستور اجرا نمی‌کند.
مدل پاسخ گروه از `OPENAI_API_KEY` همان پروفایل و فقط پرسش، شواهد مانیتورینگ و
پاسخ قبلی خود بات در صورت ریپلای استفاده می‌کند. فقط یک پاسخ به پیام تگ‌کننده
ارسال می‌شود. اعلان‌های پس‌زمینه، پیام‌های معمولی، پیام بات‌ها و تگ کاربران
خارج از فهرست مجاز در گروه پاسخی ندارند.

## اجرا روی این سیستم

از ریشهٔ همین پروژه:

```sh
python3 scripts/manage.py test
python3 scripts/manage.py install --owner-id YOUR_BALE_USER_ID
hermes gateway install
hermes gateway start
hermes gateway status
```

نصب‌کننده در صورت نبودن توکن، آن را مخفیانه در ترمینال می‌پرسد؛ توکن را در آرگومان فرمان ننویسید.
برای انتقال از یک فایل env موجود، از `--token-env-file /path/to/protected.env` استفاده کنید.
توکن `BALE_BOT_TOKEN` یا توکن اتصال قدیمی `TELEGRAM_BOT_TOKEN` خوانده می‌شود؛ باید متعلق به بات بله باشد.
هیچ مقداری از توکن در خروجی چاپ نمی‌شود.

نصب‌کننده:

1. از `~/.hermes/config.yaml` و `~/.hermes/.env` نسخهٔ پشتیبان با دسترسی محدود می‌گیرد.
2. پوشهٔ `bale_gateway` این پروژه را به `~/.hermes/plugins/bale-gateway` لینک می‌کند.
3. پلاگین `bale-gateway` و پلتفرم `bale` را برای شناسهٔ صاحب حساب فعال می‌کند.
4. توکن را فقط در `~/.hermes/.env` با دسترسی `0600` ذخیره می‌کند.

خود اسکریپت نصب، سرویس را شروع نمی‌کند و پیامی نمی‌فرستد.
تاریخچهٔ اتصال قدیمی که زیر پلتفرم Telegram ذخیره شده، خودکار به namespace بله منتقل نمی‌شود؛ حافظهٔ Hermes حفظ می‌شود.

مسیر Hermes متفاوت:

```sh
python3 scripts/manage.py --hermes-root /path/to/hermes-agent test
```

## مدیریت سرویس

```sh
hermes gateway status
hermes gateway restart
hermes gateway stop
journalctl --user -u hermes-gateway.service -n 40 --no-pager
```

فایل‌های پروژه را جابه‌جا نکنید مگر اینکه لینک پلاگین را دوباره نصب کنید.
بعد از تغییر `allow_from` یا توکن، سرویس را ری‌استارت کنید.
پس از به‌روزرسانی Hermes، آزمون‌های همین پروژه را دوباره اجرا کنید؛ این پلاگین از چند سطح داخلی آداپتور Telegram استفاده می‌کند.

## آزمون‌ها

آزمون‌ها از dependency environment موجود Hermes استفاده می‌کنند؛ بسته‌ای نصب نمی‌شود.
HOME و HERMES_HOME موقت‌اند، متغیرهای محیط پاک می‌شوند، توکن‌ها ساختگی‌اند و اتصال شبکه مسدود است.

پوشش اصلی: ارسال کوتاه/بلند، کد و بک‌اسلش واقعی، HTML تأییدها، ویرایش، reply، کنترل یکسان پیام/دکمه،
رد خطای احراز دسترسی، جداسازی A→B→A پروفایل‌ها، دریافت تکراری، اتصال/قطع، ارسال مستقل، backup و rollback نصب.
در این آزمون‌ها پاسخ مدل واقعی یا رفتار رابط کاربری بله بررسی نمی‌شود.

سازگاری بررسی‌شده: Hermes checkout `5912ed81ed945a784f67ca13c1096e2c122cd307` و `python-telegram-bot 22.8`.

## طراحی و منابع

`dev.bale.ai` به صفحهٔ رسمی [توسعهٔ بازوی بله](https://bale.ai/dev) منتقل می‌شود و به [مستندات API](https://docs.bale.ai/) ارجاع می‌دهد.

- API: `https://tapi.bale.ai/bot<TOKEN>/<METHOD>`
- فایل: `https://tapi.bale.ai/file/bot<TOKEN>/<file_path>`
- پیام: `sendMessage` و `editMessageText`؛ متن حداکثر ۴۰۹۶ کاراکتر.
- دریافت: `getUpdates` با `offset` و Long Polling؛ webhook همزمان فعال نمی‌ماند.
- تعامل: `InlineKeyboardMarkup` و `answerCallbackQuery`.
- مستندات بله `parse_mode` تلگرام را برای `sendMessage` تعریف نکرده؛ قالب‌بندی بومی Markdown دارد.

`adapter.py` منطق گفتگو و تأیید را از آداپتور Telegram به ارث می‌برد، اما اتصال و کنترل دسترسی مخصوص بله‌اند.
`client.py` همهٔ درخواست‌ها را پیش از serialization سازگار می‌کند؛ فرمت Telegram وارد API بله نمی‌شود.
`formatting.py` یک لایهٔ escape را باز می‌کند و متن کد/مسیر فایل را حفظ می‌کند.

این پروژه پلاگین ثالث و مستقل است و محصول رسمی بله یا Nous Research نیست.
