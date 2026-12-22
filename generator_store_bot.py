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
        "ØªØ¹Ø°Ø± Ø§ÙØ¹Ø«ÙØ± Ø¹ÙÙ ÙÙÙ guest_generator.py ÙÙ ÙÙØ³ Ø§ÙÙØ¬ÙØ¯. "
        "ØªØ£ÙØ¯ ÙÙ ÙØ¬ÙØ¯Ù Ø¨Ø¬Ø§ÙØ¨ generator_store_bot.py."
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

RANKS = [(0, "ð¥ Bronze"), (50, "ð¥ Silver"), (250, "ð¥ Gold"), (1000, "ð Diamond")]


def is_owner(user_id: int) -> bool:
    return OWNER_ID != 0 and int(user_id) == OWNER_ID


def is_staff(user_id: int) -> bool:
    return is_owner(user_id) or db.is_admin(user_id)


def is_protected_staff(user_id: int) -> bool:
    return is_owner(user_id) or db.is_admin(user_id)


def colored_btn(text: str, callback_data: str = None, url: str = None, style: str = "primary") -> InlineKeyboardButton:
    # Ø§ÙØ£ÙÙØ§Ù: primary Ø£Ø²Ø±ÙØ success Ø£Ø®Ø¶Ø±Ø danger Ø£Ø­ÙØ±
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
        return f"{badge}  â°â°â°â°â°"
    high = RANKS[idx + 1][0]
    filled = (total - low) * 5 // (high - low)
    return f"{badge}  {'â°' * filled}{'â±' * (5 - filled)}  {total}/{high}"


TEXTS = {
    "ar": {
        "btn_wheel": "ð¡ Ø¹Ø¬ÙØ© Ø§ÙØ­Ø¸",
        "btn_top": "ð Ø§ÙÙØªØµØ¯Ø±ÙÙ",
        "btn_buy": "ð³ Ø´Ø±Ø§Ø¡ ÙÙØ§Ø·",
        "btn_lang": "ð Ø§ÙÙØºØ©",
        "btn_history": "ð Ø­Ø³Ø§Ø¨Ø§ØªÙ Ø§ÙØ³Ø§Ø¨ÙØ©",
        "wheel_spin": "ð¡ <b>Ø§ÙØ¹Ø¬ÙØ© ØªØ¯ÙØ±...</b>\n\n{strip}",
        "wheel_win": "ð <b>ÙØ¨Ø±ÙÙ! Ø±Ø¨Ø­Øª {prize} ÙÙØ·Ø©</b>\n\nð Ø±ØµÙØ¯Ù: <b>{pts}</b>\nâ° ÙÙØ© Ø¬Ø¯ÙØ¯Ø© Ø¨Ø¹Ø¯ 24 Ø³Ø§Ø¹Ø©.",
        "wheel_lose": "ð <b>ÙÙ ØªØ±Ø¨Ø­ ÙØ°Ù Ø§ÙÙØ±Ø©</b>\n\nð Ø±ØµÙØ¯Ù: <b>{pts}</b>\nâ° Ø¬Ø±Ø¨ ÙØ±Ø© Ø£Ø®Ø±Ù Ø¨Ø¹Ø¯ 24 Ø³Ø§Ø¹Ø©.",
        "wheel_wait": "â³ Ø§Ø³ØªØ®Ø¯ÙØª ÙÙØ© Ø§ÙÙÙÙ.\nØ§Ø±Ø¬Ø¹ Ø¨Ø¹Ø¯: <b>{rem}</b>",
        "streak_info": "ð¥ Ø£ÙØ§Ù ÙØªØªØ§ÙÙØ©: <b>{streak}</b>\nð ÙÙØ§ÙØ£Ø© Ø¥Ø¶Ø§ÙÙØ© <b>{bonus}</b> ÙÙØ§Ø· ÙÙ {every} Ø£ÙØ§Ù.",
        "top": "ð <b>Ø£ÙØ«Ø± Ø§ÙÙØ³ØªØ®Ø¯ÙÙÙ Ø¥ÙØ´Ø§Ø¡Ù</b>\n\n{rows}",
        "top_empty": "ÙØ§ ØªÙØ¬Ø¯ ÙØªØ§Ø¦Ø¬ Ø¨Ø¹Ø¯. ÙÙ Ø£ÙÙ Ø§ÙÙØªØµØ¯Ø±ÙÙ!",
        "banned": "ð« ØªÙ Ø­Ø¸Ø±Ù ÙÙ Ø§Ø³ØªØ®Ø¯Ø§Ù ÙØ°Ø§ Ø§ÙØ¨ÙØª.",
        "private_only": "Ø§Ø³ØªØ®Ø¯Ù Ø§ÙØ¨ÙØª ÙÙ Ø§ÙÙØ­Ø§Ø¯Ø«Ø© Ø§ÙØ®Ø§ØµØ© ÙÙØ·.",
        "choose_lang": "ð <b>Ø§Ø®ØªØ± ÙØºØªÙ:</b>",
        "home": "â¨ <b>{store}</b> â¨\nââââââââââââ\n{rank}\n\nð Ø§ÙØ±ØµÙØ¯: <b>{pts}</b> ÙÙØ·Ø©\nð¦ ÙÙÙÙ ÙÙ: <b>{can_buy}</b> Ø­Ø³Ø§Ø¨\nð Ø£ÙØ´Ø£Øª: <b>{total}</b> Ø­Ø³Ø§Ø¨\nð¥ Ø£ÙØ§ÙÙ Ø§ÙÙØªØªØ§ÙÙØ©: <b>{streak}</b>\nââââââââââââ\nð·ï¸ <code>{prefix}</code>  â¢  ð <code>{region}</code>  â¢  ð° {price} ÙÙØ·Ø©/Ø­Ø³Ø§Ø¨",
        "btn_wizard": "â¡ Ø¥ÙØ´Ø§Ø¡ Ø­Ø³Ø§Ø¨Ø§Øª",
        "btn_server": "ð ØªØºÙÙØ± Ø§ÙØ³ÙØ±ÙØ±",
        "btn_shop": "ð Ø´Ø±Ø§Ø¡ Ø³Ø±ÙØ¹",
        "btn_invite": "ð Ø¯Ø¹ÙØ© ØµØ¯ÙÙ (+{n})",
        "btn_daily": "âï¸ ÙØ¯ÙØ© ÙÙÙÙØ© (+{n})",
        "btn_code": "ðï¸ Ø¥Ø¯Ø®Ø§Ù ÙÙØ¯",
        "btn_wallet": "ð Ø±ØµÙØ¯Ù",
        "btn_help": "â Ø·Ø±ÙÙØ© Ø§ÙØ§Ø³ØªØ®Ø¯Ø§Ù",
        "btn_staff": "ð ÙÙØ­Ø© Ø§ÙØ¥Ø¯Ø§Ø±Ø©",
        "btn_back": "ð Ø§ÙØ±Ø¦ÙØ³ÙØ©",
        "btn_keep_name": "â Ø§Ø³ØªØ®Ø¯Ù Ø§ÙØ§Ø³Ù: {prefix}",
        "help": (
            "â <b>Ø·Ø±ÙÙØ© Ø§ÙØ§Ø³ØªØ®Ø¯Ø§Ù</b>\n\n"
            "1ï¸â£ Ø§Ø¶ØºØ· Â«Ø¥ÙØ´Ø§Ø¡ Ø­Ø³Ø§Ø¨Ø§ØªÂ».\n"
            "2ï¸â£ Ø§ÙØªØ¨ Ø§ÙØ§Ø³ÙØ Ø«Ù Ø§Ø®ØªØ± Ø§ÙØ¹Ø¯Ø¯.\n"
            "3ï¸â£ Ø§Ø®ØªØ± Ø§ÙØ³ÙØ±ÙØ±Ø ÙÙØ¨Ø¯Ø£ Ø§ÙØ¥ÙØ´Ø§Ø¡ ÙÙØ¸ÙØ± ÙÙ Ø²Ø± Ø§Ø®ØªÙØ§Ø± Ø§ÙØµÙØºØ© ÙØ¥Ø±Ø³Ø§Ù Ø§ÙÙÙÙ.\n\n"
            "ð <b>ÙÙØ­ØµÙÙ Ø¹ÙÙ ÙÙØ§Ø·:</b> Ø§ÙÙØ¯ÙØ© Ø§ÙÙÙÙÙØ©Ø Ø¯Ø¹ÙØ© Ø§ÙØ£ØµØ¯ÙØ§Ø¡Ø Ø£Ù Ø¥Ø¯Ø®Ø§Ù ÙÙØ¯.\n"
            "â©ï¸ Ø¥Ø°Ø§ ÙÙ ÙÙÙØ´Ø£ ÙØ§ÙÙ Ø§ÙØ¹Ø¯Ø¯Ø ÙØµÙÙ ÙØ§ ØªÙ Ø¥ÙØ´Ø§Ø¤Ù ÙØªØ±Ø¬Ø¹ ÙÙØ§Ø· Ø§ÙØ¨Ø§ÙÙ Ø¥ÙÙÙ ØªÙÙØ§Ø¦ÙØ§Ù."
        ),
        "step1_ask_name": "ð·ï¸ <b>Ø§ÙØ®Ø·ÙØ© 1 ÙÙ 3: Ø§ÙØ§Ø³Ù</b>\n\nØ§ÙØªØ¨ Ø§Ø³Ù Ø§ÙØ­Ø³Ø§Ø¨Ø§Øª (ÙØ¯Ø¹Ù Ø§ÙØ¹Ø±Ø¨ÙØ©Ø Ø§ÙØ£Ø³ÙØ§Ø¡ Ø§ÙÙØ²Ø®Ø±ÙØ©Ø Ø§ÙØ­Ø±ÙÙ Ø§ÙØ¥ÙØ¬ÙÙØ²ÙØ© ÙØ§ÙØ£Ø±ÙØ§Ù).\nØ£ÙØ«ÙØ©: <code>Ø¹Ø¨Ø¯Ø§ÙØ±Ø­ÙÙ</code> Ø£Ù <code>ðð´7 ðððð</code>",
        "bad_name": "â ï¸ Ø§ÙØ§Ø³Ù ØºÙØ± ØµØ§ÙØ­. Ø£Ø±Ø³Ù Ø§Ø³ÙØ§Ù ÙØ§Ø¶Ø­Ø§Ù ÙØ¯Ø¹Ù Ø§ÙØ¹Ø±Ø¨ÙØ© Ø£Ù Ø§ÙØ²Ø®Ø±ÙØ© Ø£Ù Ø§ÙØ­Ø±ÙÙ ÙØ§ÙØ£Ø±ÙØ§ÙØ ÙØ«Ù <code>Ø¹Ø¨Ø¯Ø§ÙØ±Ø­ÙÙ</code> Ø£Ù <code>ðð´7 ðððð</code>.",
        "step2_ask_count": "â Ø§ÙØ§Ø³Ù: <code>{prefix}</code>\n\nð¢ <b>Ø§ÙØ®Ø·ÙØ© 2 ÙÙ 3: Ø§ÙØ¹Ø¯Ø¯</b>\n\nØ§Ø®ØªØ± ÙÙ Ø§ÙØ£Ø²Ø±Ø§Ø± Ø£Ù Ø§ÙØªØ¨ Ø±ÙÙØ§Ù ÙÙ 1 Ø¥ÙÙ {max}.",
        "bad_count": "â ï¸ Ø§ÙØªØ¨ Ø±ÙÙØ§Ù ÙÙØ· ÙÙ 1 Ø¥ÙÙ {max}.",
        "step3_ask_server": "â Ø§ÙØ¹Ø¯Ø¯: <b>{count}</b>\nð° Ø§ÙØªÙÙÙØ©: <b>{cost}</b> ÙÙØ·Ø©\n\nð <b>Ø§ÙØ®Ø·ÙØ© 3 ÙÙ 3: Ø§Ø®ØªØ± Ø§ÙØ³ÙØ±ÙØ±</b>\n<i>ÙØ¨Ø¯Ø£ Ø§ÙØ¥ÙØ´Ø§Ø¡ ÙÙØ± Ø§Ø®ØªÙØ§Ø±Ù.</i>",
        "shop": "ð <b>Ø´Ø±Ø§Ø¡ Ø³Ø±ÙØ¹</b>\n\nð Ø±ØµÙØ¯Ù: <b>{pts}</b> ÙÙØ·Ø©\nð·ï¸ Ø§ÙØ§Ø³Ù: <code>{prefix}</code>\nð Ø§ÙØ³ÙØ±ÙØ±: <code>{region}</code>\n\nØ§Ø®ØªØ± Ø§ÙØ¹Ø¯Ø¯:",
        "btn_pack": "{n} Ø­Ø³Ø§Ø¨ ({cost} ÙÙØ·Ø©)",
        "btn_max": "Ø£ÙØµÙ Ø¹Ø¯Ø¯ ({n})",
        "bad_range": "â ï¸ Ø§ÙØ¹Ø¯Ø¯ ÙØ¬Ø¨ Ø£Ù ÙÙÙÙ ÙÙ 1 Ø¥ÙÙ {max}.",
        "no_points": "â <b>Ø±ØµÙØ¯Ù ÙØ§ ÙÙÙÙ</b>\n\nØ§ÙÙØ·ÙÙØ¨: <b>{cost}</b> ÙÙØ·Ø©\nØ±ØµÙØ¯Ù: <b>{pts}</b> ÙÙØ·Ø©",
        "working": "â³ <b>Ø¬Ø§Ø±Ù Ø¥ÙØ´Ø§Ø¡ {count} Ø­Ø³Ø§Ø¨...</b>\n\nð·ï¸ <code>{prefix}</code> | ð <code>{region}</code>\nØ§ÙØªØ¸Ø± ÙÙÙÙØ§Ù.",
        "summary": "â <b>Ø§ÙØªÙÙ Ø§ÙØ¥ÙØ´Ø§Ø¡</b>\n\nð¦ ØªÙ Ø¥ÙØ´Ø§Ø¡: <b>{ok}</b> ÙÙ <b>{count}</b>\nð Ø§ÙØ³ÙØ±ÙØ±: <code>{region}</code>\nð·ï¸ Ø§ÙØ§Ø³Ù: <code>{prefix}</code>\nâ©ï¸ Ø§ÙÙÙØ§Ø· Ø§ÙÙØ±ØªØ¬Ø¹Ø©: <b>{refund}</b>\nð Ø±ØµÙØ¯Ù: <b>{pts}</b>",
        "accounts_title": "ð <b>Ø§ÙØ­Ø³Ø§Ø¨Ø§Øª:</b>",
        "more_in_file": "<i>Ø§ÙØ¹Ø¯Ø¯ Ø§ÙÙÙÙ {n}Ø ÙØ§ÙØ¨Ø§ÙÙ Ø¯Ø§Ø®Ù Ø§ÙÙÙÙ.</i>",
        "wallet": "ð <b>Ø±ØµÙØ¯Ù</b>\n\nØ§ÙÙÙØ§Ø·: <b>{pts}</b>\nØªÙÙÙ ÙÙ: <b>{can_buy}</b> Ø­Ø³Ø§Ø¨\nØ±ÙÙÙ (ID): <code>{uid}</code>",
        "region_menu": "ð <b>Ø§Ø®ØªØ± Ø§ÙØ³ÙØ±ÙØ±:</b>",
        "region_saved": "â ØªÙ Ø­ÙØ¸ Ø§ÙØ³ÙØ±ÙØ±: <code>{region}</code>",
        "ask_code": "ðï¸ <b>Ø£Ø±Ø³Ù Ø§ÙÙÙØ¯ Ø§ÙØ¢Ù:</b>",
        "invite_msg": "ð <b>Ø§Ø¯Ø¹Ù Ø£ØµØ¯ÙØ§Ø¡Ù</b>\n\nØªØ­ØµÙ Ø¹ÙÙ <b>{reward}</b> ÙÙØ§Ø· Ø¹Ù ÙÙ ØµØ¯ÙÙ ÙØ¯Ø®Ù ÙÙ Ø±Ø§Ø¨Ø·Ù ÙÙØ´ØªØ±Ù ÙÙ Ø§ÙÙÙÙØ§Øª Ø§ÙÙØ·ÙÙØ¨Ø©.\n\nð Ø±Ø§Ø¨Ø·Ù:\n<code>{link}</code>",
        "daily_ok": "âï¸ Ø­ØµÙØª Ø¹ÙÙ <b>{gift}</b> ÙÙØ·Ø©.\nð Ø±ØµÙØ¯Ù Ø§ÙØ¢Ù: <b>{pts}</b>",
        "daily_wait": "â³ Ø£Ø®Ø°Øª ÙØ¯ÙØ© Ø§ÙÙÙÙ.\nØ§Ø±Ø¬Ø¹ Ø¨Ø¹Ø¯: <b>{rem}</b>",
        "sub_prompt": "ð¢ <b>Ø§Ø´ØªØ±Ù ÙÙ Ø§ÙÙÙÙØ§Øª Ø§ÙØªØ§ÙÙØ©Ø Ø«Ù Ø§Ø¶ØºØ· Â«ØªØ­ÙÙØªÂ»:</b>",
        "sub_btn": "ð¢ Ø§Ø´ØªØ±Ø§Ù ÙÙ Ø§ÙÙÙØ§Ø©",
        "sub_check": "â ØªØ­ÙÙØª ÙÙ Ø§ÙØ§Ø´ØªØ±Ø§Ù",
        "sub_not_yet": "â ÙÙ ØªØ´ØªØ±Ù ÙÙ ÙÙ Ø§ÙÙÙÙØ§Øª Ø¨Ø¹Ø¯.",
        "ref_bonus_owner": "ð Ø§ÙØ¶Ù ØµØ¯ÙÙ Ø¹Ø¨Ø± Ø±Ø§Ø¨Ø·ÙØ ÙØ­ØµÙØª Ø¹ÙÙ <b>{pts}</b> ÙÙØ§Ø·.",
    },
    "en": {
        "btn_wheel": "ð¡ Lucky wheel",
        "btn_top": "ð Leaderboard",
        "btn_buy": "ð³ Buy points",
        "btn_lang": "ð Language",
        "btn_history": "ð My past batches",
        "wheel_spin": "ð¡ <b>Spinning...</b>\n\n{strip}",
        "wheel_win": "ð <b>You won {prize} points!</b>\n\nð Balance: <b>{pts}</b>\nâ° Next spin in 24 hours.",
        "wheel_lose": "ð <b>No prize this time</b>\n\nð Balance: <b>{pts}</b>\nâ° Try again in 24 hours.",
        "wheel_wait": "â³ You already spun today.\nCome back in: <b>{rem}</b>",
        "streak_info": "ð¥ Daily streak: <b>{streak}</b>\nð Extra <b>{bonus}</b> points every {every} days.",
        "top": "ð <b>Top creators</b>\n\n{rows}",
        "top_empty": "No results yet. Be the first!",
        "banned": "ð« You are banned from using this bot.",
        "private_only": "Please use the bot in a private chat.",
        "choose_lang": "ð <b>Choose your language:</b>",
        "home": "â¨ <b>{store}</b> â¨\nââââââââââââ\n{rank}\n\nð Balance: <b>{pts}</b> points\nð¦ Enough for: <b>{can_buy}</b> accounts\nð Created: <b>{total}</b> accounts\nð¥ Daily streak: <b>{streak}</b>\nââââââââââââ\nð·ï¸ <code>{prefix}</code>  â¢  ð <code>{region}</code>  â¢  ð° {price} pts/account",
        "btn_wizard": "â¡ Create accounts",
        "btn_server": "ð Change server",
        "btn_shop": "ð Quick buy",
        "btn_invite": "ð Invite a friend (+{n})",
        "btn_daily": "âï¸ Daily gift (+{n})",
        "btn_code": "ðï¸ Enter code",
        "btn_wallet": "ð My balance",
        "btn_help": "â How to use",
        "btn_staff": "ð Admin panel",
        "btn_back": "ð Home",
        "btn_keep_name": "â Use name: {prefix}",
        "help": (
            "â <b>How to use</b>\n\n"
            "1ï¸â£ Tap âCreate accountsâ.\n"
            "2ï¸â£ Type a name, then pick how many.\n"
            "3ï¸â£ Pick a server. Choose format when done to receive the file.\n\n"
            "ð <b>Get points:</b> daily gift, inviting friends, or a code.\n"
            "â©ï¸ Points for unfulfilled accounts are refunded automatically."
        ),
        "step1_ask_name": "ð·ï¸ <b>Step 1 of 3: Name</b>\n\nType a name (supports Arabic, decorated/stylized names, letters & numbers).\nExamples: <code>Ø¹Ø¨Ø¯Ø§ÙØ±Ø­ÙÙ</code> or <code>ðð´7 ðððð</code>",
        "bad_name": "â ï¸ Invalid name. Use Arabic, decorated/stylized characters, letters, or numbers, e.g. <code>Ø¹Ø¨Ø¯Ø§ÙØ±Ø­ÙÙ</code> or <code>ðð´7 ðððð</code>.",
        "step2_ask_count": "â Name: <code>{prefix}</code>\n\nð¢ <b>Step 2 of 3: How many?</b>\n\nTap a button or type a number from 1 to {max}.",
        "bad_count": "â ï¸ Type a number from 1 to {max}.",
        "step3_ask_server": "â Count: <b>{count}</b>\nð° Cost: <b>{cost}</b> points\n\nð <b>Step 3 of 3: Pick a server</b>\n<i>Creation starts as soon as you choose.</i>",
        "shop": "ð <b>Quick buy</b>\n\nð Balance: <b>{pts}</b> points\nð·ï¸ Name: <code>{prefix}</code>\nð Server: <code>{region}</code>\n\nHow many?",
        "btn_pack": "{n} acc. ({cost} pts)",
        "btn_max": "Max ({n})",
        "bad_range": "â ï¸ The count must be from 1 to {max}.",
        "no_points": "â <b>Not enough points</b>\n\nNeeded: <b>{cost}</b>\nBalance: <b>{pts}</b>",
        "working": "â³ <b>Creating {count} accounts...</b>\n\nð·ï¸ <code>{prefix}</code> | ð <code>{region}</code>\nPlease wait.",
        "summary": "â <b>Done</b>\n\nð¦ Created: <b>{ok}</b> of <b>{count}</b>\nð Server: <code>{region}</code>\nð·ï¸ Name: <code>{prefix}</code>\nâ©ï¸ Refunded points: <b>{refund}</b>\nð Balance: <b>{pts}</b>",
        "accounts_title": "ð <b>Accounts:</b>",
        "more_in_file": "<i>{n} in total, the rest are in the file.</i>",
        "wallet": "ð <b>Your balance</b>\n\nPoints: <b>{pts}</b>\nEnough for: <b>{can_buy}</b> accounts\nYour ID: <code>{uid}</code>",
        "region_menu": "ð <b>Pick a server:</b>",
        "region_saved": "â Server saved: <code>{region}</code>",
        "ask_code": "ðï¸ <b>Send your code now:</b>",
        "invite_msg": "ð <b>Invite friends</b>\n\nEarn <b>{reward}</b> points for each friend who joins with your link and subscribes to the required channels.\n\nð Your link:\n<code>{link}</code>",
        "daily_ok": "âï¸ You got <b>{gift}</b> points.\nð Balance: <b>{pts}</b>",
        "daily_wait": "â³ You already took today's gift.\nCome back in: <b>{rem}</b>",
        "sub_prompt": "ð¢ <b>Join these channels, then tap âCheckâ:</b>",
        "sub_btn": "ð¢ Join channel",
        "sub_check": "â Check subscription",
        "sub_not_yet": "â You haven't joined all channels yet.",
        "ref_bonus_owner": "ð A friend joined with your link. You earned <b>{pts}</b> points.",
    },
    "fr": {
        "btn_wheel": "ð¡ Roue de la chance",
        "btn_top": "ð Classement",
        "btn_buy": "ð³ Acheter des points",
        "btn_lang": "ð Langue",
        "btn_history": "ð Mes lots prÃ©cÃ©dents",
        "wheel_spin": "ð¡ <b>La roue tourne...</b>\n\n{strip}",
        "wheel_win": "ð <b>Vous gagnez {prize} points !</b>\n\nð Solde : <b>{pts}</b>\nâ° Prochain tour dans 24 h.",
        "wheel_lose": "ð <b>Pas de gain cette fois</b>\n\nð Solde : <b>{pts}</b>\nâ° RÃ©essayez dans 24 h.",
        "wheel_wait": "â³ Tour du jour dÃ©jÃ  utilisÃ©.\nRevenez dans : <b>{rem}</b>",
        "streak_info": "ð¥ Jours d'affilÃ©e : <b>{streak}</b>\nð <b>{bonus}</b> points en plus tous les {every} jours.",
        "top": "ð <b>Meilleurs crÃ©ateurs</b>\n\n{rows}",
        "top_empty": "Aucun rÃ©sultat. Soyez le premier !",
        "banned": "ð« Vous Ãªtes banni de ce bot.",
        "private_only": "Utilisez le bot en conversation privÃ©e.",
        "choose_lang": "ð <b>Choisissez votre langue :</b>",
        "home": "â¨ <b>{store}</b> â¨\nââââââââââââ\n{rank}\n\nð Solde : <b>{pts}</b> points\nð¦ Suffisant pour : <b>{can_buy}</b> comptes\nð CrÃ©Ã©s : <b>{total}</b> comptes\nð¥ Jours d'affilÃ©e : <b>{streak}</b>\nââââââââââââ\nð·ï¸ <code>{prefix}</code>  â¢  ð <code>{region}</code>  â¢  ð° {price} pts/compte",
        "btn_wizard": "â¡ CrÃ©er des comptes",
        "btn_server": "ð Changer de serveur",
        "btn_shop": "ð Achat rapide",
        "btn_invite": "ð Inviter un ami (+{n})",
        "btn_daily": "âï¸ Cadeau du jour (+{n})",
        "btn_code": "ðï¸ Entrer un code",
        "btn_wallet": "ð Mon solde",
        "btn_help": "â Mode d'emploi",
        "btn_staff": "ð Administration",
        "btn_back": "ð Accueil",
        "btn_keep_name": "â Garder le nom : {prefix}",
        "help": (
            "â <b>Mode d'emploi</b>\n\n"
            "1ï¸â£ Touchez Â« CrÃ©er des comptes Â».\n"
            "2ï¸â£ Tapez un nom, puis choisissez le nombre.\n"
            "3ï¸â£ Choisissez le serveur et le format pour recevoir le fichier.\n\n"
            "ð <b>Gagner des points :</b> cadeau du jour, parrainage ou code.\n"
            "â©ï¸ Les points des comptes non crÃ©Ã©s sont remboursÃ©s automatiquement."
        ),
        "step1_ask_name": "ð·ï¸ <b>Ãtape 1 sur 3 : le nom</b>\n\nTapez un nom (accepte l'arabe, les noms dÃ©corÃ©s/stylisÃ©s, lettres et chiffres).\nExemples : <code>Ø¹Ø¨Ø¯Ø§ÙØ±Ø­ÙÙ</code> ou <code>ðð´7 ðððð</code>",
        "bad_name": "â ï¸ Nom non valide. Utilisez l'arabe, des caractÃ¨res dÃ©corÃ©s/stylisÃ©s, des lettres ou des chiffres.",
        "step2_ask_count": "â Nom : <code>{prefix}</code>\n\nð¢ <b>Ãtape 2 sur 3 : le nombre</b>\n\nTouchez un bouton ou tapez un nombre de 1 Ã  {max}.",
        "bad_count": "â ï¸ Tapez un nombre de 1 Ã  {max}.",
        "step3_ask_server": "â Nombre : <b>{count}</b>\nð° CoÃ»t : <b>{cost}</b> points\n\nð <b>Ãtape 3 sur 3 : le serveur</b>\n<i>La crÃ©ation dÃ©marre dÃ¨s votre choix.</i>",
        "shop": "ð <b>Achat rapide</b>\n\nð Solde : <b>{pts}</b> points\nð·ï¸ Nom : <code>{prefix}</code>\nð Serveur : <code>{region}</code>\n\nCombien ?",
        "btn_pack": "{n} cpt ({cost} pts)",
        "btn_max": "Maximum ({n})",
        "bad_range": "â ï¸ Le nombre doit Ãªtre entre 1 et {max}.",
        "no_points": "â <b>Solde insuffisant</b>\n\nNÃ©cessaire : <b>{cost}</b>\nSolde : <b>{pts}</b>",
        "working": "â³ <b>CrÃ©ation de {count} comptes...</b>\n\nð·ï¸ <code>{prefix}</code> | ð <code>{region}</code>\nVeuillez patienter.",
        "summary": "â <b>TerminÃ©</b>\n\nð¦ CrÃ©Ã©s : <b>{ok}</b> sur <b>{count}</b>\nð Serveur : <code>{region}</code>\nð·ï¸ Nom : <code>{prefix}</code>\nâ©ï¸ Points remboursÃ©s : <b>{refund}</b>\nð Solde : <b>{pts}</b>",
        "accounts_title": "ð <b>Comptes :</b>",
        "more_in_file": "<i>{n} au total, la suite est dans le fichier.</i>",
        "wallet": "ð <b>Votre solde</b>\n\nPoints : <b>{pts}</b>\nSuffisant pour : <b>{can_buy}</b> comptes\nVotre ID : <code>{uid}</code>",
        "region_menu": "ð <b>Choisissez un serveur :</b>",
        "region_saved": "â Serveur enregistrÃ© : <code>{region}</code>",
        "ask_code": "ðï¸ <b>Envoyez votre code :</b>",
        "invite_msg": "ð <b>Invitez vos amis</b>\n\nGagnez <b>{reward}</b> points pour chaque ami qui rejoint via votre lien et s'abonne aux canaux requis.\n\nð Votre lien :\n<code>{link}</code>",
        "daily_ok": "âï¸ Vous avez reÃ§u <b>{gift}</b> points.\nð Solde : <b>{pts}</b>",
        "daily_wait": "â³ Cadeau dÃ©jÃ  pris.\nRevenez dans : <b>{rem}</b>",
        "sub_prompt": "ð¢ <b>Rejoignez ces canaux, puis touchez Â« VÃ©rifier Â» :</b>",
        "sub_btn": "ð¢ Rejoindre le canal",
        "sub_check": "â VÃ©rifier l'abonnement",
        "sub_not_yet": "â Vous n'avez pas encore rejoint tous les canaux.",
        "ref_bonus_owner": "ð Un ami a rejoint via votre lien. Vous gagnez <b>{pts}</b> points.",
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
        return f"+{n} points added!" if lang == "en" else f"+{n} points ajoutÃ©s !"
    known = {
        "ÙØ±Ø¬Ù Ø¥Ø±Ø³Ø§Ù ÙÙØ¯ ØµØ§ÙØ­.": ("Please send a valid code.", "Envoyez un code valide."),
        "Ø§ÙÙÙØ¯ ØºÙØ± ØµØ­ÙØ­ Ø£Ù ØºÙØ± ÙÙØ¹Ù.": ("Wrong or inactive code.", "Code incorrect ou inactif."),
        "ØªÙ Ø§Ø³ØªÙÙØ§Ù ÙØ°Ø§ Ø§ÙÙÙØ¯ Ø¨Ø§ÙÙØ§ÙÙ.": ("This code is used up.", "Ce code est Ã©puisÃ©."),
        "ÙÙØ¯ Ø§Ø³ØªØ®Ø¯ÙØª ÙØ°Ø§ Ø§ÙÙÙØ¯ ÙÙ ÙØ¨Ù.": ("You already used this code.", "Vous avez dÃ©jÃ  utilisÃ© ce code."),
    }
    pair = known.get(msg)
    return pair[0 if lang == "en" else 1] if pair else msg


def language_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            colored_btn("ð¸ð¦ Ø§ÙØ¹Ø±Ø¨ÙØ©", callback_data="setlang_ar"),
            colored_btn("ð¬ð§ English", callback_data="setlang_en"),
            colored_btn("ð«ð· FranÃ§ais", callback_data="setlang_fr"),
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
            colored_btn("ðï¸ Ø¥ÙØ´Ø§Ø¡ ÙÙØ¯", callback_data="owner_make_code"),
            colored_btn("â Ø´Ø­Ù ÙÙØ§Ø·", callback_data="owner_add_pts"),
        ],
        [
            colored_btn("ð¢ Ø¥Ø¶Ø§ÙØ© ÙÙØ§Ø©", callback_data="owner_add_ch"),
            colored_btn("ðï¸ Ø­Ø°Ù ÙÙØ§Ø©", callback_data="owner_del_ch"),
        ],
        [
            colored_btn("ð« Ø­Ø¸Ø± ÙØ³ØªØ®Ø¯Ù", callback_data="owner_ban_user"),
            colored_btn("â ÙÙ Ø§ÙØ­Ø¸Ø±", callback_data="owner_unban_user"),
        ],
    ]
    if is_owner(user_id):
        rows.append([
            colored_btn("ð® Ø¥Ø¶Ø§ÙØ© ÙØ´Ø±Ù", callback_data="owner_add_admin"),
            colored_btn("â Ø¥Ø²Ø§ÙØ© ÙØ´Ø±Ù", callback_data="owner_del_admin"),
        ])
    rows.append([
        colored_btn("ð Ø§ÙØ¥Ø­ØµØ§Ø¦ÙØ§Øª", callback_data="owner_stats"),
        colored_btn("ð Ø§ÙØ±Ø¦ÙØ³ÙØ©", callback_data="home"),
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
        msg = tr(lang, "sub_prompt") + "\n" + "\n".join(f"â¢ <code>{c}</code>" for c in missing)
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
            [BotCommand("start", "Ø§ÙØ±Ø¦ÙØ³ÙØ©"), BotCommand("help", "Ø·Ø±ÙÙØ© Ø§ÙØ§Ø³ØªØ®Ø¯Ø§Ù")],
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
        b1 = "ð id:pass only"
        b2 = "ð Full details"
    elif lang == "fr":
        b1 = "ð id:pass uniquement"
        b2 = "ð DÃ©tails complets"
    else:
        b1 = "ð id:pass ÙÙØ·"
        b2 = "ð ÙÙ Ø´ÙØ¡ ÙØ¹Ø§Ù (Ø§ÙØ§Ø³Ù + UID + Ø§ÙØ¨Ø§Ø³ÙØ±Ø¯ + Ø§ÙØ³ÙØ±ÙØ±)"
    return InlineKeyboardMarkup([
        [colored_btn(b1, callback_data=f"fmt_idpass_{token_key}", style="success")],
        [colored_btn(b2, callback_data=f"fmt_full_{token_key}", style="primary")],
    ])


async def _send_accounts_file_for_item(context: ContextTypes.DEFAULT_TYPE, query, uid: int, lang: str, item: dict, is_idpass: bool):
    accs = item.get("accounts") or []
    if not accs:
        await safe_edit_html(query, "â ï¸ ÙØ§ ØªÙØ¬Ø¯ Ø­Ø³Ø§Ø¨Ø§Øª Ø¬Ø§ÙØ²Ø© ÙÙØ¥Ø±Ø³Ø§Ù.", reply_markup=main_keyboard(uid))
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
    await safe_edit_html(query, f"â ØªÙ Ø¥Ø±Ø³Ø§Ù <b>{len(accs)}</b> Ø­Ø³Ø§Ø¨ Ø¨ÙØ¬Ø§Ø­.", reply_markup=main_keyboard(uid))
    bio.seek(0)
    try:
        await context.bot.send_document(
            chat_id=uid,
            document=bio,
            caption=preview_text if len(preview_text) <= 1024 else f"ð {len(accs)}",
            parse_mode="HTML",
        )
    except BadRequest:
        bio.seek(0)
        await context.bot.send_document(chat_id=uid, document=bio, caption=f"ð {len(accs)}")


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
                    f"{tr(lang, 'working', count=count, prefix=prefix, region=region)}\nâ±ï¸ <code>{int(now_ts - start_ts)}s</code>",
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
                f"ð¦ Batch #{ord_num} ready: <b>{success_count}</b> / <b>{count}</b> accounts"
                + (f" (refunded <b>{refund_amount}</b> pts for {failed_count} unfulfilled).\n" if failed_count > 0 else ".\n")
                + "How would you like to receive them?"
            )
        elif lang == "fr":
            ask_fmt = (
                f"ð¦ Lot #{ord_num} prÃªt : <b>{success_count}</b> / <b>{count}</b> comptes"
                + (f" (<b>{refund_amount}</b> pts remboursÃ©s pour {failed_count} non crÃ©Ã©s).\n" if failed_count > 0 else ".\n")
                + "Comment souhaitez-vous les recevoir ?"
            )
        else:
            ask_fmt = (
                f"ð¦ Ø§ÙØ¹ÙÙÙØ© #{ord_num} Ø¬Ø§ÙØ²Ø©: <b>{success_count}</b> ÙÙ Ø£ØµÙ <b>{count}</b> Ø­Ø³Ø§Ø¨"
                + (f" (ØªÙ Ø¥Ø±Ø¬Ø§Ø¹ <b>{refund_amount}</b> ÙÙØ·Ø© Ø¹Ù {failed_count} Ø­Ø³Ø§Ø¨ ØºÙØ± ÙÙÙÙØ¯).\n" if failed_count > 0 else ".\n")
                + "Ø§Ø®ØªØ± ÙÙÙ ØªØ±ÙØ¯ Ø§Ø³ØªÙØ§Ù Ø§ÙØ­Ø³Ø§Ø¨Ø§Øª:"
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
            txt = "ð ÙØ§ ØªÙØ¬Ø¯ Ø¹ÙÙÙØ§Øª Ø³Ø§Ø¨ÙØ© ÙÙ Ø¨Ø¹Ø¯." if lang == "ar" else ("ð No previous batches found." if lang == "en" else "ð Aucun lot prÃ©cÃ©dent.")
            await safe_edit_html(query, txt, reply_markup=back_keyboard(lang))
            return
        header = "ð <b>Ø¹ÙÙÙØ§ØªÙ Ø§ÙØ³Ø§Ø¨ÙØ© â Ø§Ø®ØªØ± Ø±ÙÙ Ø§ÙØ¹ÙÙÙØ©:</b>" if lang == "ar" else "ð <b>Your previous batches â choose one:</b>"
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
            await safe_edit_html(query, "â ï¸ Ø§ÙØ¹ÙÙÙØ© ØºÙØ± ÙÙØ¬ÙØ¯Ø©.", reply_markup=back_keyboard(lang))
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
            f"ð¦ <b>Ø§ÙØ¹ÙÙÙØ© #{ord_num}</b>\n"
            f"â¢ Ø§ÙÙÙØ´Ø£: <b>{created_cnt}</b> ÙÙ <b>{req_cnt}</b>\n"
            f"â¢ Ø§ÙØ³ÙØ±ÙØ±: <code>{chosen_ord.get('region', '')}</code> | Ø§ÙØ§Ø³Ù: <code>{chosen_ord.get('prefix', '')}</code>\n"
            f"â¢ Ø§ÙÙÙØ§Ø· Ø§ÙÙØ±ØªØ¬Ø¹Ø©: <b>{ref_cnt}</b>\n\n"
            "Ø§Ø®ØªØ± ØµÙØºØ© Ø§ÙÙÙÙ:"
        )
        await safe_edit_html(query, info_txt, reply_markup=_format_keyboard(hist_key, lang))
        return

    if data.startswith("fmt_idpass_") or data.startswith("fmt_full_"):
        is_idpass = data.startswith("fmt_idpass_")
        d_key = data.replace("fmt_idpass_", "", 1) if is_idpass else data.replace("fmt_full_", "", 1)
        pending_map = context.bot_data.setdefault("pending_deliveries", {})
        item = pending_map.get(d_key) or pending_map.get(f"last_{uid}")
        if not item or int(item.get("user_id", 0)) != uid:
            await safe_edit_html(query, "â ï¸ Ø§ÙØªÙØª ØµÙØ§Ø­ÙØ© ÙØ°Ø§ Ø§ÙØ§Ø®ØªÙØ§Ø± Ø£Ù ØªÙ Ø¥Ø±Ø³Ø§ÙÙ ÙØ³Ø¨ÙØ§Ù.", reply_markup=main_keyboard(uid))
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
        faces = ["0ï¸â£", "1ï¸â£", "2ï¸â£", "3ï¸â£", "5ï¸â£", "ð"]
        for step in range(4):
            strip = "  ".join(faces[(step + i) % len(faces)] for i in range(3))
            await safe_edit_html(query, tr(lang, "wheel_spin", strip=f"â¶ï¸  {strip}  âï¸"))
            await asyncio.sleep(0.6)
        key = "wheel_win" if result else "wheel_lose"
        await safe_edit_html(query, tr(lang, key, prize=result, pts=pts), reply_markup=back_keyboard(lang))
        return

    if data == "top":
        medals = ["ð¥", "ð¥", "ð¥"]
        rows = []
        for i, (name, total) in enumerate(db.top_creators()):
            short = (name or "User")[:3] + "***"
            rows.append(f"{medals[i] if i < 3 else f'{i + 1}.'} {html.escape(short)} â <b>{total}</b>")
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
        await safe_edit_html(query, "ð <b>ÙÙØ­Ø© Ø§ÙØ¥Ø¯Ø§Ø±Ø©</b>\n\nØ§Ø®ØªØ± Ø§ÙØ¹ÙÙÙØ©:", reply_markup=owner_keyboard(uid))
        return

    if data == "owner_make_code":
        if not is_staff(uid):
            return
        context.user_data["awaiting"] = "owner_make_code"
        await safe_edit_html(
            query,
            "ðï¸ <b>Ø¥ÙØ´Ø§Ø¡ ÙÙØ¯</b>\n\nØ£Ø±Ø³Ù: Ø¹Ø¯Ø¯ Ø§ÙÙÙØ§Ø· Ø«Ù Ø¹Ø¯Ø¯ Ø§ÙØ£Ø´Ø®Ø§Øµ\nÙØ«Ø§Ù: <code>20 5</code>\n(ÙÙÙÙÙ Ø¥Ø¶Ø§ÙØ© Ø§Ø³Ù ÙÙÙÙØ¯: <code>20 5 GIFT</code>)",
            reply_markup=InlineKeyboardMarkup([[colored_btn("ð", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_add_pts":
        if not is_staff(uid):
            return
        context.user_data["awaiting"] = "owner_add_pts"
        await safe_edit_html(
            query,
            "â <b>Ø´Ø­Ù ÙÙØ§Ø·</b>\n\nØ£Ø±Ø³Ù: ID Ø§ÙÙØ³ØªØ®Ø¯Ù Ø«Ù Ø¹Ø¯Ø¯ Ø§ÙÙÙØ§Ø·\nÙØ«Ø§Ù: <code>123456789 40</code>",
            reply_markup=InlineKeyboardMarkup([[colored_btn("ð", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_add_ch":
        if not is_staff(uid):
            return
        context.user_data["awaiting"] = "owner_add_ch"
        await safe_edit_html(
            query,
            "ð¢ <b>Ø¥Ø¶Ø§ÙØ© ÙÙØ§Ø© Ø¥Ø¬Ø¨Ø§Ø±ÙØ©</b>\n\nØ£Ø±Ø³Ù ÙØ¹Ø±Ù Ø§ÙÙÙØ§Ø© Ø£Ù Ø±Ø§Ø¨Ø·ÙØ§ Ø£Ù Ø±ÙÙÙØ§:\n<code>@channel</code>\n<code>https://t.me/channel</code>\n<code>-100...</code>",
            reply_markup=InlineKeyboardMarkup([[colored_btn("ð", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_del_ch":
        if not is_staff(uid):
            return
        context.user_data["awaiting"] = "owner_del_ch"
        chs = db.list_required_channels()
        ch_list = "\n".join(f"â¢ <code>{c}</code>" for c in chs) or "â"
        await safe_edit_html(
            query,
            f"ðï¸ <b>Ø­Ø°Ù ÙÙØ§Ø©</b>\n\nØ£Ø±Ø³Ù ÙØ¹Ø±Ù Ø§ÙÙÙØ§Ø© Ø§ÙØªÙ ØªØ±ÙØ¯ Ø­Ø°ÙÙØ§.\n\nØ§ÙÙÙÙØ§Øª Ø§ÙØ­Ø§ÙÙØ©:\n{ch_list}",
            reply_markup=InlineKeyboardMarkup([[colored_btn("ð", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_ban_user":
        if not is_staff(uid):
            return
        context.user_data["awaiting"] = "owner_ban_user"
        await safe_edit_html(
            query,
            "ð« <b>Ø­Ø¸Ø± ÙØ³ØªØ®Ø¯Ù</b>\n\nØ£Ø±Ø³Ù ID Ø§ÙÙØ³ØªØ®Ø¯Ù.",
            reply_markup=InlineKeyboardMarkup([[colored_btn("ð", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_unban_user":
        if not is_staff(uid):
            return
        context.user_data["awaiting"] = "owner_unban_user"
        await safe_edit_html(
            query,
            "â <b>ÙÙ Ø§ÙØ­Ø¸Ø±</b>\n\nØ£Ø±Ø³Ù ID Ø§ÙÙØ³ØªØ®Ø¯Ù.",
            reply_markup=InlineKeyboardMarkup([[colored_btn("ð", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_add_admin":
        if not is_owner(uid):
            return
        context.user_data["awaiting"] = "owner_add_admin"
        await safe_edit_html(
            query,
            "ð® <b>Ø¥Ø¶Ø§ÙØ© ÙØ´Ø±Ù</b>\n\nØ£Ø±Ø³Ù ID Ø§ÙÙØ³ØªØ®Ø¯Ù.",
            reply_markup=InlineKeyboardMarkup([[colored_btn("ð", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_del_admin":
        if not is_owner(uid):
            return
        context.user_data["awaiting"] = "owner_del_admin"
        admins = db.list_admins()
        adm_txt = "\n".join(f"â¢ <code>{a}</code>" for a in admins) or "â"
        await safe_edit_html(
            query,
            f"â <b>Ø¥Ø²Ø§ÙØ© ÙØ´Ø±Ù</b>\n\nØ£Ø±Ø³Ù ID Ø§ÙÙØ´Ø±Ù.\n\nØ§ÙÙØ´Ø±ÙÙÙ:\n{adm_txt}",
            reply_markup=InlineKeyboardMarkup([[colored_btn("ð", callback_data="owner_menu")]]),
        )
        return

    if data == "owner_stats":
        if not is_staff(uid):
            return
        st = db.store_stats()
        chs = db.list_required_channels()
        admins = db.list_admins()
        chs_txt = "\n".join(f"â¢ <code>{c}</code>" for c in chs) or "â"
        adm_txt = ", ".join(f"<code>{a}</code>" for a in admins) or "â"
        await safe_edit_html(
            query,
            "ð <b>Ø§ÙØ¥Ø­ØµØ§Ø¦ÙØ§Øª</b>\n\n"
            f"ð¥ Ø§ÙÙØ³ØªØ®Ø¯ÙÙÙ: <b>{st['users']}</b>\n"
            f"ð ÙØ¬ÙÙØ¹ Ø§ÙÙÙØ§Ø·: <b>{st['total_points']}</b>\n"
            f"ðï¸ Ø§ÙØ£ÙÙØ§Ø¯ Ø§ÙÙÙØ¹ÙØ©: <b>{st['active_codes']}</b>\n"
            f"ð« Ø§ÙÙØ­Ø¸ÙØ±ÙÙ: <b>{st['banned']}</b>\n"
            f"ð¢ Ø§ÙÙÙÙØ§Øª: <b>{st['channels']}</b>\n"
            f"ð® Ø§ÙÙØ´Ø±ÙÙÙ: <b>{st['admins']}</b>\n\n"
            f"<b>ÙØ§Ø¦ÙØ© Ø§ÙÙØ´Ø±ÙÙÙ:</b> {adm_txt}\n"
            f"<b>ÙØ§Ø¦ÙØ© Ø§ÙÙÙÙØ§Øª:</b>\n{chs_txt}",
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
        saved_prefix = db.set_user_prefix(uid, txt)
        context.user_data["wiz"] = {"prefix": saved_prefix}
        context.user_data["awaiting"] = "wiz_count_text"
        await safe_reply_html(
            update,
            tr(lang, "step2_ask_count", prefix=saved_prefix, max=db.MAX_BATCH_ACCOUNTS),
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
        icon = "â" if ok else "â"
        await safe_reply_html(update, f"{icon} {redeem_message(lang, ok, msg)}" + (f"\nð <b>{new_pts}</b>" if ok else ""), reply_markup=main_keyboard(uid))
        return

    if awaiting == "owner_make_code" and is_staff(uid):
        context.user_data.pop("awaiting", None)
        parts = txt.split()
        if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
            await safe_reply_html(update, "â ØµÙØºØ© Ø®Ø§Ø·Ø¦Ø©. ÙØ«Ø§Ù: <code>20 5</code>", reply_markup=owner_keyboard(uid))
            return
        pts = int(parts[0])
        uses = int(parts[1])
        custom_code = parts[2] if len(parts) >= 3 else ""
        ok, res_code = db.create_point_code(pts, uses, uid, custom_code)
        if ok:
            await safe_reply_html(
                update,
                f"â <b>ØªÙ Ø¥ÙØ´Ø§Ø¡ Ø§ÙÙÙØ¯</b>\n\nðï¸ <code>{res_code}</code>\nð Ø§ÙÙÙØ§Ø·: <b>{pts}</b>\nð¥ Ø¹Ø¯Ø¯ Ø§ÙØ£Ø´Ø®Ø§Øµ: <b>{uses}</b>",
                reply_markup=owner_keyboard(uid),
            )
        else:
            await safe_reply_html(update, f"â {res_code}", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_add_pts" and is_staff(uid):
        context.user_data.pop("awaiting", None)
        parts = txt.split()
        if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
            await safe_reply_html(update, "â ØµÙØºØ© Ø®Ø§Ø·Ø¦Ø©. ÙØ«Ø§Ù: <code>123456789 40</code>", reply_markup=owner_keyboard(uid))
            return
        target_id = int(parts[0])
        add_amt = int(parts[1])
        ok, total_user_pts = db.add_points_by_id(target_id, add_amt, f"staff:{uid}")
        if ok:
            await safe_reply_html(
                update,
                f"â ØªÙØª Ø¥Ø¶Ø§ÙØ© <b>{add_amt}</b> ÙÙØ·Ø© Ø¥ÙÙ <code>{target_id}</code>\nØ±ØµÙØ¯Ù Ø§ÙØ¢Ù: <b>{total_user_pts}</b>",
                reply_markup=owner_keyboard(uid),
            )
        else:
            await safe_reply_html(update, "â ÙÙ ØªØªÙ Ø§ÙØ¥Ø¶Ø§ÙØ©. Ø§ÙØ¹Ø¯Ø¯ ÙØ¬Ø¨ Ø£Ù ÙÙÙÙ Ø£ÙØ¨Ø± ÙÙ ØµÙØ±.", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_add_ch" and is_staff(uid):
        context.user_data.pop("awaiting", None)
        ok, val = db.add_required_channel(txt)
        if ok:
            await safe_reply_html(update, f"â ØªÙØª Ø¥Ø¶Ø§ÙØ© Ø§ÙÙÙØ§Ø©: <code>{val}</code>", reply_markup=owner_keyboard(uid))
        else:
            await safe_reply_html(update, "â ÙØ°Ù Ø§ÙÙÙØ§Ø© ÙØ¶Ø§ÙØ© ÙØ³Ø¨ÙØ§Ù." if val == "exists" else "â ÙØ¹Ø±Ù Ø§ÙÙÙØ§Ø© ØºÙØ± ØµØ§ÙØ­.", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_del_ch" and is_staff(uid):
        context.user_data.pop("awaiting", None)
        ok = db.remove_required_channel(txt)
        await safe_reply_html(update, "â ØªÙ Ø­Ø°Ù Ø§ÙÙÙØ§Ø©." if ok else "â Ø§ÙÙÙØ§Ø© ØºÙØ± ÙÙØ¬ÙØ¯Ø©.", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_ban_user" and is_staff(uid):
        context.user_data.pop("awaiting", None)
        if not txt.isdigit():
            await safe_reply_html(update, "â Ø£Ø±Ø³Ù ID ØµØ­ÙØ­Ø§Ù (Ø£Ø±ÙØ§Ù ÙÙØ·).", reply_markup=owner_keyboard(uid))
            return
        target_id = int(txt)
        if is_protected_staff(target_id):
            await safe_reply_html(update, "â ï¸ ÙØ§ ÙÙÙÙ Ø­Ø¸Ø± Ø§ÙÙØ§ÙÙ Ø£Ù Ø§ÙÙØ´Ø±ÙÙÙ.", reply_markup=owner_keyboard(uid))
            return
        db.set_user_ban(target_id, True)
        await safe_reply_html(update, f"ð« ØªÙ Ø­Ø¸Ø± <code>{target_id}</code>", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_unban_user" and is_staff(uid):
        context.user_data.pop("awaiting", None)
        if not txt.isdigit():
            await safe_reply_html(update, "â Ø£Ø±Ø³Ù ID ØµØ­ÙØ­Ø§Ù (Ø£Ø±ÙØ§Ù ÙÙØ·).", reply_markup=owner_keyboard(uid))
            return
        target_id = int(txt)
        db.set_user_ban(target_id, False)
        await safe_reply_html(update, f"â ØªÙ ÙÙ Ø§ÙØ­Ø¸Ø± Ø¹Ù <code>{target_id}</code>", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_add_admin" and is_owner(uid):
        context.user_data.pop("awaiting", None)
        if not txt.isdigit():
            await safe_reply_html(update, "â Ø£Ø±Ø³Ù ID ØµØ­ÙØ­Ø§Ù (Ø£Ø±ÙØ§Ù ÙÙØ·).", reply_markup=owner_keyboard(uid))
            return
        target_id = int(txt)
        if is_owner(target_id):
            await safe_reply_html(update, "â ï¸ ÙØ°Ø§ ÙÙ Ø§ÙÙØ§ÙÙ ÙÙØ³Ù.", reply_markup=owner_keyboard(uid))
            return
        db.add_admin(target_id, uid)
        await safe_reply_html(update, f"ð® ØªÙØª Ø¥Ø¶Ø§ÙØ© Ø§ÙÙØ´Ø±Ù <code>{target_id}</code>", reply_markup=owner_keyboard(uid))
        return

    if awaiting == "owner_del_admin" and is_owner(uid):
        context.user_data.pop("awaiting", None)
        if not txt.isdigit():
            await safe_reply_html(update, "â Ø£Ø±Ø³Ù ID ØµØ­ÙØ­Ø§Ù (Ø£Ø±ÙØ§Ù ÙÙØ·).", reply_markup=owner_keyboard(uid))
            return
        target_id = int(txt)
        ok = db.remove_admin(target_id)
        await safe_reply_html(update, "â ØªÙØª Ø¥Ø²Ø§ÙØ© Ø§ÙÙØ´Ø±Ù." if ok else "â ÙØ°Ø§ Ø§ÙÙØ³ØªØ®Ø¯Ù ÙÙØ³ ÙØ´Ø±ÙØ§Ù.", reply_markup=owner_keyboard(uid))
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
        raise RuntimeError("ÙØ±Ø¬Ù Ø¶Ø¨Ø· ÙØªØºÙØ± Ø§ÙØ¨ÙØ¦Ø© TELEGRAM_BOT_TOKEN ÙØ¨Ù Ø§ÙØªØ´ØºÙÙ.")
    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).concurrent_updates(True).post_init(setup_commands).build()
    app.add_handler(CommandHandler("start", cmd_start, filters=filters.ChatType.PRIVATE))
    app.add_handler(CommandHandler("help", cmd_help, filters=filters.ChatType.PRIVATE))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.TEXT & ~filters.COMMAND, on_text))
    app.add_error_handler(on_error)
    print("ð Ø¨ÙØª Ø§ÙÙØªØ¬Ø± ÙØªÙÙÙØ¯ Ø§ÙØ­Ø³Ø§Ø¨Ø§Øª ÙØ¹ÙÙ Ø§ÙØ¢Ù...")
    app.run_polling(drop_pending_updates=True)
