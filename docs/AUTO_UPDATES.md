# انتشار نسخه و به‌روزرسانی خودکار VPS

StreamCore انتشارهای معتبر GitHub را هر ۶ ساعت از VPS بررسی می‌کند. مسیر توسعه و مسیر دریافت نسخه از هم جدا هستند: تنها انتشار رسمی و نسخه‌دار، پس از آزمون‌ها، می‌تواند به‌روزرسانی شود؛ کد متغیر main خودکار نصب نمی‌شود.

## انتخاب کانال به‌روزرسانی

```dotenv
AUTO_UPDATE_ENABLED=true
AUTO_UPDATE_CHANNEL=stable
AUTO_UPDATE_ALLOW_LIVE=false
```

- **stable** پیش‌فرض ایمن است و فقط Release پایدار بدون پرچم prerelease را دریافت می‌کند.
- **alpha** انتخاب اختیاری برای نسخه‌های آزمایشی است و انتشارهای `vMAJOR.MINOR.PATCH-alpha` را نیز می‌بیند. انتشار پایدار همان شماره در اولویت بالاتر قرار می‌گیرد. برگشت به Stable باعث downgrade نمی‌شود.
- نصب‌کنندهٔ جدید هنگام نصب یا ارتقا گزینهٔ `--updates alpha` را می‌پذیرد. بدون این گزینه، تنظیم کانال نصب قبلی حفظ می‌شود. در نصب تازه پیش‌فرض stable است.
- برای نصب‌هایی که قبل از ۰٫۱۰٫۱ آلفا هستند، یک‌بار نسخهٔ جدید را از همان commit پین‌شده نصب کنید تا بررسی‌کنندهٔ کانال آلفا به سرور اضافه شود.

```bash
cd /opt/streamcore
sudo bash scripts/update-release.sh --check
```

این فرمان فقط انتشار موجود را گزارش می‌دهد، هیچ Git checkout، backup، Docker restart یا نصب انجام نمی‌دهد. برای اعمال دستی نسخهٔ جدید در پنجرهٔ نگهداری:

```bash
sudo bash scripts/update-release.sh
```

## ایمنی و استمرار پخش

- GitHub tag باید معتبر، با VERSION منطبق، در تاریخچهٔ main و از commit نصب‌شده قابل fast-forward باشد؛ برگشت به نسخهٔ قدیمی یا شاخهٔ غیرمرتبط رد می‌شود.
- وضعیت پخش و زمان‌بندی قبل از backup و مجدداً پس از ساخت تصویر، پیش از جایگزینی سرویس، بررسی می‌شود. پخش فعال، برنامه‌ای در ۳۰ دقیقهٔ آینده یا وضعیت نامعلوم، ارتقا را به تعویق می‌اندازد.
- اگر overlay اختیاری OBS فعال است، `COMPOSE_FILE=compose.yaml:compose.ingest.yaml` را در تنظیمات محیط نگه دارید تا پیکربندی حذف نشود.
- به‌روزرسانی پایدار در نصب عادی نیازمند توقف پخش است؛ به‌روزرسانی بدون قطعی هنوز تأیید نشده. `AUTO_UPDATE_ALLOW_LIVE=true` اجازهٔ بازآغاز حین پخش می‌دهد و ممکن است موجب قطعی شود.
- قبل از تغییر کد، نسخهٔ ثبت‌شدهٔ قبلی، SQLite با بررسی یکپارچگی و .env در `/var/backups/streamcore/` به صورت خصوصی پشتیبان‌گیری می‌شوند. پشتیبان شامل کلیدهاست، عمومی نکنید. از فایل‌های رسانه نیز جداگانه پشتیبان بگیرید.
- در صورت خطای سلامت، بازیابی کد و سرویس‌های قبلی تلاش می‌شود. بازیابی خودکار کامل پایگاه داده انجام نمی‌شود. رسانه و Docker volume عمداً حذف نمی‌شوند.
- سلامت Dashboard، MediaMTX و Caddy نشانهٔ قبول پخش در مقصد خارجی نیست. بعد از هر نسخه، پخش HLS و مسیر حقیقی مقصد را آزمایش کنید.

## انتشار هر ارتقای آزمایشی

با ادغام تغییر تأییدشده و افزایش VERSION آلفا روی main، workflow انتشار دوباره آزمون‌های واقعی Python، Node، مرورگر، RTMP/HLS و Compose را اجرا می‌کند. فقط پس از موفقیت job اعتبارسنجی، job جداگانه با مجوز نوشتن، tag و GitHub prerelease همان commit را منتشر می‌کند. انتشار آلفا به‌عنوان Latest پایدار معرفی نمی‌شود.

انتشار شامل فایل نصب، REVISION و SHA256SUMS است. دریافت فایل از [GitHub Releases](https://github.com/hazhanhasani/obs-/releases) و بررسی محلی:

```bash
sha256sum -c SHA256SUMS
REF="$(cat REVISION)"
sudo bash streamcore-install.sh --ref "$REF" --updates alpha
```

برای نسخهٔ Stable، ابتدا باید تأیید کیفیت واقعی انجام شود و مالک یک tag معتبر مطابق VERSION بدون پسوند آلفا را از commit موجود در main منتشر کند. انتشار Stable خودکار از main مجاز نیست.

## مشاهدات و توقف

```bash
systemctl list-timers streamcore-release-update.timer
journalctl -u streamcore-release-update.service -n 80 --no-pager
sudo systemctl disable --now streamcore-release-update.timer
```

این مسیر همچنان آلفاست؛ آزمون روی VPS واقعی شامل نصب، تغییر نسخه، backup، بازیابی و کارکرد systemd هنوز باید تکمیل شود.
