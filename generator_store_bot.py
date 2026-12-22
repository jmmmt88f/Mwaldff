# -*- coding: utf-8 -*-
import os
import io
import sys
import asyncio
import logging
from pathlib import Path

# ضمان وجود المجلد الحالي في sys.path
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

# تحميل ملف .env تلقائياً إذا كان موجوداً
_env_file = BASE_DIR / ".env"
if _env_file.exists():
    for _line in _env_file.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if not _line or _line.startswith("#") or "=" not in _line:
            continue
        _k, _v = _line.split("=", 1)
        os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

import store_db as db

try:
    from guest_generator import AccountGenerator
except ImportError as exc:
    raise RuntimeError(
        "تعذر العثور على ملف guest_generator.py في نفس المجلد. "
        "تأكد من وجوده بجانب generator_store_bot.py."
    ) from exc

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
OWNER_ID = int(os.environ.get("OWNER_ID", "0") or "0")


def is_owner(user_id: int) -> bool:
    return OWNER_ID != 0 and int(user_id) == OWNER_ID


def colored_btn(text: str, callback_data: str, style: str = "primary") -> InlineKeyboardButton:
    """
    يدعم أزرار Bot API الملونة ('primary' أزرق، 'success' أخضر، 'danger' أحمر)
    مع تجاوز تلقائي إذا كانت نسخة المكتبة أقدم من دعم style.
    """
    try:
        return InlineKeyboardButton(text=text, callback_data=callback_data, style=style)
    except TypeError:
        return InlineKeyboardButton(text=text, callback_data=callback_data)


def main_keyboard(user_id: int) -> InlineKeyboardMarkup:
    rows = [
        [
            colored_btn("🛒 متجر توليد الحسابات (2ن/حساب)", "shop_menu", "success"),
        ],
        [
            colored_btn("🏷️ تخصيص اسم/بادئة الحساب", "set_prefix_prompt", "primary"),
            colored_btn("🌍 تغيير المنطقة", "region_menu", "primary"),
        ],
        [
            colored_btn("🎟️ شحن كود نقاط", "redeem_prompt", "primary"),
            colored_btn("💳 رصيدي ونقاطي", "my_wallet", "primary"),
        ],
    ]
    if is_owner(user_id):
        rows.append([
            colored_btn("👑 لوحة المالك (أكواد وشحن ID)", "owner_menu", "danger"),
        ])
    return InlineKeyboardMarkup(rows)


def shop_keyboard(user_id: int) -> InlineKeyboardMarkup:
    pts = db.get_points(user_id)
    max_can_buy = min(db.MAX_BATCH_ACCOUNTS, pts // db.POINTS_PER_ACCOUNT)
    return InlineKeyboardMarkup([
        [
            colored_btn("1 حساب (2ن)", "buy_1", "success"),
            colored_btn("5 حسابات (10ن)", "buy_5", "success"),
            colored_btn("10 حسابات (20ن)", "buy_10", "success"),
        ],
        [
            colored_btn("50 حساب (100ن)", "buy_50", "primary"),
            colored_btn("100 حساب (200ن)", "buy_100", "primary"),
            colored_btn(f"الحد الأقصى ({max_can_buy})", "buy_max", "primary"),
        ],
        [
            colored_btn("✍️ إدخال كمية مخصصة (حتى 1000)", "buy_custom_prompt", "success"),
        ],
        [
            colored_btn("🔙 القائمة الرئيسية", "home", "danger"),
        ],
    ])


def region_keyboard() -> InlineKeyboardMarkup:
    regions = [("ME", "الشرق الأوسط"), ("BD", "بنغلاديش"), ("IND", "الهند"), ("BR", "البرازيل"), ("NA", "أمريكا"), ("EUROPE", "أوروبا")]
    rows = []
    for i in range(0, len(regions), 2):
        row = []
        for code, label in regions[i:i + 2]:
            row.append(colored_btn(f"{label} ({code})", f"reg_{code}", "primary"))
        rows.append(row)
    rows.append([colored_btn("🔙 القائمة الرئيسية", "home", "danger")])
    return InlineKeyboardMarkup(rows)


def owner_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            colored_btn("🎟️ إنشاء كود نقاط", "owner_make_code", "success"),
            colored_btn("➕ زيادة نقاط عبر ID", "owner_add_pts", "primary"),
        ],
        [
            colored_btn("📊 إحصائيات المتجر", "owner_stats", "primary"),
        ],
        [
            colored_btn("🔙 القائمة الرئيسية", "home", "danger"),
        ],
    ])


async def render_home_text(user_id: int, full_name: str = "") -> str:
    u = db.ensure_user(user_id, "", full_name)
    pts = int(u["points"])
    can_buy = pts // db.POINTS_PER_ACCOUNT
    return (
        f"✨ <b>أهلاً بك في متجر ومولّد الحسابات المتكامل</b> ✨\n\n"
        f"👤 <b>الآيدي:</b> <code>{user_id}</code>\n"
        f"💎 <b>رصيدك الحالي:</b> <b>{pts}</b> نقطة (يكفي لـ <b>{can_buy}</b> حساب)\n"
        f"💰 <b>سعر الحساب:</b> <b>{db.POINTS_PER_ACCOUNT}</b> نقطتان لكل حساب\n"
        f"🏷️ <b>بادئة/اسم الحسابات:</b> <code>{u['custom_prefix']}</code>\n"
        f"🌍 <b>المنطقة:</b> <code>{u['region']}</code>\n\n"
        f"🛡️ <i>ضمان كامل: إذا لم يكتمل العدد المطلوب يتم إرجاع نقاط الحسابات غير المتولّدة فوراً.</i>"
    )


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    context.user_data.pop("awaiting", None)
    text = await render_home_text(user.id, user.full_name or "")
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=main_keyboard(user.id))


async def execute_order(update: Update, context: ContextTypes.DEFAULT_TYPE, count: int, status_msg):
    user = update.effective_user
    uid = user.id
    u = db.ensure_user(uid, user.username or "", user.full_name or "")
    prefix = u["custom_prefix"]
    region = u["region"]

    if count < 1 or count > db.MAX_BATCH_ACCOUNTS:
        await status_msg.edit_text(
            f"⚠️ الكمية يجب أن تكون بين <b>1</b> و <b>{db.MAX_BATCH_ACCOUNTS}</b>.",
            parse_mode="HTML",
            reply_markup=shop_keyboard(uid),
        )
        return

    total_cost = count * db.POINTS_PER_ACCOUNT
    ok, rem_after_charge = db.charge_points(uid, total_cost, f"order:{count}x{prefix}")
    if not ok:
        await status_msg.edit_text(
            f"❌ <b>رصيدك غير كافٍ!</b>\n"
            f"المطلوب: <b>{total_cost}</b> نقطة | رصيدك الحالي: <b>{rem_after_charge}</b> نقطة.",
            parse_mode="HTML",
            reply_markup=shop_keyboard(uid),
        )
        return

    await status_msg.edit_text(
        f"⚙️ <b>جاري توليد {count} حساب...</b>\n"
        f"🏷️ البادئة: <code>{prefix}</code> | 🌍 المنطقة: <code>{region}</code>\n"
        f"💳 تم حجز <b>{total_cost}</b> نقطة مؤقتاً (المتبقي: <b>{rem_after_charge}</b>).",
        parse_mode="HTML",
    )

    loop = asyncio.get_running_loop()
    try:
        generated = await loop.run_in_executor(
            None,
            lambda: AccountGenerator.generate_batch(
                count=count,
                region=region,
                prefix=prefix,
                active_mode=True,
                callback=None,
            ),
        )
    except Exception:
        logging.exception("Error during account generation")
        generated = []

    success_count = len(generated)
    failed_count = max(0, count - success_count)
    refund_amount = failed_count * db.POINTS_PER_ACCOUNT
    final_pts = db.refund_points(uid, refund_amount, f"refund_failed:{failed_count}") if refund_amount > 0 else db.get_points(uid)

    summary = (
        f"✅ <b>اكتملت عملية التوليد</b>\n\n"
        f"📦 المطلوب: <b>{count}</b> حساب\n"
        f"🎉 المتولّد بنجاح: <b>{success_count}</b> حساب\n"
        f"↩️ المسترجع تلقائياً: <b>{refund_amount}</b> نقطة ({failed_count} حساب)\n"
        f"💎 رصيدك الحالي: <b>{final_pts}</b> نقطة"
    )
    await status_msg.edit_text(summary, parse_mode="HTML", reply_markup=main_keyboard(uid))

    if generated:
        lines = []
        for idx, acc in enumerate(generated, 1):
            lines.append(
                f"{idx}. Name: {acc.get('name')} | UID: {acc.get('uid')} | Password: {acc.get('password')} | Region: {acc.get('region')}"
            )
        txt_payload = "\n".join(lines).encode("utf-8")
        bio = io.BytesIO(txt_payload)
        bio.name = f"{prefix}_accounts_{success_count}.txt"

        preview_lines = lines[:15]
        preview_text = "📋 <b>الحسابات المولّدة:</b>\n\n<code>" + "\n".join(preview_lines) + "</code>"
        if len(lines) > 15:
            preview_text += f"\n\n<i>تم إرفاق جميع الحسابات ({len(lines)}) في ملف نصي.</i>"

        await context.bot.send_document(
            chat_id=uid,
            document=bio,
            caption=preview_text if len(preview_text) <= 1024 else f"📋 تم توليد {success_count} حساب بنجاح.",
            parse_mode="HTML",
        )


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = query.from_user
    uid = user.id
    db.ensure_user(uid, user.username or "", user.full_name or "")
    data = query.data or ""

    if data == "home":
        context.user_data.pop("awaiting", None)
        await query.edit_message_text(
            await render_home_text(uid, user.full_name or ""),
            parse_mode="HTML",
            reply_markup=main_keyboard(uid),
        )
        return

    if data == "my_wallet":
        pts = db.get_points(uid)
        await query.edit_message_text(
            f"💳 <b>محفظتك</b>\n\n"
            f"🆔 الآيدي: <code>{uid}</code>\n"
            f"💎 النقاط: <b>{pts}</b>\n"
            f"🧮 الحسابات المتاحة للشراء: <b>{pts // db.POINTS_PER_ACCOUNT}</b> حساب",
            parse_mode="HTML",
            reply_markup=main_keyboard(uid),
        )
        return

    if data == "shop_menu":
        pts = db.get_points(uid)
        await query.edit_message_text(
            f"🛒 <b>متجر توليد الحسابات</b>\n\n"
            f"💎 رصيدك: <b>{pts}</b> نقطة\n"
            f"💰 السعر: <b>{db.POINTS_PER_ACCOUNT}</b> نقطتان لكل حساب\n"
            f"اختر الكمية من الأزرار أو اضغط <b>إدخال كمية مخصصة</b>:",
            parse_mode="HTML",
            reply_markup=shop_keyboard(uid),
        )
        return

    if data == "buy_custom_prompt":
        context.user_data["awaiting"] = "buy_qty"
        await query.edit_message_text(
            f"✍️ <b>أرسل الآن عدد الحسابات المطلوب</b> (من 1 إلى {db.MAX_BATCH_ACCOUNTS}):\n"
            f"<i>مثال: 25</i>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[colored_btn("إلغاء", "shop_menu", "danger")]]),
        )
        return

    if data.startswith("buy_"):
        part = data.replace("buy_", "", 1)
        if part == "max":
            qty = min(db.MAX_BATCH_ACCOUNTS, db.get_points(uid) // db.POINTS_PER_ACCOUNT)
            if qty <= 0:
                await query.edit_message_text(
                    "❌ رصيدك لا يكفي لتوليد أي حساب حالياً.",
                    parse_mode="HTML",
                    reply_markup=shop_keyboard(uid),
                )
                return
        else:
            qty = int(part)
        await execute_order(update, context, qty, query.message)
        return

    if data == "set_prefix_prompt":
        context.user_data["awaiting"] = "set_prefix"
        await query.edit_message_text(
            "🏷️ <b>أرسل الآن الاسم أو البادئة التي تريدها للحسابات المتولّدة:</b>\n"
            "<i>مثال: VIP أو PRO أو RA7 (أحرف وأرقام إنجليزية، حد أقصى 14 حرفاً)</i>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[colored_btn("إلغاء", "home", "danger")]]),
        )
        return

    if data == "region_menu":
        await query.edit_message_text(
            "🌍 <b>اختر المنطقة المطلوبة للحسابات:</b>",
            parse_mode="HTML",
            reply_markup=region_keyboard(),
        )
        return

    if data.startswith("reg_"):
        reg = data.replace("reg_", "", 1)
        saved_reg = db.set_user_region(uid, reg)
        await query.edit_message_text(
            f"✅ تم تغيير المنطقة إلى: <code>{saved_reg}</code>",
            parse_mode="HTML",
            reply_markup=main_keyboard(uid),
        )
        return

    if data == "redeem_prompt":
        context.user_data["awaiting"] = "redeem_code"
        await query.edit_message_text(
            "🎟️ <b>أرسل كود النقاط الآن لشحن رصيدك:</b>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[colored_btn("إلغاء", "home", "danger")]]),
        )
        return

    if data == "owner_menu":
        if not is_owner(uid):
            await query.edit_message_text("⛔ هذا القسم مخصص للمالك فقط.", reply_markup=main_keyboard(uid))
            return
        await query.edit_message_text(
            "👑 <b>لوحة تحكم المالك</b>\n\nاختر الإجراء المطلوب:",
            parse_mode="HTML",
            reply_markup=owner_keyboard(),
        )
        return

    if data == "owner_make_code":
        if not is_owner(uid):
            return
        context.user_data["awaiting"] = "owner_make_code"
        await query.edit_message_text(
            "🎟️ <b>إنشاء كود نقاط جديد</b>\n\n"
            "أرسل البيانات بالصيغة التالية:\n"
            "<code>النقاط عدد_الاستخدامات [اسم_الكود_اختياري]</code>\n\n"
            "أمثلة:\n"
            "• <code>50 10</code> (كود عشوائي يعطي 50 نقطة لـ 10 أشخاص)\n"
            "• <code>100 1 VIP100</code> (كود مخصص باسم VIP100 يعطي 100 نقطة لشخص واحد)",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[colored_btn("إلغاء", "owner_menu", "danger")]]),
        )
        return

    if data == "owner_add_pts":
        if not is_owner(uid):
            return
        context.user_data["awaiting"] = "owner_add_pts"
        await query.edit_message_text(
            "➕ <b>زيادة نقاط لمستخدم عبر الآيدي (ID)</b>\n\n"
            "أرسل بالصيغة التالية:\n"
            "<code>USER_ID النقاط</code>\n\n"
            "مثال: <code>123456789 40</code>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[colored_btn("إلغاء", "owner_menu", "danger")]]),
        )
        return

    if data == "owner_stats":
        if not is_owner(uid):
            return
        st = db.store_stats()
        await query.edit_message_text(
            f"📊 <b>إحصائيات المتجر</b>\n\n"
            f"👥 عدد المستخدمين: <b>{st['users']}</b>\n"
            f"💎 إجمالي النقاط في النظام: <b>{st['total_points']}</b>\n"
            f"🎟️ الأكواد النشطة: <b>{st['active_codes']}</b>",
            parse_mode="HTML",
            reply_markup=owner_keyboard(),
        )
        return


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    uid = user.id
    db.ensure_user(uid, user.username or "", user.full_name or "")
    txt = (update.message.text or "").strip()
    awaiting = context.user_data.get("awaiting")

    if awaiting == "buy_qty":
        context.user_data.pop("awaiting", None)
        if not txt.isdigit():
            await update.message.reply_text("❌ يرجى إرسال رقم صحيح.", reply_markup=shop_keyboard(uid))
            return
        status_msg = await update.message.reply_text("⏳ جاري تجهيز الطلب...")
        await execute_order(update, context, int(txt), status_msg)
        return

    if awaiting == "set_prefix":
        context.user_data.pop("awaiting", None)
        saved = db.set_user_prefix(uid, txt)
        await update.message.reply_text(
            f"✅ تم ضبط اسم/بادئة الحسابات إلى: <code>{saved}</code>",
            parse_mode="HTML",
            reply_markup=main_keyboard(uid),
        )
        return

    if awaiting == "redeem_code":
        context.user_data.pop("awaiting", None)
        ok, msg, new_pts = db.redeem_point_code(uid, txt)
        icon = "✅" if ok else "❌"
        await update.message.reply_text(
            f"{icon} {msg}\n💎 رصيدك الحالي: <b>{new_pts}</b> نقطة",
            parse_mode="HTML",
            reply_markup=main_keyboard(uid),
        )
        return

    if awaiting == "owner_make_code" and is_owner(uid):
        context.user_data.pop("awaiting", None)
        parts = txt.split()
        if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
            await update.message.reply_text("❌ صيغة غير صحيحة. مثال: <code>50 10</code>", parse_mode="HTML", reply_markup=owner_keyboard())
            return
        pts = int(parts[0])
        uses = int(parts[1])
        custom_code = parts[2] if len(parts) >= 3 else ""
        ok, res_code = db.create_point_code(pts, uses, uid, custom_code)
        if ok:
            await update.message.reply_text(
                f"✅ <b>تم إنشاء كود النقاط بنجاح</b>\n\n"
                f"🎟️ الكود: <code>{res_code}</code>\n"
                f"💎 قيمة الكود: <b>{pts}</b> نقطة\n"
                f"👥 عدد الاستخدامات: <b>{uses}</b>",
                parse_mode="HTML",
                reply_markup=owner_keyboard(),
            )
        else:
            await update.message.reply_text(f"❌ {res_code}", reply_markup=owner_keyboard())
        return

    if awaiting == "owner_add_pts" and is_owner(uid):
        context.user_data.pop("awaiting", None)
        parts = txt.split()
        if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
            await update.message.reply_text("❌ صيغة غير صحيحة. مثال: <code>123456789 40</code>", parse_mode="HTML", reply_markup=owner_keyboard())
            return
        target_id = int(parts[0])
        add_amt = int(parts[1])
        ok, total_user_pts = db.add_points_by_id(target_id, add_amt, f"owner:{uid}")
        if ok:
            await update.message.reply_text(
                f"✅ تم إضافة <b>+{add_amt}</b> نقطة للمستخدم <code>{target_id}</code>.\n"
                f"💎 رصيده الآن: <b>{total_user_pts}</b> نقطة.",
                parse_mode="HTML",
                reply_markup=owner_keyboard(),
            )
        else:
            await update.message.reply_text("❌ تعذر إضافة النقاط.", reply_markup=owner_keyboard())
        return

    await update.message.reply_text(
        await render_home_text(uid, user.full_name or ""),
        parse_mode="HTML",
        reply_markup=main_keyboard(uid),
    )


if __name__ == "__main__":
    if not TELEGRAM_BOT_TOKEN:
        raise RuntimeError("يرجى ضبط متغير البيئة TELEGRAM_BOT_TOKEN قبل التشغيل.")
    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    print("🚀 بوت المتجر وتوليد الحسابات يعمل الآن...")
    app.run_polling()
