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
from telegram.error import BadRequest, Conflict, Forbidden, TelegramError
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


def is_staff(user_id: int) -> bool:
    return is_owner(user_id) or db.is_admin(user_id)


def is_protected_staff(user_id: int) -> bool:
    return is_owner(user_id) or db.is_admin(user_id)


def colored_btn(text: str, callback_data: str = None, url: str = None, style: str = "primary") -> InlineKeyboardButton:
    if url is not None:
        return InlineKeyboardButton(text=text, url=url)
    return InlineKeyboardButton(text=text, callback_data=callback_data or "home")


def tr(lang: str, key: str, **fmt) -> str:
    texts = {
        "ar": {
            "banned": "🚫 تم حظرك من استخدام هذا البوت.",
            "choose_lang": "🌐 <b>اختر لغتك للمتابعة:</b>",
            "home": (
                "✨ <b>مولّد ومتجر الحسابات</b> ✨\n\n"
                "💎 <b>نقاطك:</b> <b>{pts}</b> (يكفي لـ <b>{can_buy}</b> حساب)\n"
                "💰 <b>السعر:</b> <b>{price}</b> نقطتان / حساب\n"
                "🏷️ <b>الاسم:</b> <code>{prefix}</code> | 🌍 <b>السيرفر:</b> <code>{region}</code>\n\n"
                "<i>الناقص يرجع لنقاطك تلقائياً.</i>"
            ),
            "btn_wizard": "⚡ بدء توليد الحسابات (خطوة بخطوة)",
            "btn_server": "🌍 اختر السيرفر",
            "btn_shop": "🛒 كميات جاهزة",
            "btn_invite": "🎁 دعوة صديق (+4ن)",
            "btn_daily": "☀️ هدية يومية (+2ن)",
            "btn_code": "🎟️ شحن كود",
            "btn_wallet": "💎 نقاطي",
            "btn_staff": "👑 الإدارة (كود + شحن + حظر + قنوات)",
            "btn_back": "🔙 الرئيسية",
            "step1_ask_name": "🏷️ <b>الخطوة 1/3: أرسل الآن اسم الحساب الذي تريده:</b>\n<i>مثال:</i> <code>VIP</code>",
            "step2_ask_count": "✅ تم ضبط الاسم: <code>{prefix}</code>\n\n🔢 <b>الخطوة 2/3: اختر عدد الحسابات أو أرسل رقماً (1 - 1000):</b>",
            "step3_ask_server": "✅ تم اختيار العدد: <b>{count}</b> حساب (<b>{cost}</b> نقطة)\n\n🌍 <b>الخطوة 3/3: اختر السيرفر وسيبدأ التوليد فوراً:</b>",
            "invite_msg": (
                "🎁 <b>شارك رابط الدعوة واحصل على +{reward} نقاط مجانية</b> عن كل شخص يدخل ويشترك في القنوات!\n\n"
                "🔗 رابطك:\n<code>{link}</code>"
            ),
            "daily_ok": "☀️ تم استلام هديتك اليومية <b>+{gift}</b> نقاط! رصيدك الآن: <b>{pts}</b>",
            "daily_wait": "⏳ لقد استلمت الهدية اليومية بالفعل. عُد بعد: <b>{rem}</b>",
            "sub_prompt": "📢 <b>يجب الاشتراك في القنوات التالية أولاً لمتابعة استخدام البوت وحساب الإحالة:</b>",
            "sub_btn": "📢 اشتراك في القناة",
            "sub_check": "✅ تحققت من الاشتراك",
            "sub_not_yet": "❌ لم تكمل الاشتراك في جميع القنوات بعد.",
            "ref_bonus_owner": "🎉 انضم صديق عبر رابطك وأكمل الشروط! تم إضافتك <b>+{pts}</b> نقاط.",
        },
        "en": {
            "banned": "🚫 You are banned from using this bot.",
            "choose_lang": "🌐 <b>Choose your language to continue:</b>",
            "home": (
                "✨ <b>Account Generator & Store</b> ✨\n\n"
                "💎 <b>Points:</b> <b>{pts}</b> (up to <b>{can_buy}</b> accounts)\n"
                "💰 <b>Price:</b> <b>{price}</b> pts / account\n"
                "🏷️ <b>Name:</b> <code>{prefix}</code> | 🌍 <b>Server:</b> <code>{region}</code>\n\n"
                "<i>Unfulfilled accounts are automatically refunded.</i>"
            ),
            "btn_wizard": "⚡ Generate Accounts (Step by Step)",
            "btn_server": "🌍 Select Server",
            "btn_shop": "🛒 Quick Packs",
            "btn_invite": "🎁 Invite Friend (+4 pts)",
            "btn_daily": "☀️ Daily Gift (+2 pts)",
            "btn_code": "🎟️ Redeem Code",
            "btn_wallet": "💎 My Points",
            "btn_staff": "👑 Staff Panel",
            "btn_back": "🔙 Home",
            "step1_ask_name": "🏷️ <b>Step 1/3: Send the account name you want:</b>\n<i>Example:</i> <code>VIP</code>",
            "step2_ask_count": "✅ Name set: <code>{prefix}</code>\n\n🔢 <b>Step 2/3: Choose account count or type a number (1 - 1000):</b>",
            "step3_ask_server": "✅ Count selected: <b>{count}</b> accounts (<b>{cost}</b> pts)\n\n🌍 <b>Step 3/3: Pick a server to start generating immediately:</b>",
            "invite_msg": (
                "🎁 <b>Share your invite link and earn +{reward} free points</b> when a referred user joins & subscribes to required channels!\n\n"
                "🔗 Your link:\n<code>{link}</code>"
            ),
            "daily_ok": "☀️ Daily gift claimed: <b>+{gift}</b> points! Balance: <b>{pts}</b>",
            "daily_wait": "⏳ Daily gift already claimed. Come back in: <b>{rem}</b>",
            "sub_prompt": "📢 <b>Please join the required channels first to use the bot and complete referral credit:</b>",
            "sub_btn": "📢 Join Channel",
            "sub_check": "✅ Check Subscription",
            "sub_not_yet": "❌ You haven't joined all required channels yet.",
            "ref_bonus_owner": "🎉 Your referral joined & completed requirements! You earned <b>+{pts}</b> points.",
        },
        "fr": {
            "banned": "🚫 Vous êtes banni de ce bot.",
            "choose_lang": "🌐 <b>Choisissez votre langue pour continuer :</b>",
            "home": (
                "✨ <b>Générateur & Boutique de Comptes</b> ✨\n\n"
                "💎 <b>Points :</b> <b>{pts}</b> (jusqu'à <b>{can_buy}</b> comptes)\n"
                "💰 <b>Prix :</b> <b>{price}</b> pts / compte\n"
                "🏷️ <b>Nom :</b> <code>{prefix}</code> | 🌍 <b>Serveur :</b> <code>{region}</code>\n\n"
                "<i>Les comptes non générés sont remboursés automatiquement.</i>"
            ),
            "btn_wizard": "⚡ Générer des comptes (Étape par étape)",
            "btn_server": "🌍 Choisir Serveur",
            "btn_shop": "🛒 Packs rapides",
            "btn_invite": "🎁 Parrainage (+4 pts)",
            "btn_daily": "☀️ Cadeau jour (+2 pts)",
            "btn_code": "🎟️ Code promo",
            "btn_wallet": "💎 Mes points",
            "btn_staff": "👑 Panneau Admin",
            "btn_back": "🔙 Accueil",
            "step1_ask_name": "🏷️ <b>Étape 1/3 : Envoyez le nom souhaité pour les comptes :</b>\n<i>Exemple :</i> <code>VIP</code>",
            "step2_ask_count": "✅ Nom défini : <code>{prefix}</code>\n\n🔢 <b>Étape 2/3 : Choisissez le nombre ou tapez un chiffre (1 - 1000) :</b>",
            "step3_ask_server": "✅ Nombre choisi : <b>{count}</b> comptes (<b>{cost}</b> pts)\n\n🌍 <b>Étape 3/3 : Choisissez le serveur pour lancer la génération :</b>",
            "invite_msg": (
                "🎁 <b>Partagez votre lien et gagnez +{reward} points gratuits</b> lorsqu'un filleul rejoint et s'abonne aux canaux requis !\n\n"
                "🔗 Votre lien :\n<code>{link}</code>"
            ),
            "daily_ok": "☀️ Cadeau quotidien reçu : <b>+{gift}</b> points ! Solde : <b>{pts}</b>",
            "daily_wait": "⏳ Cadeau déjà pris aujourd'hui. Revenez dans : <b>{rem}</b>",
            "sub_prompt": "📢 <b>Veuillez rejoindre les canaux obligatoires pour utiliser le bot et valider le parrainage :</b>",
            "sub_btn": "📢 Rejoindre le canal",
            "sub_check": "✅ Vérifier l'abonnement",
            "sub_not_yet": "❌ Vous n'avez pas encore rejoint tous les canaux.",
            "ref_bonus_owner": "🎉 Votre filleul a validé les conditions ! Vous avez gagné <b>+{pts}</b> points.",
        },
    }
    lang_map = texts.get(lang, texts["ar"])
    template = lang_map.get(key, texts["ar"].get(key, ""))
    return template.format(**fmt) if fmt else template


def language_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            colored_btn("🇸🇦 العربية", callback_data="setlang_ar"),
            colored_btn("🇬🇧 English", callback_data="setlang_en"),
            colored_btn("🇫🇷 Français", callback_data="setlang_fr"),
        ]
    ])


def main_keyboard(user_id: int) -> InlineKeyboardMarkup:
    lang = db.get_user_language(user_id)
    rows = [
        [
            colored_btn(tr(lang, "btn_wizard"), callback_data="wiz_start"),
        ],
        [
            colored_btn(tr(lang, "btn_server"), callback_data="region_menu"),
            colored_btn(tr(lang, "btn_shop"), callback_data="shop_menu"),
        ],
        [
            colored_btn(tr(lang, "btn_invite"), callback_data="invite_menu"),
            colored_btn(tr(lang, "btn_daily"), callback_data="daily_gift"),
        ],
        [
            colored_btn(tr(lang, "btn_code"), callback_data="redeem_prompt"),
            colored_btn(tr(lang, "btn_wallet"), callback_data="my_wallet"),
        ],
    ]
    if is_staff(user_id):
        rows.append([
            colored_btn(tr(lang, "btn_staff"), callback_data="owner_menu"),
        ])
    return InlineKeyboardMarkup(rows)


def wizard_count_keyboard(user_id: int) -> InlineKeyboardMarkup:
    lang = db.get_user_language(user_id)
    return InlineKeyboardMarkup([
        [
            colored_btn("1", callback_data="wiz_cnt_1"),
            colored_btn("5", callback_data="wiz_cnt_5"),
            colored_btn("10", callback_data="wiz_cnt_10"),
        ],
        [
            colored_btn("25", callback_data="wiz_cnt_25"),
            colored_btn("50", callback_data="wiz_cnt_50"),
            colored_btn("100", callback_data="wiz_cnt_100"),
        ],
        [
            colored_btn(tr(lang, "btn_back"), callback_data="home"),
        ],
    ])


def wizard_server_keyboard(user_id: int) -> InlineKeyboardMarkup:
    lang = db.get_user_language(user_id)
    rows = []
    for i in range(0, len(db.SERVER_CHOICES), 2):
        row = []
        for code, label in db.SERVER_CHOICES[i:i + 2]:
            row.append(colored_btn(label, callback_data=f"wiz_srv_{code}"))
        rows.append(row)
    rows.append([colored_btn(tr(lang, "btn_back"), callback_data="home")])
    return InlineKeyboardMarkup(rows)


def shop_keyboard(user_id: int) -> InlineKeyboardMarkup:
    lang = db.get_user_language(user_id)
    pts = db.get_points(user_id)
    max_can_buy = min(db.MAX_BATCH_ACCOUNTS, pts // db.POINTS_PER_ACCOUNT)
    return InlineKeyboardMarkup([
        [
            colored_btn("1 (2ن)", callback_data="buy_1"),
            colored_btn("5 (10ن)", callback_data="buy_5"),
            colored_btn("10 (20ن)", callback_data="buy_10"),
        ],
        [
            colored_btn("25 (50ن)", callback_data="buy_25"),
            colored_btn("50 (100ن)", callback_data="buy_50"),
            colored_btn(f"{max_can_buy}", callback_data="buy_max"),
        ],
        [
            colored_btn(tr(lang, "btn_wizard"), callback_data="wiz_start"),
            colored_btn(tr(lang, "btn_server"), callback_data="region_menu"),
        ],
        [
            colored_btn(tr(lang, "btn_back"), callback_data="home"),
        ],
    ])


def region_keyboard(user_id: int) -> InlineKeyboardMarkup:
    lang = db.get_user_language(user_id)
    rows = []
    for i in range(0, len(db.SERVER_CHOICES), 2):
        row = []
        for code, label in db.SERVER_CHOICES[i:i + 2]:
            row.append(colored_btn(label, callback_data=f"reg_{code}"))
        rows.append(row)
    rows.append([colored_btn(tr(lang, "btn_back"), callback_data="home")])
    return InlineKeyboardMarkup(rows)


def owner_keyboard(user_id: int) -> InlineKeyboardMarkup:
    rows = [
        [
            colored_btn("🎟️ كود (نقاط + أشخاص)", callback_data="owner_make_code"),
            colored_btn("➕ شحن عبر ID", callback_data="owner_add_pts"),
        ],
        [
            colored_btn("📢 إضافة قناة إجبارية", callback_data="owner_add_ch"),
            colored_btn("🗑️ حذف قناة إجبارية", callback_data="owner_del_ch"),
        ],
        [
            colored_btn("🚫 حظر شخص (ID)", callback_data="owner_ban_user"),
            colored_btn("✅ فك حظر (ID)", callback_data="owner_unban_user"),
        ],
    ]
    if is_owner(user_id):
        rows.append([
            colored_btn("👮 إضافة مشرف (ID)", callback_data="owner_add_admin"),
            colored_btn("➖ إزالة مشرف (ID)", callback_data="owner_del_admin"),
        ])
    rows.append([
        colored_btn("📋 الإحصائيات والمشرفون", callback_data="owner_stats"),
        colored_btn("🔙 الرئيسية", callback_data="home"),
    ])
    return InlineKeyboardMarkup(rows)


def _channel_to_url(ch_ref: str) -> str | None:
    s = (ch_ref or "").strip()
    if s.startswith("@") and len(s) > 1:
        return f"https://t.me/{s[1:]}"
    if s.startswith("+") and len(s) > 1:
        return f"https://t.me/{s}"
    return None


def _channel_chat_target(ch_ref: str):
    s = (ch_ref or "").strip()
    if s.lstrip("-").isdigit():
        return int(s)
    return s


async def safe_reply_html(update: Update, text: str, reply_markup=None):
    if not update.message:
        return
    try:
        await update.message.reply_text(text, parse_mode="HTML", reply_markup=reply_markup)
    except BadRequest:
        await update.message.reply_text(text, reply_markup=reply_markup)


async def safe_edit_html(query, text: str, reply_markup=None):
    if not query:
        return
    try:
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=reply_markup)
    except BadRequest as exc:
        err_msg = str(exc).lower()
        if "message is not modified" in err_msg:
            return
        try:
            await query.edit_message_text(text, reply_markup=reply_markup)
        except TelegramError:
            if query.message:
                await query.message.reply_text(text, reply_markup=reply_markup)


async def get_unjoined_channels(context: ContextTypes.DEFAULT_TYPE, user_id: int) -> list[str]:
    channels = db.list_required_channels()
    if not channels:
        return []
    missing = []
    for ch in channels:
        target = _channel_chat_target(ch)
        try:
            member = await context.bot.get_chat_member(chat_id=target, user_id=user_id)
            status = getattr(member, "status", "")
            if status in ("left", "kicked"):
                missing.append(ch)
            elif status == "restricted" and getattr(member, "is_member", False) is False:
                missing.append(ch)
        except TelegramError:
            missing.append(ch)
    return missing


async def enforce_access_and_referral(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    user = update.effective_user
    if not user:
        return True
    uid = user.id
    db.ensure_user(uid, user.username or "", user.full_name or "")

    if not is_protected_staff(uid) and db.is_user_banned(uid):
        msg = tr(db.get_user_language(uid), "banned")
        if update.callback_query:
            try:
                await update.callback_query.answer(msg, show_alert=True)
            except TelegramError:
                pass
        elif update.message:
            await update.message.reply_text(msg)
        return False

    if not db.has_selected_language(uid):
        prompt = tr("ar", "choose_lang")
        if update.callback_query:
            await safe_edit_html(update.callback_query, prompt, reply_markup=language_keyboard())
        elif update.message:
            await safe_reply_html(update, prompt, reply_markup=language_keyboard())
        return False

    missing = await get_unjoined_channels(context, uid)
    if missing:
        lang = db.get_user_language(uid)
        btn_rows = []
        for idx, ch in enumerate(missing, 1):
            url = _channel_to_url(ch)
            if url:
                btn_rows.append([colored_btn(f"{tr(lang, 'sub_btn')} #{idx} ({ch})", url=url)])
            else:
                btn_rows.append([colored_btn(f"{ch}", callback_data="check_subs")])
        btn_rows.append([colored_btn(tr(lang, "sub_check"), callback_data="check_subs")])
        kb = InlineKeyboardMarkup(btn_rows)
        msg = tr(lang, "sub_prompt") + "\n" + "\n".join(f"• <code>{c}</code>" for c in missing)
        if update.callback_query:
            await safe_edit_html(update.callback_query, msg, reply_markup=kb)
        elif update.message:
            await safe_reply_html(update, msg, reply_markup=kb)
        return False

    awarded, ref_id, bonus_pts = db.try_complete_referral_reward(uid)
    if awarded and ref_id:
        ref_lang = db.get_user_language(ref_id)
        try:
            await context.bot.send_message(
                chat_id=ref_id,
                text=tr(ref_lang, "ref_bonus_owner", pts=bonus_pts),
                parse_mode="HTML",
            )
        except TelegramError:
            pass

    return True


async def render_home_text(user_id: int, full_name: str = "") -> str:
    u = db.ensure_user(user_id, "", full_name)
    lang = db.get_user_language(user_id)
    pts = int(u["points"])
    can_buy = pts // db.POINTS_PER_ACCOUNT
    return tr(
        lang,
        "home",
        pts=pts,
        can_buy=can_buy,
        price=db.POINTS_PER_ACCOUNT,
        prefix=u["custom_prefix"],
        region=u["region"],
    )


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or not update.message:
        return
    uid = user.id
    db.ensure_user(uid, user.username or "", user.full_name or "")
    context.user_data.pop("awaiting", None)
    context.user_data.pop("wiz", None)

    if not is_protected_staff(uid) and db.is_user_banned(uid):
        await update.message.reply_text(tr(db.get_user_language(uid), "banned"))
        return

    if context.args:
        raw_ref = context.args[0].strip()
        if raw_ref.isdigit():
            db.bind_referrer(uid, int(raw_ref))

    if not db.has_selected_language(uid):
        await safe_reply_html(update, tr("ar", "choose_lang"), reply_markup=language_keyboard())
        return

    if not await enforce_access_and_referral(update, context):
        return

    await safe_reply_html(
        update,
        await render_home_text(uid, user.full_name or ""),
        reply_markup=main_keyboard(uid),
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


async def execute_order(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    count: int,
    status_msg,
    prefix_override: str = None,
    region_override: str = None,
):
    user = update.effective_user
    uid = user.id
    u = db.ensure_user(uid, user.username or "", user.full_name or "")
    prefix = db.set_user_prefix(uid, prefix_override) if prefix_override else u["custom_prefix"]
    region = db.set_user_region(uid, region_override) if region_override else u["region"]

    if count < 1 or count > db.MAX_BATCH_ACCOUNTS:
        await safe_edit_html(status_msg, f"⚠️ 1 .. {db.MAX_BATCH_ACCOUNTS}", reply_markup=shop_keyboard(uid))
        return

    total_cost = count * db.POINTS_PER_ACCOUNT
    ok, rem_after_charge = db.charge_points(uid, total_cost, f"order:{count}x{prefix}@{region}")
    if not ok:
        await safe_edit_html(
            status_msg,
            f"❌ <b>{total_cost}</b> / <b>{rem_after_charge}</b>",
            reply_markup=shop_keyboard(uid),
        )
        return

    await safe_edit_html(status_msg, f"⚙️ <b>{count}</b> (<code>{prefix}</code> | <code>{region}</code>)...")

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
        f"✅ <b>{success_count}</b> / <b>{count}</b>\n"
        f"🌍 <code>{region}</code> | 🏷️ <code>{prefix}</code>\n"
        f"↩️ <b>{refund_amount}</b> | 💎 <b>{final_pts}</b>"
    )
    await safe_edit_html(status_msg, summary, reply_markup=main_keyboard(uid))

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
        preview_text = "📋 <b>Accounts:</b>\n\n<code>" + "\n".join(preview_lines) + "</code>"
        if len(lines) > 15:
            preview_text += f"\n\n<i>({len(lines)})</i>"

        await context.bot.send_document(
            chat_id=uid,
            document=bio,
            caption=preview_text if len(preview_text) <= 1024 else f"📋 {success_count}",
            parse_mode="HTML",
        )


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query:
        return
    data = query.data or ""
    user = query.from_user
    uid = user.id
    db.ensure_user(uid, user.username or "", user.full_name or "")

    if not is_protected_staff(uid) and db.is_user_banned(uid):
        try:
            await query.answer(tr(db.get_user_language(uid), "banned"), show_alert=True)
        except TelegramError:
            pass
        return

    if data.startswith("setlang_"):
        try:
            await query.answer()
        except TelegramError:
            pass
        chosen = data.replace("setlang_", "", 1)
        db.set_user_language(uid, chosen)
        if not await enforce_access_and_referral(update, context):
            return
        await safe_edit_html(
            query,
            await render_home_text(uid, user.full_name or ""),
            reply_markup=main_keyboard(uid),
        )
        return

    if data == "check_subs":
        if not await enforce_access_and_referral(update, context):
            try:
                await query.answer(tr(db.get_user_language(uid), "sub_not_yet"), show_alert=True)
            except TelegramError:
                pass
            return
        try:
            await query.answer()
        except TelegramError:
            pass
        await safe_edit_html(
            query,
            await render_home_text(uid, user.full_name or ""),
            reply_markup=main_keyboard(uid),
        )
        return

    if not await enforce_access_and_referral(update, context):
        return

    try:
        await query.answer()
    except TelegramError:
        pass
    lang = db.get_user_language(uid)

    if data == "home":
        context.user_data.pop("awaiting", None)
        context.user_data.pop("wiz", None)
        await safe_edit_html(
            query,
            await render_home_text(uid, user.full_name or ""),
            reply_markup=main_keyboard(uid),
        )
        return

    if data == "wiz_start":
        context.user_data["wiz"] = {}
        context.user_data["awaiting"] = "wiz_name"
        await safe_edit_html(
            query,
            tr(lang, "step1_ask_name"),
            reply_markup=InlineKeyboardMarkup([[colored_btn(tr(lang, "btn_back"), callback_data="home")]]),
        )
        return

    if data.startswith("wiz_cnt_"):
        count = int(data.replace("wiz_cnt_", "", 1))
        wiz = context.user_data.get("wiz", {})
        wiz["count"] = count
        context.user_data["wiz"] = wiz
        context.user_data.pop("awaiting", None)
        cost = count * db.POINTS_PER_ACCOUNT
        await safe_edit_html(
            query,
            tr(lang, "step3_ask_server", count=count, cost=cost),
            reply_markup=wizard_server_keyboard(uid),
        )
        return

    if data.startswith("wiz_srv_"):
        srv = data.replace("wiz_srv_", "", 1)
        wiz = context.user_data.get("wiz", {})
        prefix_val = wiz.get("prefix")
        count_val = int(wiz.get("count", 1))
        context.user_data.pop("wiz", None)
        context.user_data.pop("awaiting", None)
        await execute_order(
            update,
            context,
            count_val,
            query,
            prefix_override=prefix_val,
            region_override=srv,
        )
        return

    if data == "invite_menu":
        bot_username = (context.bot.username or "").strip()
        if not bot_username:
            me = await context.bot.get_me()
            bot_username = me.username or ""
        invite_link = f"https://t.me/{bot_username}?start={uid}" if bot_username else f"ID: {uid}"
        await safe_edit_html(
            query,
            tr(lang, "invite_msg", reward=db.REFERRAL_REWARD_POINTS, link=invite_link),
            reply_markup=InlineKeyboardMarkup([[colored_btn(tr(lang, "btn_back"), callback_data="home")]]),
        )
        return

    if data == "daily_gift":
        ok, info, new_pts = db.claim_daily_gift(uid)
        if ok:
            await safe_edit_html(
                query,
                tr(lang, "daily_ok", gift=db.DAILY_GIFT_POINTS, pts=new_pts),
                reply_markup=main_keyboard(uid),
            )
        else:
            await safe_edit_html(
                query,
                tr(lang, "daily_wait", rem=info),
                reply_markup=main_keyboard(uid),
            )
        return

    if data == "my_wallet":
        pts = db.get_points(uid)
        await safe_edit_html(
            query,
            f"💎 <b>{pts}</b> ({pts // db.POINTS_PER_ACCOUNT})\n🆔 <code>{uid}</code>",
            reply_markup=main_keyboard(uid),
        )
        return

    if data == "shop_menu":
        pts = db.get_points(uid)
        u = db.ensure_user(uid)
        await safe_edit_html(
            query,
            f"🛒 💎 <b>{pts}</b> | 🌍 <code>{u['region']}</code> | 🏷️ <code>{u['custom_prefix']}</code>",
            reply_markup=shop_keyboard(uid),
        )
        return

    if data.startswith("buy_"):
        part = data.replace("buy_", "", 1)
        if part == "max":
            qty = min(db.MAX_BATCH_ACCOUNTS, db.get_points(uid) // db.POINTS_PER_ACCOUNT)
            if qty <= 0:
                await safe_edit_html(query, "❌ 0", reply_markup=shop_keyboard(uid))
                return
        else:
            qty = int(part)
        await execute_order(update, context, qty, query)
        return

    if data == "region_menu":
        await safe_edit_html(query, "🌍", reply_markup=region_keyboard(uid))
        return

    if data.startswith("reg_"):
        reg = data.replace("reg_", "", 1)
        saved_reg = db.set_user_region(uid, reg)
        await safe_edit_html(
            query,
            f"✅ <code>{saved_reg}</code>",
            reply_markup=main_keyboard(uid),
        )
        return

    if data == "redeem_prompt":
        context.user_data["awaiting"] = "redeem_code"
        await safe_edit_html(
            query,
            "🎟️",
            reply_markup=InlineKeyboardMarkup([[colored_btn(tr(lang, "btn_back"), callback_data="home")]]),
        )
        return

    if data == "owner_menu":
        if not is_staff(uid):
            return
        await safe_edit_html(query, "👑", reply_markup=owner_keyboard(uid))
        return

    if data == "owner_make_code":
        if not is_staff(uid):
            return
        context.user_data["awaiting"] = "owner_make_code"
        await safe_edit_html(
            query,
            "🎟️ <code>20 5</code>",
            reply_markup=InlineKeyboardMarkup([[colored_btn("🔙", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_add_pts":
        if not is_staff(uid):
            return
        context.user_data["awaiting"] = "owner_add_pts"
        await safe_edit_html(
            query,
            "➕ <code>123456789 40</code>",
            reply_markup=InlineKeyboardMarkup([[colored_btn("🔙", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_add_ch":
        if not is_staff(uid):
            return
        context.user_data["awaiting"] = "owner_add_ch"
        await safe_edit_html(
            query,
            "📢 <code>@channel</code> أو <code>https://t.me/channel</code> أو <code>-100...</code>",
            reply_markup=InlineKeyboardMarkup([[colored_btn("🔙", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_del_ch":
        if not is_staff(uid):
            return
        context.user_data["awaiting"] = "owner_del_ch"
        chs = db.list_required_channels()
        ch_list = "\n".join(f"• <code>{c}</code>" for c in chs) or "—"
        await safe_edit_html(
            query,
            f"🗑️ <code>@channel</code>\n{ch_list}",
            reply_markup=InlineKeyboardMarkup([[colored_btn("🔙", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_ban_user":
        if not is_staff(uid):
            return
        context.user_data["awaiting"] = "owner_ban_user"
        await safe_edit_html(
            query,
            "🚫 <code>123456789</code>",
            reply_markup=InlineKeyboardMarkup([[colored_btn("🔙", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_unban_user":
        if not is_staff(uid):
            return
        context.user_data["awaiting"] = "owner_unban_user"
        await safe_edit_html(
            query,
            "✅ <code>123456789</code>",
            reply_markup=InlineKeyboardMarkup([[colored_btn("🔙", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_add_admin":
        if not is_owner(uid):
            return
        context.user_data["awaiting"] = "owner_add_admin"
        await safe_edit_html(
            query,
            "👮 <code>123456789</code>",
            reply_markup=InlineKeyboardMarkup([[colored_btn("🔙", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_del_admin":
        if not is_owner(uid):
            return
        context.user_data["awaiting"] = "owner_del_admin"
        admins = db.list_admins()
        adm_txt = "\n".join(f"• <code>{a}</code>" for a in admins) or "—"
        await safe_edit_html(
            query,
            f"➖ <code>123456789</code>\n{adm_txt}",
            reply_markup=InlineKeyboardMarkup([[colored_btn("🔙", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_stats":
        if not is_staff(uid):
            return
        st = db.store_stats()
        chs = db.list_required_channels()
        admins = db.list_admins()
        chs_txt = "\n".join(f"• <code>{c}</code>" for c in chs) or "—"
        adm_txt = ", ".join(f"<code>{a}</code>" for a in admins) or "—"
        await safe_edit_html(
            query,
            f"📊 👥 <b>{st['users']}</b> | 💎 <b>{st['total_points']}</b> | 🎟️ <b>{st['active_codes']}</b> | 🚫 <b>{st['banned']}</b> | 📢 <b>{st['channels']}</b> | 👮 <b>{st['admins']}</b>\n👮 المشرفون: {adm_txt}\n{chs_txt}",
            reply_markup=owner_keyboard(uid),
        )
        return


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    if not await enforce_access_and_referral(update, context):
        return
    user = update.effective_user
    uid = user.id
    db.ensure_user(uid, user.username or "", user.full_name or "")
    lang = db.get_user_language(uid)
    txt = (update.message.text or "").strip()
    awaiting = context.user_data.get("awaiting")

    if awaiting == "wiz_name":
        saved_prefix = db.set_user_prefix(uid, txt)
        context.user_data["wiz"] = {"prefix": saved_prefix}
        context.user_data["awaiting"] = "wiz_count_text"
        await safe_reply_html(
            update,
            tr(lang, "step2_ask_count", prefix=saved_prefix),
            reply_markup=wizard_count_keyboard(uid),
        )
        return

    if awaiting == "wiz_count_text" and txt.isdigit():
        count = int(txt)
        if 1 <= count <= db.MAX_BATCH_ACCOUNTS:
            wiz = context.user_data.get("wiz", {})
            wiz["count"] = count
            context.user_data["wiz"] = wiz
            context.user_data.pop("awaiting", None)
            cost = count * db.POINTS_PER_ACCOUNT
            await safe_reply_html(
                update,
                tr(lang, "step3_ask_server", count=count, cost=cost),
                reply_markup=wizard_server_keyboard(uid),
            )
            return

    if awaiting == "redeem_code":
        context.user_data.pop("awaiting", None)
        ok, msg, new_pts = db.redeem_point_code(uid, txt)
        icon = "✅" if ok else "❌"
        await safe_reply_html(update, f"{icon} {msg} | 💎 <b>{new_pts}</b>", reply_markup=main_keyboard(uid))
        return

    if awaiting == "owner_make_code" and is_staff(uid):
        context.user_data.pop("awaiting", None)
        parts = txt.split()
        if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
            await safe_reply_html(update, "❌ <code>20 5</code>", reply_markup=owner_keyboard(uid))
            return
        pts = int(parts[0])
        uses = int(parts[1])
        custom_code = parts[2] if len(parts) >= 3 else ""
        ok, res_code = db.create_point_code(pts, uses, uid, custom_code)
        if ok:
            await safe_reply_html(
                update,
                f"✅ <code>{res_code}</code> | 💎 <b>{pts}</b> | 👥 <b>{uses}</b>",
                reply_markup=owner_keyboard(uid),
            )
        else:
            await safe_reply_html(update, f"❌ {res_code}", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_add_pts" and is_staff(uid):
        context.user_data.pop("awaiting", None)
        parts = txt.split()
        if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
            await safe_reply_html(update, "❌ <code>123456789 40</code>", reply_markup=owner_keyboard(uid))
            return
        target_id = int(parts[0])
        add_amt = int(parts[1])
        ok, total_user_pts = db.add_points_by_id(target_id, add_amt, f"staff:{uid}")
        if ok:
            await safe_reply_html(
                update,
                f"✅ <b>+{add_amt}</b> -> <code>{target_id}</code> (<b>{total_user_pts}</b>)",
                reply_markup=owner_keyboard(uid),
            )
        else:
            await safe_reply_html(update, "❌", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_add_ch" and is_staff(uid):
        context.user_data.pop("awaiting", None)
        ok, val = db.add_required_channel(txt)
        if ok:
            await safe_reply_html(update, f"✅ <code>{val}</code>", reply_markup=owner_keyboard(uid))
        else:
            await safe_reply_html(update, f"❌ {val}", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_del_ch" and is_staff(uid):
        context.user_data.pop("awaiting", None)
        ok = db.remove_required_channel(txt)
        await safe_reply_html(update, "✅" if ok else "❌", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_ban_user" and is_staff(uid):
        context.user_data.pop("awaiting", None)
        if not txt.isdigit():
            await safe_reply_html(update, "❌ <code>123456789</code>", reply_markup=owner_keyboard(uid))
            return
        target_id = int(txt)
        if is_protected_staff(target_id):
            await safe_reply_html(update, "⚠️", reply_markup=owner_keyboard(uid))
            return
        db.set_user_ban(target_id, True)
        await safe_reply_html(update, f"🚫 <code>{target_id}</code>", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_unban_user" and is_staff(uid):
        context.user_data.pop("awaiting", None)
        if not txt.isdigit():
            await safe_reply_html(update, "❌ <code>123456789</code>", reply_markup=owner_keyboard(uid))
            return
        target_id = int(txt)
        db.set_user_ban(target_id, False)
        await safe_reply_html(update, f"✅ <code>{target_id}</code>", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_add_admin" and is_owner(uid):
        context.user_data.pop("awaiting", None)
        if not txt.isdigit():
            await safe_reply_html(update, "❌ <code>123456789</code>", reply_markup=owner_keyboard(uid))
            return
        target_id = int(txt)
        if is_owner(target_id):
            await safe_reply_html(update, "⚠️", reply_markup=owner_keyboard(uid))
            return
        db.add_admin(target_id, uid)
        await safe_reply_html(update, f"👮 <code>{target_id}</code>", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_del_admin" and is_owner(uid):
        context.user_data.pop("awaiting", None)
        if not txt.isdigit():
            await safe_reply_html(update, "❌ <code>123456789</code>", reply_markup=owner_keyboard(uid))
            return
        target_id = int(txt)
        ok = db.remove_admin(target_id)
        await safe_reply_html(update, "✅" if ok else "❌", reply_markup=owner_keyboard(uid))
        return

    await safe_reply_html(
        update,
        await render_home_text(uid, user.full_name or ""),
        reply_markup=main_keyboard(uid),
    )


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE):
    if isinstance(context.error, Conflict):
        logging.warning("Polling conflict detected; another instance may be stopping or active.")
        return
    logging.error("Unhandled exception while processing update: %s", context.error, exc_info=context.error)


if __name__ == "__main__":
    if not TELEGRAM_BOT_TOKEN:
        raise RuntimeError("يرجى ضبط متغير البيئة TELEGRAM_BOT_TOKEN قبل التشغيل.")
    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_error_handler(on_error)
    print("🚀 بوت المتجر وتوليد الحسابات يعمل الآن...")
    app.run_polling(drop_pending_updates=True)
