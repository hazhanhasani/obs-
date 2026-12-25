# دارایی‌های داخلی مرورگر و امنیت انتقال

StreamCore نسخهٔ ۰٫۱۰٫۴ دارایی‌های ثابت مدیریت پخش را از خود سرور ارائه می‌دهد. صفحه مدیریت برای Hls.js یا Bootstrap Icons به CDN خارجی نیاز ندارد. این تغییر موتور پخش یا تعداد پردازش‌های FFmpeg را تغییر نمی‌دهد و به معنی رفع تأخیر یا تضمین دریافت پخش در پلتفرم مقصد نیست.

- Hls.js 1.6.15، مجوز Apache-2.0 (اعلان اصلی بسته و متن کامل مجوز همراه آن است).
- Bootstrap Icons 1.11.3، مجوز MIT (CSS و فونت‌های woff/woff2 اصلی، بدون تغییر).
- `dashboard/static/vendor/MANIFEST.json` نسخه، مقدار integrity بسته npm و SHA-256 فایل‌های استخراج‌شده را ثبت می‌کند. فایل `hls.min.js.map` برای اجرای برنامه لازم نیست و در بسته نصب ارائه نمی‌شود.
- برای ارتقا، بسته‌های دقیق را با `npm pack --ignore-scripts hls.js@VERSION bootstrap-icons@VERSION` دریافت کنید، یکپارچگی tarball و مجوزها را بررسی و فقط فایل‌های مشخص‌شده را استخراج کنید. لینک‌های CSS/JS و نسخهٔ query را هم‌زمان تغییر دهید؛ سپس آزمون مرورگر با شبکه خارجی مسدود را اجرا کنید.
- CSP صفحه فقط اسکریپت و CSS همان سرور را مجاز می‌کند؛ `worker-src 'self' blob:` برای Web Worker داخلی Hls.js است. دسترسی خودکار به دامنه‌های ثالث افزوده نشده است.
- کش عمومی یک‌روزه فقط برای فایل‌های ثابت vendor مجاز است. صفحات، API و داده‌های نشست همچنان `no-store` هستند.
- Caddy روی TLS هدر HSTS با `max-age=86400` می‌فرستد؛ HTTP آزمایشی بدون HSTS باقی می‌ماند. `includeSubDomains` و preload فعال نیستند. برچسب `com.streamcore.caddy-config-revision` در Compose با تغییر Caddyfile افزایش یابد تا نصب قبلی پیکربندی جدید را بارگذاری کند.

آزمون‌ها: `tests/test_dashboard.py` (سرو واقعی فایل‌ها، CSP و کش)، `tests/test_dashboard_browser.cjs` (عدم وابستگی به شبکهٔ ثالث)، `tests/viewer_proxy_smoke.py` (TLS و HTTP واقعی Caddy با CA ایزولهٔ آزمایشی). هیچ CA آزمایشی روی VPS نصب نمی‌شود.
