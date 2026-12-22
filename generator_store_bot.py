# -*- coding: utf-8 -*-
import os
import io
import sys
import time
import asyncio
import logging
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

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
    try:
        return InlineKeyboardButton(text=text, callback_data=callback_data, style=style)
    except TypeError:
        return InlineKeyboardButton(text=text, callback_data=callback_data)


def main_keyboard(user_id: int) -> InlineKeyboardMarkup:
    rows = [
        [
            colored_btn("⚡ توليد سريع (الاسم + العدد)", "quick_start", "success"),
        ],
        [
            colored_btn("🌍 اختر السيرفر", "region_menu", "primary"),
            colored_btn("🛒 كميات جاهزة", "shop_menu", "primary"),
        ],
        [
            colored_btn("🎟️ شحن كود", "redeem_prompt", "primary"),
            colored_btn("💎 نقاطي", "my_wallet", "primary"),
        ],
    ]
    if is_owner(user_id):
        rows.append([
            colored_btn("👑 المالك (كود + شحن + حظر)", "owner_menu", "danger"),
        ])
    return InlineKeyboardMarkup(rows)


def shop_keyboard(user_id: int) -> InlineKeyboardMarkup:
    pts = db.get_points(user_id)
    max_can_buy = min(db.MAX_BATCH_ACCOUNTS, pts // db.POINTS_PER_ACCOUNT)
    return InlineKeyboardMarkup([
        [
            colored_btn("1 (2ن)", "buy_1", "success"),
            colored_btn("5 (10ن)", "buy_5", "success"),
            colored_btn("10 (20ن)", "buy_10", "success"),
        ],
        [
            colored_btn("25 (50ن)", "buy_25", "primary"),
            colored_btn("50 (100ن)", "buy_50", "primary"),
            colored_btn(f"الكل ({max_can_buy})", "buy_max", "primary"),
        ],
        [
            colored_btn("✍️ الاسم + العدد", "quick_start", "success"),
            colored_btn("🌍 السيرفر", "region_menu", "primary"),
        ],
        [
            colored_btn("🔙 الرئيسية", "home", "danger"),
        ],
    ])


def region_keyboard() -> InlineKeyboardMarkup:
    rows = []
    for i in range(0, len(db.SERVER_CHOICES), 2):
        row = []
        for code, label in db.SERVER_CHOICES[i:i + 2]:
            row.append(colored_btn(label, f"reg_{code}", "primary"))
        rows.append(row)
    rows.append([colored_btn("🔙 الرئيسية", "home", "danger")])
    return InlineKeyboardMarkup(rows)


def owner_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            colored_btn("🎟️ كود (نقاط + أشخاص)", "owner_make_code", "success"),
            colored_btn("➕ شحن عبر ID", "owner_add_pts", "primary"),
        ],
        [
            colored_btn("🚫 حظر شخص (ID)", "owner_ban_user", "danger"),
            colored_btn("✅ فك حظر (ID)", "owner_unban_user", "success"),
        ],
        [
            colored_btn("📊 الإحصائيات", "owner_stats", "primary"),
            colored_btn("🔙 الرئيسية", "home", "danger"),
        ],
    ])


async def check_not_banned(update: Update) -> bool:
    user = update.effective_user
    if not user:
        return True
    if is_owner(user.id):
        return True
    if db.is_user_banned(user.id):
        msg = "🚫 تم حظرك من استخدام هذا البوت."
        if update.callback_query:
            await update.callback_query.answer(msg, show_alert=True)
        elif update.message:
            await update.message.reply_text(msg)
        return False
    return True


async def render_home_text(user_id: int, full_name: str = "") -> str:
    u = db.ensure_user(user_id, "", full_name)
    pts = int(u["points"])
    can_buy = pts // db.POINTS_PER_ACCOUNT
    return (
        f"✨ <b>مولّد ومتجر الحسابات</b> ✨\n\n"
        f"💎 <b>نقاطك:</b> <b>{pts}</b> (يكفي لـ <b>{can_buy}</b> حساب)\n"
        f"💰 <b>السعر:</b> <b>{db.POINTS_PER_ACCOUNT}</b> نقطتان / حساب\n"
        f"🏷️ <b>الاسم:</b> <code>{u['custom_prefix']}</code> | 🌍 <b>السيرفر:</b> <code>{u['region']}</code>\n\n"
        f"<i>الناقص يرجع لنقاطك تلقائياً.</i>"
    )


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await check_not_banned(update):
        return
    user = update.effective_user
    context.user_data.pop("awaiting", None)
    await update.message.reply_text(
        await render_home_text(user.id, user.full_name or ""),
        parse_mode="HTML",
        reply_markup=main_keyboard(user.id),
    )


def _generate_resilient_batch(count: int, region: str, prefix: str) -> list[dict]:
    results: list[dict] = []
    seen_uids: set[str] = set()

    def _collect(item):
        if isinstance(item, dict) and item:
            uid_val = str(item.get("uid") or item.get("id") or "")
            key = uid_val if uid_val else f"{item.get('name','')}_{len(results)}_{time.monotonic_ns()}"
            if key not in seen_uids:
                seen_uids.add(key)
                results.append(item)

    try:
        batch_res = AccountGenerator.generate_batch(
            count=count,
            region=region,
            prefix=prefix,
            active_mode=True,
            callback=None,
        )
        if isinstance(batch_res, list):
            for acc in batch_res:
                _collect(acc)
                if len(results) >= count:
                    return results[:count]
    except Exception:
        logging.exception("Batch generation partial/full fallback triggered")

    max_attempts = max(count * 3, count + 10)
    attempts = 0
    while len(results) < count and attempts < max_attempts:
        attempts += 1
        try:
            one_res = AccountGenerator.create_one(
                region=region,
                prefix=prefix,
                active_mode=True,
            )
            _collect(one_res)
        except Exception:
            logging.debug("Single create_one attempt %d failed, continuing...", attempts)
            continue

    return results[:count]


async def execute_order(update: Update, context: ContextTypes.DEFAULT_TYPE, count: int, status_msg, prefix_override: str = None):
    user = update.effective_user
    uid = user.id
    u = db.ensure_user(uid, user.username or "", user.full_name or "")
    prefix = db.set_user_prefix(uid, prefix_override) if prefix_override else u["custom_prefix"]
    region = u["region"]

    if count < 1 or count > db.MAX_BATCH_ACCOUNTS:
        await status_msg.edit_text(
            f"⚠️ العدد من <b>1</b> إلى <b>{db.MAX_BATCH_ACCOUNTS}</b>.",
            parse_mode="HTML",
            reply_markup=shop_keyboard(uid),
        )
        return

    total_cost = count * db.POINTS_PER_ACCOUNT
    ok, rem_after_charge = db.charge_points(uid, total_cost, f"order:{count}x{prefix}@{region}")
    if not ok:
        await status_msg.edit_text(
            f"❌ نقاطك غير كافية (المطلوب: <b>{total_cost}</b> | لديك: <b>{rem_after_charge}</b>).",
            parse_mode="HTML",
            reply_markup=shop_keyboard(uid),
        )
        return

    await status_msg.edit_text(
        f"⚙️ جاري توليد <b>{count}</b> حساب (<code>{prefix}</code> | <code>{region}</code>) بشكل متواصل...",
        parse_mode="HTML",
    )

    loop = asyncio.get_running_loop()
    generated = await loop.run_in_executor(
        None,
        lambda: _generate_resilient_batch(count=count, region=region, prefix=prefix),
    )

    success_count = len(generated)
    failed_count = max(0, count - success_count)
    refund_amount = failed_count * db.POINTS_PER_ACCOUNT
    final_pts = db.refund_points(uid, refund_amount, f"refund_failed:{failed_count}") if refund_amount > 0 else db.get_points(uid)

    summary = (
        f"✅ تم التوليد: <b>{success_count}</b> / <b>{count}</b>\n"
        f"🌍 السيرفر: <code>{region}</code> | 🏷️ الاسم: <code>{prefix}</code>\n"
        f"↩️ المسترجع: <b>{refund_amount}</b> | 💎 رصيدك: <b>{final_pts}</b>"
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
        bio.name = f"{prefix}_{region}_{success_count}.txt"

        preview_lines = lines[:15]
        preview_text = "📋 <b>الحسابات:</b>\n\n<code>" + "\n".join(preview_lines) + "</code>"
        if len(lines) > 15:
            preview_text += f"\n\n<i>الكل ({len(lines)}) في الملف.</i>"

        await context.bot.send_document(
            chat_id=uid,
            document=bio,
            caption=preview_text if len(preview_text) <= 1024 else f"📋 تم توليد {success_count} حساب.",
            parse_mode="HTML",
        )


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await check_not_banned(update):
        return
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
            f"💎 رصيدك: <b>{pts}</b> نقطة (يكفي لـ <b>{pts // db.POINTS_PER_ACCOUNT}</b> حساب)\n🆔 ID: <code>{uid}</code>",
            parse_mode="HTML",
            reply_markup=main_keyboard(uid),
        )
        return

    if data == "shop_menu":
        pts = db.get_points(uid)
        u = db.ensure_user(uid)
        await query.edit_message_text(
            f"🛒 اختر الكمية (💎 <b>{pts}</b> | 🌍 <code>{u['region']}</code> | 🏷️ <code>{u['custom_prefix']}</code>):",
            parse_mode="HTML",
            reply_markup=shop_keyboard(uid),
        )
        return

    if data == "quick_start":
        context.user_data["awaiting"] = "name_and_count"
        await query.edit_message_text(
            "✍️ أرسل الاسم والعدد فقط مثل: <code>VIP 10</code> أو العدد فقط مثل: <code>10</code>",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[colored_btn("إلغاء", "home", "danger")]]),
        )
        return

    if data.startswith("buy_"):
        part = data.replace("buy_", "", 1)
        if part == "max":
            qty = min(db.MAX_BATCH_ACCOUNTS, db.get_points(uid) // db.POINTS_PER_ACCOUNT)
            if qty <= 0:
                await query.edit_message_text("❌ لا توجد نقاط كافية.", parse_mode="HTML", reply_markup=shop_keyboard(uid))
                return
        else:
            qty = int(part)
        await execute_order(update, context, qty, query.message)
        return

    if data == "region_menu":
        await query.edit_message_text("🌍 اختر السيرفر:", parse_mode="HTML", reply_markup=region_keyboard())
        return

    if data.startswith("reg_"):
        reg = data.replace("reg_", "", 1)
        saved_reg = db.set_user_region(uid, reg)
        await query.edit_message_text(
            f"✅ تم اختيار السيرفر: <code>{saved_reg}</code>",
            parse_mode="HTML",
            reply_markup=main_keyboard(uid),
        )
        return

    if data == "redeem_prompt":
        context.user_data["awaiting"] = "redeem_code"
        await query.edit_message_text(
            "🎟️ أرسل الكود:",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[colored_btn("إلغاء", "home", "danger")]]),
        )
        return

    if data == "owner_menu":
        if not is_owner(uid):
            await query.edit_message_text("⛔ للمالك فقط.", reply_markup=main_keyboard(uid))
            return
        await query.edit_message_text("👑 لوحة المالك:", parse_mode="HTML", reply_markup=owner_keyboard())
        return

    if data == "owner_make_code":
        if not is_owner(uid):
            return
        context.user_data["awaiting"] = "owner_make_code"
        await query.edit_message_text(
            "🎟️ أرسل: <code>النقاط عدد_الأشخاص</code> (مثال: <code>20 5</code>)",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[colored_btn("إلغاء", "owner_menu", "danger")]]),
        )
        return

    if data == "owner_add_pts":
        if not is_owner(uid):
            return
        context.user_data["awaiting"] = "owner_add_pts"
        await query.edit_message_text(
            "➕ أرسل: <code>ID النقاط</code> (مثال: <code>123456789 40</code>)",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[colored_btn("إلغاء", "owner_menu", "danger")]]),
        )
        return

    if data == "owner_ban_user":
        if not is_owner(uid):
            return
        context.user_data["awaiting"] = "owner_ban_user"
        await query.edit_message_text(
            "🚫 أرسل آيدي الشخص (ID) لحظره من البوت (مثال: <code>123456789</code>):",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[colored_btn("إلغاء", "owner_menu", "danger")]]),
        )
        return

    if data == "owner_unban_user":
        if not is_owner(uid):
            return
        context.user_data["awaiting"] = "owner_unban_user"
        await query.edit_message_text(
            "✅ أرسل آيدي الشخص (ID) لفك الحظر عنه (مثال: <code>123456789</code>):",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[colored_btn("إلغاء", "owner_menu", "danger")]]),
        )
        return

    if data == "owner_stats":
        if not is_owner(uid):
            return
        st = db.store_stats()
        await query.edit_message_text(
            f"📊 المستخدمون: <b>{st['users']}</b> | النقاط: <b>{st['total_points']}</b> | الأكواد: <b>{st['active_codes']}</b> | المحظورون: <b>{st['banned']}</b>",
            parse_mode="HTML",
            reply_markup=owner_keyboard(),
        )
        return


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await check_not_banned(update):
        return
    user = update.effective_user
    uid = user.id
    db.ensure_user(uid, user.username or "", user.full_name or "")
    txt = (update.message.text or "").strip()
    awaiting = context.user_data.get("awaiting")

    if awaiting == "name_and_count":
        context.user_data.pop("awaiting", None)
        parts = txt.split()
        if len(parts) == 1 and parts[0].isdigit():
            count = int(parts[0])
            prefix_override = None
        elif len(parts) >= 2 and parts[-1].isdigit():
            count = int(parts[-1])
            prefix_override = " ".join(parts[:-1])
        else:
            await update.message.reply_text("❌ مثال: <code>VIP 10</code> أو <code>10</code>", parse_mode="HTML", reply_markup=main_keyboard(uid))
            return
        status_msg = await update.message.reply_text("⏳ جاري البدء...")
        await execute_order(update, context, count, status_msg, prefix_override=prefix_override)
        return

    if awaiting == "redeem_code":
        context.user_data.pop("awaiting", None)
        ok, msg, new_pts = db.redeem_point_code(uid, txt)
        icon = "✅" if ok else "❌"
        await update.message.reply_text(f"{icon} {msg} | 💎 رصيدك: <b>{new_pts}</b>", parse_mode="HTML", reply_markup=main_keyboard(uid))
        return

    if awaiting == "owner_make_code" and is_owner(uid):
        context.user_data.pop("awaiting", None)
        parts = txt.split()
        if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
            await update.message.reply_text("❌ مثال: <code>20 5</code>", parse_mode="HTML", reply_markup=owner_keyboard())
            return
        pts = int(parts[0])
        uses = int(parts[1])
        custom_code = parts[2] if len(parts) >= 3 else ""
        ok, res_code = db.create_point_code(pts, uses, uid, custom_code)
        if ok:
            await update.message.reply_text(
                f"✅ الكود: <code>{res_code}</code>\n💎 النقاط: <b>{pts}</b> | 👥 الأشخاص: <b>{uses}</b>",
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
            await update.message.reply_text("❌ مثال: <code>123456789 40</code>", parse_mode="HTML", reply_markup=owner_keyboard())
            return
        target_id = int(parts[0])
        add_amt = int(parts[1])
        ok, total_user_pts = db.add_points_by_id(target_id, add_amt, f"owner:{uid}")
        if ok:
            await update.message.reply_text(
                f"✅ تمت إضافة <b>+{add_amt}</b> لـ <code>{target_id}</code> (الرصيد: <b>{total_user_pts}</b>).",
                parse_mode="HTML",
                reply_markup=owner_keyboard(),
            )
        else:
            await update.message.reply_text("❌ تعذر الشحن.", reply_markup=owner_keyboard())
        return

    if awaiting == "owner_ban_user" and is_owner(uid):
        context.user_data.pop("awaiting", None)
        if not txt.isdigit():
            await update.message.reply_text("❌ أرسل آيدي رقمي صحيح، مثال: <code>123456789</code>", parse_mode="HTML", reply_markup=owner_keyboard())
            return
        target_id = int(txt)
        if is_owner(target_id):
            await update.message.reply_text("⚠️ لا يمكن حظر حساب المالك.", parse_mode="HTML", reply_markup=owner_keyboard())
            return
        db.set_user_ban(target_id, True)
        await update.message.reply_text(f"🚫 تم حظر المستخدم <code>{target_id}</code> من البوت.", parse_mode="HTML", reply_markup=owner_keyboard())
        return

    if awaiting == "owner_unban_user" and is_owner(uid):
        context.user_data.pop("awaiting", None)
        if not txt.isdigit():
            await update.message.reply_text("❌ أرسل آيدي رقمي صحيح، مثال: <code>123456789</code>", parse_mode="HTML", reply_markup=owner_keyboard())
            return
        target_id = int(txt)
        db.set_user_ban(target_id, False)
        await update.message.reply_text(f"✅ تم فك الحظر عن المستخدم <code>{target_id}</code>.", parse_mode="HTML", reply_markup=owner_keyboard())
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
