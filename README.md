# متجر ومولّد الحسابات لبوت تيليجرام (جاهز لـ Railway / Railpack)

## الملفات المضمنة:
- `generator_store_bot.py`: البوت الرئيسي بالأزرار الملونة ولوحة المالك ودعم قراءة `.env` و `sys.path`.
- `store_db.py`: قاعدة البيانات (SQLite) لإدارة المستخدمين، النقاط، الأكواد، والشحن والإرجاع التلقائي.
- `railpack.json`: لتحديد أمر التشغيل تلقائياً في Railpack (`python generator_store_bot.py`).
- `Procfile`: أمر تشغيل بديل (`worker: python generator_store_bot.py`).
- `requirements.txt`: المكتبات المطلوبة.
- `.env.example`: مثال على متغيرات البيئة المطلوبة.

## طريقة النشر على Railway:
1. ارفع جميع هذه الملفات مع ملف `guest_generator.py` في جذر المستودع على GitHub.
2. في تبويب **Variables** على Railway أضف المتغيرين فقط (بأسماء نظيفة بدون مسافات أو رموز):
   - `TELEGRAM_BOT_TOKEN`
   - `OWNER_ID`
3. اضغط **Deploy / Redeploy**.
