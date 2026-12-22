# -*- coding: utf-8 -*-
import os
import io
import re
import sys
import html
import json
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

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    BotCommand,
    BotCommandScopeAllPrivateChats,
)
from telegram.constants import ChatType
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
STORE_NAME = os.environ.get("STORE_NAME", "").strip() or "Nova Store"
BUY_URL = os.environ.get("BUY_URL", "").strip()
USER_ORDERS_FILE = BASE_DIR / "user_order_history.json"

RANKS = [(0, "🥉 Bronze"), (50, "🥈 Silver"), (250, "🥇 Gold"), (1000, "💎 Diamond")]


def is_owner(user_id: int) -> bool:
    return OWNER_ID != 0 and int(user_id) == OWNER_ID


def is_staff(user_id: int) -> bool:
    return is_owner(user_id) or db.is_admin(user_id)


def is_protected_staff(user_id: int) -> bool:
    return is_owner(user_id) or db.is_admin(user_id)


def colored_btn(text: str, callback_data: str = None, url: str = None, style: str = "primary") -> InlineKeyboardButton:
    # الألوان: primary أزرق، success أخضر، danger أحمر
    extra = {"style": style}
    if url is not None:
        return InlineKeyboardButton(text=text, url=url, api_kwargs=extra)
    return InlineKeyboardButton(text=text, callback_data=(callback_data or "home")[:64], api_kwargs=extra)


def _load_order_history_store() -> dict:
    if not USER_ORDERS_FILE.exists():
        return {}
    try:
        data = json.loads(USER_ORDERS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_order_history_store(store: dict) -> None:
    try:
        tmp = USER_ORDERS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, USER_ORDERS_FILE)
    except Exception:
        logging.exception("Failed saving user order history")


def record_user_order(user_id: int, prefix: str, region: str, requested: int, refund: int, accounts: list[dict]) -> int:
    store = _load_order_history_store()
    uid_str = str(user_id)
    user_orders = store.setdefault(uid_str, [])
    order_num = len(user_orders) + 1
    clean_accs = []
    for acc in accounts:
        if isinstance(acc, dict):
            clean_accs.append({
                "name": str(acc.get("name") or ""),
                "uid": str(acc.get("uid") or acc.get("id") or ""),
                "password": str(acc.get("password") or ""),
                "region": str(acc.get("region") or region),
            })
    user_orders.append({
        "order_num": order_num,
        "prefix": prefix,
        "region": region,
        "requested": int(requested),
        "created": len(clean_accs),
        "refund": int(refund),
        "ts": int(time.time()),
        "accounts": clean_accs,
    })
    _save_order_history_store(store)
    return order_num


def get_user_orders(user_id: int) -> list[dict]:
    store = _load_order_history_store()
    orders = store.get(str(user_id), [])
    return orders if isinstance(orders, list) else []


def rank_line(total: int) -> str:
    idx = max(i for i, (need, _) in enumerate(RANKS) if total >= need)
    low, badge = RANKS[idx]
    if idx == len(RANKS) - 1:
        return f"{badge}  ▰▰▰▰▰"
    high = RANKS[idx + 1][0]
    filled = (total - low) * 5 // (high - low)
    return f"{badge}  {'▰' * filled}{'▱' * (5 - filled)}  {total}/{high}"


TEXTS = {
    "ar": {
        "btn_wheel": "🎡 عجلة الحظ",
        "btn_top": "🏆 المتصدرون",
        "btn_buy": "💳 شراء نقاط",
        "btn_lang": "🌐 اللغة",
        "btn_history": "📂 حساباتي السابقة",
        "wheel_spin": "🎡 <b>العجلة تدور...</b>\n\n{strip}",
        "wheel_win": "🎉 <b>مبروك! ربحت {prize} نقطة</b>\n\n💎 رصيدك: <b>{pts}</b>\n⏰ لفة جديدة بعد 24 ساعة.",
        "wheel_lose": "😅 <b>لم تربح هذه المرة</b>\n\n💎 رصيدك: <b>{pts}</b>\n⏰ جرب مرة أخرى بعد 24 ساعة.",
        "wheel_wait": "⏳ استخدمت لفة اليوم.\nارجع بعد: <b>{rem}</b>",
        "streak_info": "🔥 أيام متتالية: <b>{streak}</b>\n🎁 مكافأة إضافية <b>{bonus}</b> نقاط كل {every} أيام.",
        "top": "🏆 <b>أكثر المستخدمين إنشاءً</b>\n\n{rows}",
        "top_empty": "لا توجد نتائج بعد. كن أول المتصدرين!",
        "banned": "🚫 تم حظرك من استخدام هذا البوت.",
        "private_only": "استخدم البوت في المحادثة الخاصة فقط.",
        "choose_lang": "🌐 <b>اختر لغتك:</b>",
        "home": "✨ <b>{store}</b> ✨\n━━━━━━━━━━━━\n{rank}\n\n💎 الرصيد: <b>{pts}</b> نقطة\n📦 يكفي لـ: <b>{can_buy}</b> حساب\n📊 أنشأت: <b>{total}</b> حساب\n🔥 أيامك المتتالية: <b>{streak}</b>\n━━━━━━━━━━━━\n🏷️ <code>{prefix}</code>  •  🌍 <code>{region}</code>  •  💰 {price} نقطة/حساب",
        "btn_wizard": "⚡ إنشاء حسابات",
        "btn_server": "🌍 تغيير السيرفر",
        "btn_shop": "🛒 شراء سريع",
        "btn_invite": "🎁 دعوة صديق (+{n})",
        "btn_daily": "☀️ هدية يومية (+{n})",
        "btn_code": "🎟️ إدخال كود",
        "btn_wallet": "💎 رصيدي",
        "btn_help": "❓ طريقة الاستخدام",
        "btn_staff": "👑 لوحة الإدارة",
        "btn_back": "🔙 الرئيسية",
        "btn_keep_name": "✅ استخدم الاسم: {prefix}",
        "help": (
            "❓ <b>طريقة الاستخدام</b>\n\n"
            "1️⃣ اضغط «إنشاء حسابات».\n"
            "2️⃣ اكتب الاسم، ثم اختر العدد.\n"
            "3️⃣ اختر السيرفر، فيبدأ الإنشاء ويظهر لك زر اختيار الصيغة لإرسال الملف.\n\n"
            "💎 <b>للحصول على نقاط:</b> الهدية اليومية، دعوة الأصدقاء، أو إدخال كود.\n"
            "↩️ إذا لم يُنشأ كامل العدد، يصلك ما تم إنشاؤه وترجع نقاط الباقي إليك تلقائياً."
        ),
        "step1_ask_name": "🏷️ <b>الخطوة 1 من 3: الاسم</b>\n\nاكتب اسم الحسابات (يدعم العربية، الأسماء المزخرفة، الحروف الإنجليزية والأرقام).\nأمثلة: <code>عبدالرحيم</code> أو <code>𝑅𝐴7 𝑆𝑇𝑂𝑅</code>",
        "bad_name": "⚠️ الاسم غير صالح. أرسل اسماً واضحاً يدعم العربية أو الزخرفة أو الحروف والأرقام، مثل <code>عبدالرحيم</code> أو <code>𝑅𝐴7 𝑆𝑇𝑂𝑅</code>.",
        "step2_ask_count": "✅ الاسم: <code>{prefix}</code>\n\n🔢 <b>الخطوة 2 من 3: العدد</b>\n\nاختر من الأزرار أو اكتب رقماً من 1 إلى {max}.",
        "bad_count": "⚠️ اكتب رقماً فقط من 1 إلى {max}.",
        "step3_ask_server": "✅ العدد: <b>{count}</b>\n💰 التكلفة: <b>{cost}</b> نقطة\n\n🌍 <b>الخطوة 3 من 3: اختر السيرفر</b>\n<i>يبدأ الإنشاء فور اختيارك.</i>",
        "shop": "🛒 <b>شراء سريع</b>\n\n💎 رصيدك: <b>{pts}</b> نقطة\n🏷️ الاسم: <code>{prefix}</code>\n🌍 السيرفر: <code>{region}</code>\n\nاختر العدد:",
        "btn_pack": "{n} حساب ({cost} نقطة)",
        "btn_max": "أقصى عدد ({n})",
        "bad_range": "⚠️ العدد يجب أن يكون من 1 إلى {max}.",
        "no_points": "❌ <b>رصيدك لا يكفي</b>\n\nالمطلوب: <b>{cost}</b> نقطة\nرصيدك: <b>{pts}</b> نقطة",
        "working": "⏳ <b>جاري إنشاء {count} حساب...</b>\n\n🏷️ <code>{prefix}</code> | 🌍 <code>{region}</code>\nانتظر قليلاً.",
        "summary": "✅ <b>انتهى الإنشاء</b>\n\n📦 تم إنشاء: <b>{ok}</b> من <b>{count}</b>\n🌍 السيرفر: <code>{region}</code>\n🏷️ الاسم: <code>{prefix}</code>\n↩️ النقاط المرتجعة: <b>{refund}</b>\n💎 رصيدك: <b>{pts}</b>",
        "accounts_title": "📋 <b>الحسابات:</b>",
        "more_in_file": "<i>العدد الكلي {n}، والباقي داخل الملف.</i>",
        "wallet": "💎 <b>رصيدك</b>\n\nالنقاط: <b>{pts}</b>\nتكفي لـ: <b>{can_buy}</b> حساب\nرقمك (ID): <code>{uid}</code>",
        "region_menu": "🌍 <b>اختر السيرفر:</b>",
        "region_saved": "✅ تم حفظ السيرفر: <code>{region}</code>",
        "ask_code": "🎟️ <b>أرسل الكود الآن:</b>",
        "invite_msg": "🎁 <b>ادعُ أصدقاءك</b>\n\nتحصل على <b>{reward}</b> نقاط عن كل صديق يدخل من رابطك ويشترك في القنوات المطلوبة.\n\n🔗 رابطك:\n<code>{link}</code>",
        "daily_ok": "☀️ حصلت على <b>{gift}</b> نقطة.\n💎 رصيدك الآن: <b>{pts}</b>",
        "daily_wait": "⏳ أخذت هدية اليوم.\nارجع بعد: <b>{rem}</b>",
        "sub_prompt": "📢 <b>اشترك في القنوات التالية، ثم اضغط «تحققت»:</b>",
        "sub_btn": "📢 اشتراك في القناة",
        "sub_check": "✅ تحققت من الاشتراك",
        "sub_not_yet": "❌ لم تشترك في كل القنوات بعد.",
        "ref_bonus_owner": "🎉 انضم صديق عبر رابطك، وحصلت على <b>{pts}</b> نقاط.",
    },
    "en": {
        "btn_wheel": "🎡 Lucky wheel",
        "btn_top": "🏆 Leaderboard",
        "btn_buy": "💳 Buy points",
        "btn_lang": "🌐 Language",
        "btn_history": "📂 My past batches",
        "wheel_spin": "🎡 <b>Spinning...</b>\n\n{strip}",
        "wheel_win": "🎉 <b>You won {prize} points!</b>\n\n💎 Balance: <b>{pts}</b>\n⏰ Next spin in 24 hours.",
        "wheel_lose": "😅 <b>No prize this time</b>\n\n💎 Balance: <b>{pts}</b>\n⏰ Try again in 24 hours.",
        "wheel_wait": "⏳ You already spun today.\nCome back in: <b>{rem}</b>",
        "streak_info": "🔥 Daily streak: <b>{streak}</b>\n🎁 Extra <b>{bonus}</b> points every {every} days.",
        "top": "🏆 <b>Top creators</b>\n\n{rows}",
        "top_empty": "No results yet. Be the first!",
        "banned": "🚫 You are banned from using this bot.",
        "private_only": "Please use the bot in a private chat.",
        "choose_lang": "🌐 <b>Choose your language:</b>",
        "home": "✨ <b>{store}</b> ✨\n━━━━━━━━━━━━\n{rank}\n\n💎 Balance: <b>{pts}</b> points\n📦 Enough for: <b>{can_buy}</b> accounts\n📊 Created: <b>{total}</b> accounts\n🔥 Daily streak: <b>{streak}</b>\n━━━━━━━━━━━━\n🏷️ <code>{prefix}</code>  •  🌍 <code>{region}</code>  •  💰 {price} pts/account",
        "btn_wizard": "⚡ Create accounts",
        "btn_server": "🌍 Change server",
        "btn_shop": "🛒 Quick buy",
        "btn_invite": "🎁 Invite a friend (+{n})",
        "btn_daily": "☀️ Daily gift (+{n})",
        "btn_code": "🎟️ Enter code",
        "btn_wallet": "💎 My balance",
        "btn_help": "❓ How to use",
        "btn_staff": "👑 Admin panel",
        "btn_back": "🔙 Home",
        "btn_keep_name": "✅ Use name: {prefix}",
        "help": (
            "❓ <b>How to use</b>\n\n"
            "1️⃣ Tap “Create accounts”.\n"
            "2️⃣ Type a name, then pick how many.\n"
            "3️⃣ Pick a server. Choose format when done to receive the file.\n\n"
            "💎 <b>Get points:</b> daily gift, inviting friends, or a code.\n"
            "↩️ Points for unfulfilled accounts are refunded automatically."
        ),
        "step1_ask_name": "🏷️ <b>Step 1 of 3: Name</b>\n\nType a name (supports Arabic, decorated/stylized names, letters & numbers).\nExamples: <code>عبدالرحيم</code> or <code>𝑅𝐴7 𝑆𝑇𝑂𝑅</code>",
        "bad_name": "⚠️ Invalid name. Use Arabic, decorated/stylized characters, letters, or numbers, e.g. <code>عبدالرحيم</code> or <code>𝑅𝐴7 𝑆𝑇𝑂𝑅</code>.",
        "step2_ask_count": "✅ Name: <code>{prefix}</code>\n\n🔢 <b>Step 2 of 3: How many?</b>\n\nTap a button or type a number from 1 to {max}.",
        "bad_count": "⚠️ Type a number from 1 to {max}.",
        "step3_ask_server": "✅ Count: <b>{count}</b>\n💰 Cost: <b>{cost}</b> points\n\n🌍 <b>Step 3 of 3: Pick a server</b>\n<i>Creation starts as soon as you choose.</i>",
        "shop": "🛒 <b>Quick buy</b>\n\n💎 Balance: <b>{pts}</b> points\n🏷️ Name: <code>{prefix}</code>\n🌍 Server: <code>{region}</code>\n\nHow many?",
        "btn_pack": "{n} acc. ({cost} pts)",
        "btn_max": "Max ({n})",
        "bad_range": "⚠️ The count must be from 1 to {max}.",
        "no_points": "❌ <b>Not enough points</b>\n\nNeeded: <b>{cost}</b>\nBalance: <b>{pts}</b>",
        "working": "⏳ <b>Creating {count} accounts...</b>\n\n🏷️ <code>{prefix}</code> | 🌍 <code>{region}</code>\nPlease wait.",
        "summary": "✅ <b>Done</b>\n\n📦 Created: <b>{ok}</b> of <b>{count}</b>\n🌍 Server: <code>{region}</code>\n🏷️ Name: <code>{prefix}</code>\n↩️ Refunded points: <b>{refund}</b>\n💎 Balance: <b>{pts}</b>",
        "accounts_title": "📋 <b>Accounts:</b>",
        "more_in_file": "<i>{n} in total, the rest are in the file.</i>",
        "wallet": "💎 <b>Your balance</b>\n\nPoints: <b>{pts}</b>\nEnough for: <b>{can_buy}</b> accounts\nYour ID: <code>{uid}</code>",
        "region_menu": "🌍 <b>Pick a server:</b>",
        "region_saved": "✅ Server saved: <code>{region}</code>",
        "ask_code": "🎟️ <b>Send your code now:</b>",
        "invite_msg": "🎁 <b>Invite friends</b>\n\nEarn <b>{reward}</b> points for each friend who joins with your link and subscribes to the required channels.\n\n🔗 Your link:\n<code>{link}</code>",
        "daily_ok": "☀️ You got <b>{gift}</b> points.\n💎 Balance: <b>{pts}</b>",
        "daily_wait": "⏳ You already took today's gift.\nCome back in: <b>{rem}</b>",
        "sub_prompt": "📢 <b>Join these channels, then tap “Check”:</b>",
        "sub_btn": "📢 Join channel",
        "sub_check": "✅ Check subscription",
        "sub_not_yet": "❌ You haven't joined all channels yet.",
        "ref_bonus_owner": "🎉 A friend joined with your link. You earned <b>{pts}</b> points.",
    },
    "fr": {
        "btn_wheel": "🎡 Roue de la chance",
        "btn_top": "🏆 Classement",
        "btn_buy": "💳 Acheter des points",
        "btn_lang": "🌐 Langue",
        "btn_history": "📂 Mes lots précédents",
        "wheel_spin": "🎡 <b>La roue tourne...</b>\n\n{strip}",
        "wheel_win": "🎉 <b>Vous gagnez {prize} points !</b>\n\n💎 Solde : <b>{pts}</b>\n⏰ Prochain tour dans 24 h.",
        "wheel_lose": "😅 <b>Pas de gain cette fois</b>\n\n💎 Solde : <b>{pts}</b>\n⏰ Réessayez dans 24 h.",
        "wheel_wait": "⏳ Tour du jour déjà utilisé.\nRevenez dans : <b>{rem}</b>",
        "streak_info": "🔥 Jours d'affilée : <b>{streak}</b>\n🎁 <b>{bonus}</b> points en plus tous les {every} jours.",
        "top": "🏆 <b>Meilleurs créateurs</b>\n\n{rows}",
        "top_empty": "Aucun résultat. Soyez le premier !",
        "banned": "🚫 Vous êtes banni de ce bot.",
        "private_only": "Utilisez le bot en conversation privée.",
        "choose_lang": "🌐 <b>Choisissez votre langue :</b>",
        "home": "✨ <b>{store}</b> ✨\n━━━━━━━━━━━━\n{rank}\n\n💎 Solde : <b>{pts}</b> points\n📦 Suffisant pour : <b>{can_buy}</b> comptes\n📊 Créés : <b>{total}</b> comptes\n🔥 Jours d'affilée : <b>{streak}</b>\n━━━━━━━━━━━━\n🏷️ <code>{prefix}</code>  •  🌍 <code>{region}</code>  •  💰 {price} pts/compte",
        "btn_wizard": "⚡ Créer des comptes",
        "btn_server": "🌍 Changer de serveur",
        "btn_shop": "🛒 Achat rapide",
        "btn_invite": "🎁 Inviter un ami (+{n})",
        "btn_daily": "☀️ Cadeau du jour (+{n})",
        "btn_code": "🎟️ Entrer un code",
        "btn_wallet": "💎 Mon solde",
        "btn_help": "❓ Mode d'emploi",
        "btn_staff": "👑 Administration",
        "btn_back": "🔙 Accueil",
        "btn_keep_name": "✅ Garder le nom : {prefix}",
        "help": (
            "❓ <b>Mode d'emploi</b>\n\n"
            "1️⃣ Touchez « Créer des comptes ».\n"
            "2️⃣ Tapez un nom, puis choisissez le nombre.\n"
            "3️⃣ Choisissez le serveur et le format pour recevoir le fichier.\n\n"
            "💎 <b>Gagner des points :</b> cadeau du jour, parrainage ou code.\n"
            "↩️ Les points des comptes non créés sont remboursés automatiquement."
        ),
        "step1_ask_name": "🏷️ <b>Étape 1 sur 3 : le nom</b>\n\nTapez un nom (accepte l'arabe, les noms décorés/stylisés, lettres et chiffres).\nExemples : <code>عبدالرحيم</code> ou <code>𝑅𝐴7 𝑆𝑇𝑂𝑅</code>",
        "bad_name": "⚠️ Nom non valide. Utilisez l'arabe, des caractères décorés/stylisés, des lettres ou des chiffres.",
        "step2_ask_count": "✅ Nom : <code>{prefix}</code>\n\n🔢 <b>Étape 2 sur 3 : le nombre</b>\n\nTouchez un bouton ou tapez un nombre de 1 à {max}.",
        "bad_count": "⚠️ Tapez un nombre de 1 à {max}.",
        "step3_ask_server": "✅ Nombre : <b>{count}</b>\n💰 Coût : <b>{cost}</b> points\n\n🌍 <b>Étape 3 sur 3 : le serveur</b>\n<i>La création démarre dès votre choix.</i>",
        "shop": "🛒 <b>Achat rapide</b>\n\n💎 Solde : <b>{pts}</b> points\n🏷️ Nom : <code>{prefix}</code>\n🌍 Serveur : <code>{region}</code>\n\nCombien ?",
        "btn_pack": "{n} cpt ({cost} pts)",
        "btn_max": "Maximum ({n})",
        "bad_range": "⚠️ Le nombre doit être entre 1 et {max}.",
        "no_points": "❌ <b>Solde insuffisant</b>\n\nNécessaire : <b>{cost}</b>\nSolde : <b>{pts}</b>",
        "working": "⏳ <b>Création de {count} comptes...</b>\n\n🏷️ <code>{prefix}</code> | 🌍 <code>{region}</code>\nVeuillez patienter.",
        "summary": "✅ <b>Terminé</b>\n\n📦 Créés : <b>{ok}</b> sur <b>{count}</b>\n🌍 Serveur : <code>{region}</code>\n🏷️ Nom : <code>{prefix}</code>\n↩️ Points remboursés : <b>{refund}</b>\n💎 Solde : <b>{pts}</b>",
        "accounts_title": "📋 <b>Comptes :</b>",
        "more_in_file": "<i>{n} au total, la suite est dans le fichier.</i>",
        "wallet": "💎 <b>Votre solde</b>\n\nPoints : <b>{pts}</b>\nSuffisant pour : <b>{can_buy}</b> comptes\nVotre ID : <code>{uid}</code>",
        "region_menu": "🌍 <b>Choisissez un serveur :</b>",
        "region_saved": "✅ Serveur enregistré : <code>{region}</code>",
        "ask_code": "🎟️ <b>Envoyez votre code :</b>",
        "invite_msg": "🎁 <b>Invitez vos amis</b>\n\nGagnez <b>{reward}</b> points pour chaque ami qui rejoint via votre lien et s'abonne aux canaux requis.\n\n🔗 Votre lien :\n<code>{link}</code>",
        "daily_ok": "☀️ Vous avez reçu <b>{gift}</b> points.\n💎 Solde : <b>{pts}</b>",
        "daily_wait": "⏳ Cadeau déjà pris.\nRevenez dans : <b>{rem}</b>",
        "sub_prompt": "📢 <b>Rejoignez ces canaux, puis touchez « Vérifier » :</b>",
        "sub_btn": "📢 Rejoindre le canal",
        "sub_check": "✅ Vérifier l'abonnement",
        "sub_not_yet": "❌ Vous n'avez pas encore rejoint tous les canaux.",
        "ref_bonus_owner": "🎉 Un ami a rejoint via votre lien. Vous gagnez <b>{pts}</b> points.",
    },
}


def tr(lang: str, key: str, **fmt) -> str:
    lang_map = TEXTS.get(lang, TEXTS["ar"])
    template = lang_map.get(key, TEXTS["ar"].get(key, ""))
    return template.format(**fmt) if fmt else template


def redeem_message(lang: str, ok: bool, msg: str) -> str:
    if lang == "ar":
        return msg
    if ok:
        found = re.search(r"\+(\d+)", msg)
        n = found.group(1) if found else ""
        return f"+{n} points added!" if lang == "en" else f"+{n} points ajoutés !"
    known = {
        "يرجى إرسال كود صالح.": ("Please send a valid code.", "Envoyez un code valide."),
        "الكود غير صحيح أو غير مفعل.": ("Wrong or inactive code.", "Code incorrect ou inactif."),
        "تم استهلاك هذا الكود بالكامل.": ("This code is used up.", "Ce code est épuisé."),
        "لقد استخدمت هذا الكود من قبل.": ("You already used this code.", "Vous avez déjà utilisé ce code."),
    }
    pair = known.get(msg)
    return pair[0 if lang == "en" else 1] if pair else msg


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
    def b(key, data, style="primary", **fmt):
        return colored_btn(tr(lang, key, **fmt), callback_data=data, style=style)

    rows = [
        [b("btn_wizard", "wiz_start", "success")],
        [b("btn_history", "my_orders", "primary"), b("btn_shop", "shop_menu")],
        [b("btn_wheel", "wheel", "danger"), b("btn_daily", "daily_gift", "danger", n=db.DAILY_GIFT_POINTS)],
        [b("btn_wallet", "my_wallet"), b("btn_server", "region_menu")],
        [b("btn_invite", "invite_menu", "success", n=db.REFERRAL_REWARD_POINTS), b("btn_code", "redeem_prompt", "success")],
        [b("btn_top", "top"), b("btn_help", "help_menu"), b("btn_lang", "lang_menu")],
    ]
    if BUY_URL:
        rows.insert(1, [colored_btn(tr(lang, "btn_buy"), url=BUY_URL, style="success")])
    if is_staff(user_id):
        rows.append([
            colored_btn(tr(lang, "btn_staff"), callback_data="owner_menu"),
        ])
    return InlineKeyboardMarkup(rows)


def orders_list_keyboard(user_id: int, lang: str) -> InlineKeyboardMarkup:
    orders = get_user_orders(user_id)
    rows = []
    for item in reversed(orders[-20:]):
        num = item.get("order_num")
        created_cnt = item.get("created", len(item.get("accounts") or []))
        reg = item.get("region", "")
        lbl = f"#{num} ({created_cnt} | {reg})"
        rows.append([colored_btn(lbl, callback_data=f"ord_sel_{num}", style="primary")])
    rows.append([colored_btn(tr(lang, "btn_back"), callback_data="home", style="danger")])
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


def back_keyboard(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[colored_btn(tr(lang, "btn_back"), callback_data="home")]])


def shop_keyboard(user_id: int) -> InlineKeyboardMarkup:
    lang = db.get_user_language(user_id)
    max_can_buy = min(db.MAX_BATCH_ACCOUNTS, db.get_points(user_id) // db.POINTS_PER_ACCOUNT)
    packs = [
        colored_btn(tr(lang, "btn_pack", n=n, cost=n * db.POINTS_PER_ACCOUNT), callback_data=f"buy_{n}")
        for n in (1, 5, 10, 25, 50)
    ]
    packs.append(colored_btn(tr(lang, "btn_max", n=max_can_buy), callback_data="buy_max"))
    rows = [packs[i:i + 2] for i in range(0, len(packs), 2)]
    rows.append([colored_btn(tr(lang, "btn_back"), callback_data="home")])
    return InlineKeyboardMarkup(rows)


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
            colored_btn("🎟️ إنشاء كود", callback_data="owner_make_code"),
            colored_btn("➕ شحن نقاط", callback_data="owner_add_pts"),
        ],
        [
            colored_btn("📢 إضافة قناة", callback_data="owner_add_ch"),
            colored_btn("🗑️ حذف قناة", callback_data="owner_del_ch"),
        ],
        [
            colored_btn("🚫 حظر مستخدم", callback_data="owner_ban_user"),
            colored_btn("✅ فك الحظر", callback_data="owner_unban_user"),
        ],
    ]
    if is_owner(user_id):
        rows.append([
            colored_btn("👮 إضافة مشرف", callback_data="owner_add_admin"),
            colored_btn("➖ إزالة مشرف", callback_data="owner_del_admin"),
        ])
    rows.append([
        colored_btn("📊 الإحصائيات", callback_data="owner_stats"),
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
    total = db.generated_count(user_id)
    return tr(
        lang,
        "home",
        store=html.escape(STORE_NAME),
        rank=rank_line(total),
        total=total,
        streak=db.daily_streak(user_id),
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


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not await enforce_access_and_referral(update, context):
        return
    context.user_data.pop("awaiting", None)
    context.user_data.pop("wiz", None)
    lang = db.get_user_language(update.effective_user.id)
    await safe_reply_html(update, tr(lang, "help"), reply_markup=back_keyboard(lang))


async def setup_commands(app):
    try:
        await app.bot.set_my_commands(
            [BotCommand("start", "الرئيسية"), BotCommand("help", "طريقة الاستخدام")],
            scope=BotCommandScopeAllPrivateChats(),
        )
    except TelegramError:
        logging.warning("Could not set bot commands.")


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


def _format_accounts_content(accounts: list[dict], mode: str) -> str:
    lines = []
    for idx, acc in enumerate(accounts, 1):
        uid_val = acc.get("uid") or acc.get("id") or ""
        pwd_val = acc.get("password") or ""
        name_val = acc.get("name") or ""
        reg_val = acc.get("region") or ""
        if mode == "id_pass":
            lines.append(f"{uid_val}:{pwd_val}")
        else:
            lines.append(f"{idx}. Name: {name_val} | UID: {uid_val} | Password: {pwd_val} | Region: {reg_val}")
    return "\n".join(lines)


def _format_keyboard(token_key: str, lang: str) -> InlineKeyboardMarkup:
    if lang == "en":
        b1 = "🔑 id:pass only"
        b2 = "📄 Full details"
    elif lang == "fr":
        b1 = "🔑 id:pass uniquement"
        b2 = "📄 Détails complets"
    else:
        b1 = "🔑 id:pass فقط"
        b2 = "📄 كل شيء معاً (الاسم + UID + الباسورد + السيرفر)"
    return InlineKeyboardMarkup([
        [colored_btn(b1, callback_data=f"fmt_idpass_{token_key}", style="success")],
        [colored_btn(b2, callback_data=f"fmt_full_{token_key}", style="primary")],
    ])


async def _send_accounts_file_for_item(context: ContextTypes.DEFAULT_TYPE, query, uid: int, lang: str, item: dict, is_idpass: bool):
    accs = item.get("accounts") or []
    if not accs:
        await safe_edit_html(query, "⚠️ لا توجد حسابات جاهزة للإرسال.", reply_markup=main_keyboard(uid))
        return
    pfx = item.get("prefix") or "RA7"
    reg_val = item.get("region") or "ME"
    ord_num = item.get("order_num")
    mode = "id_pass" if is_idpass else "full"
    content_str = _format_accounts_content(accs, mode)
    bio = io.BytesIO(content_str.encode("utf-8"))
    suffix_lbl = "id_pass" if is_idpass else "full"
    num_part = f"_order{ord_num}" if ord_num else ""
    bio.name = f"{pfx}_{reg_val}{num_part}_{len(accs)}_{suffix_lbl}.txt"
    lines = content_str.splitlines()
    preview_lines = lines[:15]
    preview_text = tr(lang, "accounts_title") + "\n\n<code>" + "\n".join(html.escape(x) for x in preview_lines) + "</code>"
    if len(lines) > 15:
        preview_text += "\n\n" + tr(lang, "more_in_file", n=len(lines))
    await safe_edit_html(query, f"✅ تم إرسال <b>{len(accs)}</b> حساب بنجاح.", reply_markup=main_keyboard(uid))
    bio.seek(0)
    try:
        await context.bot.send_document(
            chat_id=uid,
            document=bio,
            caption=preview_text if len(preview_text) <= 1024 else f"📋 {len(accs)}",
            parse_mode="HTML",
        )
    except BadRequest:
        bio.seek(0)
        await context.bot.send_document(chat_id=uid, document=bio, caption=f"📋 {len(accs)}")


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
        await safe_edit_html(status_msg, tr(db.get_user_language(uid), "bad_range", max=db.MAX_BATCH_ACCOUNTS), reply_markup=shop_keyboard(uid))
        return

    total_cost = count * db.POINTS_PER_ACCOUNT
    ok, rem_after_charge = db.charge_points(uid, total_cost, f"order:{count}x{prefix}@{region}")
    if not ok:
        await safe_edit_html(
            status_msg,
            tr(db.get_user_language(uid), "no_points", cost=total_cost, pts=rem_after_charge),
            reply_markup=shop_keyboard(uid),
        )
        return

    lang = db.get_user_language(uid)
    await safe_edit_html(status_msg, tr(lang, "working", count=count, prefix=prefix, region=region))

    loop = asyncio.get_running_loop()
    done_event = asyncio.Event()
    holder = {"res": []}

    def _run_batch():
        try:
            holder["res"] = _generate_resilient_batch(count=count, region=region, prefix=prefix)
        except Exception:
            logging.exception("Batch generation failed")
            holder["res"] = []
        finally:
            loop.call_soon_threadsafe(done_event.set)

    fut = loop.run_in_executor(None, _run_batch)
    start_ts = time.monotonic()
    last_ui_ts = start_ts
    max_wait_sec = 45.0

    while not done_event.is_set():
        elapsed = time.monotonic() - start_ts
        if elapsed >= max_wait_sec:
            logging.warning("Batch generation timed out after %.1fs", elapsed)
            break
        try:
            await asyncio.wait_for(done_event.wait(), timeout=min(5.0, max_wait_sec - elapsed))
            break
        except asyncio.TimeoutError:
            now_ts = time.monotonic()
            if now_ts - last_ui_ts >= 5.0 and not done_event.is_set():
                last_ui_ts = now_ts
                await safe_edit_html(
                    status_msg,
                    f"{tr(lang, 'working', count=count, prefix=prefix, region=region)}\n⏱️ <code>{int(now_ts - start_ts)}s</code>",
                )

    generated = holder.get("res") or []

    success_count = len(generated)
    failed_count = max(0, count - success_count)
    refund_amount = failed_count * db.POINTS_PER_ACCOUNT
    final_pts = db.refund_points(uid, refund_amount, f"refund_failed:{failed_count}") if refund_amount > 0 else db.get_points(uid)

    summary = tr(
        lang, "summary",
        ok=success_count, count=count, region=region, prefix=prefix,
        refund=refund_amount, pts=final_pts,
    )
    await safe_edit_html(status_msg, summary, reply_markup=main_keyboard(uid))

    if generated:
        ord_num = record_user_order(uid, prefix, region, count, refund_amount, generated)
        pending_map = context.bot_data.setdefault("pending_deliveries", {})
        if len(pending_map) > 500:
            for old_k in list(pending_map.keys())[:100]:
                pending_map.pop(old_k, None)

        delivery_key = f"{uid}_{int(time.time() * 1000)}"
        payload_item = {
            "user_id": uid,
            "order_num": ord_num,
            "prefix": prefix,
            "region": region,
            "requested": count,
            "refund": refund_amount,
            "accounts": generated,
        }
        pending_map[delivery_key] = payload_item
        pending_map[f"last_{uid}"] = payload_item

        if lang == "en":
            ask_fmt = (
                f"📦 Batch #{ord_num} ready: <b>{success_count}</b> / <b>{count}</b> accounts"
                + (f" (refunded <b>{refund_amount}</b> pts for {failed_count} unfulfilled).\n" if failed_count > 0 else ".\n")
                + "How would you like to receive them?"
            )
        elif lang == "fr":
            ask_fmt = (
                f"📦 Lot #{ord_num} prêt : <b>{success_count}</b> / <b>{count}</b> comptes"
                + (f" (<b>{refund_amount}</b> pts remboursés pour {failed_count} non créés).\n" if failed_count > 0 else ".\n")
                + "Comment souhaitez-vous les recevoir ?"
            )
        else:
            ask_fmt = (
                f"📦 العملية #{ord_num} جاهزة: <b>{success_count}</b> من أصل <b>{count}</b> حساب"
                + (f" (تم إرجاع <b>{refund_amount}</b> نقطة عن {failed_count} حساب غير مولّد).\n" if failed_count > 0 else ".\n")
                + "اختر كيف تريد استلام الحسابات:"
            )

        await context.bot.send_message(
            chat_id=uid,
            text=ask_fmt,
            parse_mode="HTML",
            reply_markup=_format_keyboard(delivery_key, lang),
        )


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query:
        return
    data = query.data or ""
    user = query.from_user
    uid = user.id

    chat = update.effective_chat
    if not chat or chat.type != ChatType.PRIVATE:
        try:
            await query.answer(tr(db.get_user_language(uid), "private_only"), show_alert=True)
        except TelegramError:
            pass
        return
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

    if data == "my_orders":
        orders = get_user_orders(uid)
        if not orders:
            txt = "📂 لا توجد عمليات سابقة لك بعد." if lang == "ar" else ("📂 No previous batches found." if lang == "en" else "📂 Aucun lot précédent.")
            await safe_edit_html(query, txt, reply_markup=back_keyboard(lang))
            return
        header = "📂 <b>عملياتك السابقة — اختر رقم العملية:</b>" if lang == "ar" else "📂 <b>Your previous batches — choose one:</b>"
        await safe_edit_html(query, header, reply_markup=orders_list_keyboard(uid, lang))
        return

    if data.startswith("ord_sel_"):
        try:
            ord_num = int(data.replace("ord_sel_", "", 1))
        except ValueError:
            return
        orders = get_user_orders(uid)
        chosen_ord = next((o for o in orders if int(o.get("order_num", 0)) == ord_num), None)
        if not chosen_ord:
            await safe_edit_html(query, "⚠️ العملية غير موجودة.", reply_markup=back_keyboard(lang))
            return
        pending_map = context.bot_data.setdefault("pending_deliveries", {})
        hist_key = f"hist_{uid}_{ord_num}_{int(time.time() * 1000)}"
        pending_map[hist_key] = {
            "user_id": uid,
            "order_num": chosen_ord.get("order_num"),
            "prefix": chosen_ord.get("prefix") or "RA7",
            "region": chosen_ord.get("region") or "ME",
            "accounts": chosen_ord.get("accounts") or [],
        }
        created_cnt = chosen_ord.get("created", len(chosen_ord.get("accounts") or []))
        req_cnt = chosen_ord.get("requested", created_cnt)
        ref_cnt = chosen_ord.get("refund", 0)
        info_txt = (
            f"📦 <b>العملية #{ord_num}</b>\n"
            f"• المنشأ: <b>{created_cnt}</b> من <b>{req_cnt}</b>\n"
            f"• السيرفر: <code>{chosen_ord.get('region', '')}</code> | الاسم: <code>{chosen_ord.get('prefix', '')}</code>\n"
            f"• النقاط المرتجعة: <b>{ref_cnt}</b>\n\n"
            "اختر صيغة الملف:"
        )
        await safe_edit_html(query, info_txt, reply_markup=_format_keyboard(hist_key, lang))
        return

    if data.startswith("fmt_idpass_") or data.startswith("fmt_full_"):
        is_idpass = data.startswith("fmt_idpass_")
        d_key = data.replace("fmt_idpass_", "", 1) if is_idpass else data.replace("fmt_full_", "", 1)
        pending_map = context.bot_data.setdefault("pending_deliveries", {})
        item = pending_map.get(d_key) or pending_map.get(f"last_{uid}")
        if not item or int(item.get("user_id", 0)) != uid:
            await safe_edit_html(query, "⚠️ انتهت صلاحية هذا الاختيار أو تم إرساله مسبقاً.", reply_markup=main_keyboard(uid))
            return
        await _send_accounts_file_for_item(context, query, uid, lang, item, is_idpass)
        return

    if data == "home":
        context.user_data.pop("awaiting", None)
        context.user_data.pop("wiz", None)
        await safe_edit_html(
            query,
            await render_home_text(uid, user.full_name or ""),
            reply_markup=main_keyboard(uid),
        )
        return

    if data == "help_menu":
        await safe_edit_html(query, tr(lang, "help"), reply_markup=back_keyboard(lang))
        return

    if data == "wiz_start":
        context.user_data["wiz"] = {}
        context.user_data["awaiting"] = "wiz_name"
        saved = db.ensure_user(uid)["custom_prefix"]
        await safe_edit_html(
            query,
            tr(lang, "step1_ask_name"),
            reply_markup=InlineKeyboardMarkup([
                [colored_btn(tr(lang, "btn_keep_name", prefix=saved), callback_data="wiz_keep")],
                [colored_btn(tr(lang, "btn_back"), callback_data="home")],
            ]),
        )
        return

    if data == "wiz_keep":
        saved = db.ensure_user(uid)["custom_prefix"]
        context.user_data["wiz"] = {"prefix": saved}
        context.user_data["awaiting"] = "wiz_count_text"
        await safe_edit_html(
            query,
            tr(lang, "step2_ask_count", prefix=saved, max=db.MAX_BATCH_ACCOUNTS),
            reply_markup=wizard_count_keyboard(uid),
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
        if "count" not in wiz:
            await safe_edit_html(query, await render_home_text(uid, user.full_name or ""), reply_markup=main_keyboard(uid))
            return
        count_val = int(wiz["count"])
        context.user_data.pop("wiz", None)
        context.user_data.pop("awaiting", None)
        asyncio.create_task(
            execute_order(
                update,
                context,
                count_val,
                query,
                prefix_override=prefix_val,
                region_override=srv,
            )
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
            bonus = db.award_streak_bonus(uid)
            text = tr(lang, "daily_ok", gift=db.DAILY_GIFT_POINTS + bonus, pts=new_pts + bonus)
        else:
            text = tr(lang, "daily_wait", rem=info)
        text += "\n\n" + tr(
            lang, "streak_info",
            streak=db.daily_streak(uid), bonus=db.STREAK_BONUS_POINTS, every=db.STREAK_BONUS_EVERY,
        )
        await safe_edit_html(query, text, reply_markup=main_keyboard(uid))
        return

    if data == "wheel":
        ok, result, pts = db.spin_wheel(uid)
        if not ok:
            await safe_edit_html(query, tr(lang, "wheel_wait", rem=result), reply_markup=back_keyboard(lang))
            return
        faces = ["0️⃣", "1️⃣", "2️⃣", "3️⃣", "5️⃣", "🔟"]
        for step in range(4):
            strip = "  ".join(faces[(step + i) % len(faces)] for i in range(3))
            await safe_edit_html(query, tr(lang, "wheel_spin", strip=f"▶️  {strip}  ◀️"))
            await asyncio.sleep(0.6)
        key = "wheel_win" if result else "wheel_lose"
        await safe_edit_html(query, tr(lang, key, prize=result, pts=pts), reply_markup=back_keyboard(lang))
        return

    if data == "top":
        medals = ["🥇", "🥈", "🥉"]
        rows = []
        for i, (name, total) in enumerate(db.top_creators()):
            short = (name or "User")[:3] + "***"
            rows.append(f"{medals[i] if i < 3 else f'{i + 1}.'} {html.escape(short)} — <b>{total}</b>")
        text = tr(lang, "top", rows="\n".join(rows) or tr(lang, "top_empty"))
        await safe_edit_html(query, text, reply_markup=back_keyboard(lang))
        return

    if data == "lang_menu":
        await safe_edit_html(query, tr(lang, "choose_lang"), reply_markup=language_keyboard())
        return

    if data == "my_wallet":
        pts = db.get_points(uid)
        await safe_edit_html(
            query,
            tr(lang, "wallet", pts=pts, can_buy=pts // db.POINTS_PER_ACCOUNT, uid=uid),
            reply_markup=main_keyboard(uid),
        )
        return

    if data == "shop_menu":
        pts = db.get_points(uid)
        u = db.ensure_user(uid)
        await safe_edit_html(
            query,
            tr(lang, "shop", pts=pts, region=u["region"], prefix=u["custom_prefix"]),
            reply_markup=shop_keyboard(uid),
        )
        return

    if data.startswith("buy_"):
        part = data.replace("buy_", "", 1)
        if part == "max":
            qty = min(db.MAX_BATCH_ACCOUNTS, db.get_points(uid) // db.POINTS_PER_ACCOUNT)
            if qty <= 0:
                await safe_edit_html(query, tr(lang, "no_points", cost=db.POINTS_PER_ACCOUNT, pts=db.get_points(uid)), reply_markup=shop_keyboard(uid))
                return
        else:
            qty = int(part)
        asyncio.create_task(execute_order(update, context, qty, query))
        return

    if data == "region_menu":
        await safe_edit_html(query, tr(lang, "region_menu"), reply_markup=region_keyboard(uid))
        return

    if data.startswith("reg_"):
        reg = data.replace("reg_", "", 1)
        saved_reg = db.set_user_region(uid, reg)
        await safe_edit_html(
            query,
            tr(lang, "region_saved", region=saved_reg),
            reply_markup=main_keyboard(uid),
        )
        return

    if data == "redeem_prompt":
        context.user_data["awaiting"] = "redeem_code"
        await safe_edit_html(
            query,
            tr(lang, "ask_code"),
            reply_markup=InlineKeyboardMarkup([[colored_btn(tr(lang, "btn_back"), callback_data="home")]]),
        )
        return

    if data == "owner_menu":
        if not is_staff(uid):
            return
        context.user_data.pop("awaiting", None)
        await safe_edit_html(query, "👑 <b>لوحة الإدارة</b>\n\nاختر العملية:", reply_markup=owner_keyboard(uid))
        return

    if data == "owner_make_code":
        if not is_staff(uid):
            return
        context.user_data["awaiting"] = "owner_make_code"
        await safe_edit_html(
            query,
            "🎟️ <b>إنشاء كود</b>\n\nأرسل: عدد النقاط ثم عدد الأشخاص\nمثال: <code>20 5</code>\n(يمكنك إضافة اسم للكود: <code>20 5 GIFT</code>)",
            reply_markup=InlineKeyboardMarkup([[colored_btn("🔙", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_add_pts":
        if not is_staff(uid):
            return
        context.user_data["awaiting"] = "owner_add_pts"
        await safe_edit_html(
            query,
            "➕ <b>شحن نقاط</b>\n\nأرسل: ID المستخدم ثم عدد النقاط\nمثال: <code>123456789 40</code>",
            reply_markup=InlineKeyboardMarkup([[colored_btn("🔙", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_add_ch":
        if not is_staff(uid):
            return
        context.user_data["awaiting"] = "owner_add_ch"
        await safe_edit_html(
            query,
            "📢 <b>إضافة قناة إجبارية</b>\n\nأرسل معرف القناة أو رابطها أو رقمها:\n<code>@channel</code>\n<code>https://t.me/channel</code>\n<code>-100...</code>",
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
            f"🗑️ <b>حذف قناة</b>\n\nأرسل معرف القناة التي تريد حذفها.\n\nالقنوات الحالية:\n{ch_list}",
            reply_markup=InlineKeyboardMarkup([[colored_btn("🔙", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_ban_user":
        if not is_staff(uid):
            return
        context.user_data["awaiting"] = "owner_ban_user"
        await safe_edit_html(
            query,
            "🚫 <b>حظر مستخدم</b>\n\nأرسل ID المستخدم.",
            reply_markup=InlineKeyboardMarkup([[colored_btn("🔙", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_unban_user":
        if not is_staff(uid):
            return
        context.user_data["awaiting"] = "owner_unban_user"
        await safe_edit_html(
            query,
            "✅ <b>فك الحظر</b>\n\nأرسل ID المستخدم.",
            reply_markup=InlineKeyboardMarkup([[colored_btn("🔙", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_add_admin":
        if not is_owner(uid):
            return
        context.user_data["awaiting"] = "owner_add_admin"
        await safe_edit_html(
            query,
            "👮 <b>إضافة مشرف</b>\n\nأرسل ID المستخدم.",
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
            f"➖ <b>إزالة مشرف</b>\n\nأرسل ID المشرف.\n\nالمشرفون:\n{adm_txt}",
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
            "📊 <b>الإحصائيات</b>\n\n"
            f"👥 المستخدمون: <b>{st['users']}</b>\n"
            f"💎 مجموع النقاط: <b>{st['total_points']}</b>\n"
            f"🎟️ الأكواد المفعلة: <b>{st['active_codes']}</b>\n"
            f"🚫 المحظورون: <b>{st['banned']}</b>\n"
            f"📢 القنوات: <b>{st['channels']}</b>\n"
            f"👮 المشرفون: <b>{st['admins']}</b>\n\n"
            f"<b>قائمة المشرفين:</b> {adm_txt}\n"
            f"<b>قائمة القنوات:</b>\n{chs_txt}",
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
        cleaned_txt = "".join(
            ch for ch in txt
            if ch.isprintable() and ord(ch) not in (0x200B, 0x200C, 0x200D, 0xFEFF)
        ).strip()
        if not cleaned_txt or len(cleaned_txt) > 20 or not any(ch.isalnum() for ch in cleaned_txt):
            await safe_reply_html(update, tr(lang, "bad_name"), reply_markup=back_keyboard(lang))
            return
        txt = cleaned_txt
        db.set_user_prefix(uid, txt)
        chosen_prefix = txt
        context.user_data["wiz"] = {"prefix": chosen_prefix}
        context.user_data["awaiting"] = "wiz_count_text"
        await safe_reply_html(
            update,
            tr(lang, "step2_ask_count", prefix=chosen_prefix, max=db.MAX_BATCH_ACCOUNTS),
            reply_markup=wizard_count_keyboard(uid),
        )
        return

    if awaiting == "wiz_count_text":
        if not txt.isdecimal() or not 1 <= int(txt) <= db.MAX_BATCH_ACCOUNTS:
            await safe_reply_html(
                update,
                tr(lang, "bad_count", max=db.MAX_BATCH_ACCOUNTS),
                reply_markup=wizard_count_keyboard(uid),
            )
            return
        count = int(txt)
        wiz = context.user_data.get("wiz", {})
        wiz["count"] = count
        context.user_data["wiz"] = wiz
        context.user_data.pop("awaiting", None)
        await safe_reply_html(
            update,
            tr(lang, "step3_ask_server", count=count, cost=count * db.POINTS_PER_ACCOUNT),
            reply_markup=wizard_server_keyboard(uid),
        )
        return

    if awaiting == "redeem_code":
        context.user_data.pop("awaiting", None)
        ok, msg, new_pts = db.redeem_point_code(uid, txt)
        icon = "✅" if ok else "❌"
        await safe_reply_html(update, f"{icon} {redeem_message(lang, ok, msg)}" + (f"\n💎 <b>{new_pts}</b>" if ok else ""), reply_markup=main_keyboard(uid))
        return

    if awaiting == "owner_make_code" and is_staff(uid):
        context.user_data.pop("awaiting", None)
        parts = txt.split()
        if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
            await safe_reply_html(update, "❌ صيغة خاطئة. مثال: <code>20 5</code>", reply_markup=owner_keyboard(uid))
            return
        pts = int(parts[0])
        uses = int(parts[1])
        custom_code = parts[2] if len(parts) >= 3 else ""
        ok, res_code = db.create_point_code(pts, uses, uid, custom_code)
        if ok:
            await safe_reply_html(
                update,
                f"✅ <b>تم إنشاء الكود</b>\n\n🎟️ <code>{res_code}</code>\n💎 النقاط: <b>{pts}</b>\n👥 عدد الأشخاص: <b>{uses}</b>",
                reply_markup=owner_keyboard(uid),
            )
        else:
            await safe_reply_html(update, f"❌ {res_code}", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_add_pts" and is_staff(uid):
        context.user_data.pop("awaiting", None)
        parts = txt.split()
        if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
            await safe_reply_html(update, "❌ صيغة خاطئة. مثال: <code>123456789 40</code>", reply_markup=owner_keyboard(uid))
            return
        target_id = int(parts[0])
        add_amt = int(parts[1])
        ok, total_user_pts = db.add_points_by_id(target_id, add_amt, f"staff:{uid}")
        if ok:
            await safe_reply_html(
                update,
                f"✅ تمت إضافة <b>{add_amt}</b> نقطة إلى <code>{target_id}</code>\nرصيده الآن: <b>{total_user_pts}</b>",
                reply_markup=owner_keyboard(uid),
            )
        else:
            await safe_reply_html(update, "❌ لم تتم الإضافة. العدد يجب أن يكون أكبر من صفر.", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_add_ch" and is_staff(uid):
        context.user_data.pop("awaiting", None)
        ok, val = db.add_required_channel(txt)
        if ok:
            await safe_reply_html(update, f"✅ تمت إضافة القناة: <code>{val}</code>", reply_markup=owner_keyboard(uid))
        else:
            await safe_reply_html(update, "❌ هذه القناة مضافة مسبقاً." if val == "exists" else "❌ معرف القناة غير صالح.", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_del_ch" and is_staff(uid):
        context.user_data.pop("awaiting", None)
        ok = db.remove_required_channel(txt)
        await safe_reply_html(update, "✅ تم حذف القناة." if ok else "❌ القناة غير موجودة.", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_ban_user" and is_staff(uid):
        context.user_data.pop("awaiting", None)
        if not txt.isdigit():
            await safe_reply_html(update, "❌ أرسل ID صحيحاً (أرقام فقط).", reply_markup=owner_keyboard(uid))
            return
        target_id = int(txt)
        if is_protected_staff(target_id):
            await safe_reply_html(update, "⚠️ لا يمكن حظر المالك أو المشرفين.", reply_markup=owner_keyboard(uid))
            return
        db.set_user_ban(target_id, True)
        await safe_reply_html(update, f"🚫 تم حظر <code>{target_id}</code>", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_unban_user" and is_staff(uid):
        context.user_data.pop("awaiting", None)
        if not txt.isdigit():
            await safe_reply_html(update, "❌ أرسل ID صحيحاً (أرقام فقط).", reply_markup=owner_keyboard(uid))
            return
        target_id = int(txt)
        db.set_user_ban(target_id, False)
        await safe_reply_html(update, f"✅ تم فك الحظر عن <code>{target_id}</code>", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_add_admin" and is_owner(uid):
        context.user_data.pop("awaiting", None)
        if not txt.isdigit():
            await safe_reply_html(update, "❌ أرسل ID صحيحاً (أرقام فقط).", reply_markup=owner_keyboard(uid))
            return
        target_id = int(txt)
        if is_owner(target_id):
            await safe_reply_html(update, "⚠️ هذا هو المالك نفسه.", reply_markup=owner_keyboard(uid))
            return
        db.add_admin(target_id, uid)
        await safe_reply_html(update, f"👮 تمت إضافة المشرف <code>{target_id}</code>", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_del_admin" and is_owner(uid):
        context.user_data.pop("awaiting", None)
        if not txt.isdigit():
            await safe_reply_html(update, "❌ أرسل ID صحيحاً (أرقام فقط).", reply_markup=owner_keyboard(uid))
            return
        target_id = int(txt)
        ok = db.remove_admin(target_id)
        await safe_reply_html(update, "✅ تمت إزالة المشرف." if ok else "❌ هذا المستخدم ليس مشرفاً.", reply_markup=owner_keyboard(uid))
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
    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).concurrent_updates(True).post_init(setup_commands).build()
    app.add_handler(CommandHandler("start", cmd_start, filters=filters.ChatType.PRIVATE))
    app.add_handler(CommandHandler("help", cmd_help, filters=filters.ChatType.PRIVATE))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.TEXT & ~filters.COMMAND, on_text))
    app.add_error_handler(on_error)
    print("🚀 بوت المتجر وتوليد الحسابات يعمل الآن...")
    app.run_polling(drop_pending_updates=True)
