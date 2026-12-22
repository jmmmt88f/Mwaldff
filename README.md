# متجر ومولّد الحسابات لبوت تيليجرام (حزمة كاملة جاهزة لـ Railway)

## الملفات المضمنة:
- `generator_store_bot.py`: البوت الرئيسي بالأزرار الملونة ولوحة المالك ودعم قراءة `.env` و `sys.path`.
- `store_db.py`: قاعدة البيانات (SQLite) لإدارة المستخدمين، النقاط، الأكواد، والشحن والإرجاع التلقائي.
- `guest_generator.py`: محرك توليد الحسابات (مدمج داخل الحزمة مباشرة لحل خطأ `ModuleNotFoundError`).
- `railpack.json`: لتحديد أمر التشغيل تلقائياً في Railpack (`python generator_store_bot.py`).
- `Procfile`: أمر تشغيل بديل (`worker: python generator_store_bot.py`).
- `requirements.txt`: المكتبات المطلوبة.
- `.env.example`: مثال على متغيرات البيئة المطلوبة.

## طريقة النشر على Railway:
1. فك الضغط وارفع **جميع** الملفات في جذر المستودع على GitHub.
2. في تبويب **Variables** على Railway تأكد من وجود:
   - `TELEGRAM_BOT_TOKEN`
   - `OWNER_ID`
3. اضغط **Deploy / Redeploy**.
