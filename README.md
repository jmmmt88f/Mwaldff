# متجر ومولّد الحسابات لبوت تيليجرام

## الملفات المضمنة:
- `store_db.py`: قاعدة البيانات (SQLite) لإدارة المستخدمين، النقاط، الأكواد، والشحن والإرجاع التلقائي.
- `generator_store_bot.py`: البوت الرئيسي بالأزرار الملونة ولوحة المالك ونظام المتجر والتوليد.
- `requirements.txt`: المكتبات المطلوبة.
- `.env.example`: مثال على متغيرات البيئة المطلوبة.

## طريقة التشغيل:
1. ضع ملف `guest_generator.py` الخاص بك في نفس المجلد مع هذه الملفات.
2. ثبّت المتطلبات:
   ```bash
   pip install -r requirements.txt
   ```
3. عيّن `TELEGRAM_BOT_TOKEN` و `OWNER_ID` وشغّل البوت:
   ```bash
   export TELEGRAM_BOT_TOKEN="توكن_البوت"
   export OWNER_ID="آيدي_حسابك"
   python generator_store_bot.py
   ```
