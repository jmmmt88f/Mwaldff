# -*- coding: utf-8 -*-
import os
import re
import time
import secrets
import sqlite3
from pathlib import Path
from contextlib import contextmanager

BASE_DIR = Path(__file__).resolve().parent
DB_FILE = os.environ.get("STORE_DB_PATH", str(BASE_DIR / "generator_store.sqlite3"))

POINTS_PER_ACCOUNT = 2
MAX_BATCH_ACCOUNTS = 1000
DEFAULT_PREFIX = "RA7"
DEFAULT_REGION = "ME"
DEFAULT_LANG = "ar"

REFERRAL_REWARD_POINTS = 4
DAILY_GIFT_POINTS = 2
DAILY_GIFT_COOLDOWN_SEC = 86400

SERVER_CHOICES = [
    ("ME", "الشرق الأوسط (ME)"),
    ("EUROPE", "أوروبا (EUROPE)"),
    ("IND", "الهند (IND)"),
    ("BD", "بنغلاديش (BD)"),
    ("BR", "البرازيل (BR)"),
    ("NA", "أمريكا (NA)"),
]


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_FILE, timeout=20)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_store_db():
    with get_conn() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT DEFAULT '',
            full_name TEXT DEFAULT '',
            points INTEGER NOT NULL DEFAULT 0,
            custom_prefix TEXT NOT NULL DEFAULT 'RA7',
            region TEXT NOT NULL DEFAULT 'ME',
            lang TEXT,
            referred_by INTEGER,
            referral_rewarded INTEGER NOT NULL DEFAULT 0,
            last_daily_claim REAL NOT NULL DEFAULT 0,
            is_banned INTEGER NOT NULL DEFAULT 0,
            created_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS admins (
            user_id INTEGER PRIMARY KEY,
            added_by INTEGER NOT NULL,
            created_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS required_channels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            channel_ref TEXT NOT NULL UNIQUE,
            title TEXT DEFAULT '',
            created_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS point_codes (
            code TEXT PRIMARY KEY,
            points INTEGER NOT NULL,
            max_uses INTEGER NOT NULL DEFAULT 1,
            uses INTEGER NOT NULL DEFAULT 0,
            created_by INTEGER NOT NULL,
            created_at REAL NOT NULL,
            active INTEGER NOT NULL DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS code_claims (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            claimed_at REAL NOT NULL,
            UNIQUE(code, user_id)
        );

        CREATE TABLE IF NOT EXISTS ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            delta INTEGER NOT NULL,
            reason TEXT NOT NULL,
            created_at REAL NOT NULL
        );
        """)
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()]
        migrations = {
            "is_banned": "ALTER TABLE users ADD COLUMN is_banned INTEGER NOT NULL DEFAULT 0",
            "lang": "ALTER TABLE users ADD COLUMN lang TEXT",
            "referred_by": "ALTER TABLE users ADD COLUMN referred_by INTEGER",
            "referral_rewarded": "ALTER TABLE users ADD COLUMN referral_rewarded INTEGER NOT NULL DEFAULT 0",
            "last_daily_claim": "ALTER TABLE users ADD COLUMN last_daily_claim REAL NOT NULL DEFAULT 0",
        }
        for col_name, sql_stmt in migrations.items():
            if col_name not in cols:
                conn.execute(sql_stmt)


def add_admin(target_user_id: int, added_by: int) -> bool:
    target_user_id = int(target_user_id)
    if target_user_id <= 0:
        return False
    now = time.time()
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO users(
                   user_id, username, full_name, points, custom_prefix, region,
                   lang, referred_by, referral_rewarded, last_daily_claim, is_banned, created_at
               ) VALUES(?, '', '', 0, ?, ?, NULL, NULL, 0, 0, 0, ?)
               ON CONFLICT(user_id) DO NOTHING""",
            (target_user_id, DEFAULT_PREFIX, DEFAULT_REGION, now),
        )
        conn.execute(
            """INSERT INTO admins(user_id, added_by, created_at)
               VALUES(?, ?, ?)
               ON CONFLICT(user_id) DO NOTHING""",
            (target_user_id, int(added_by), now),
        )
    return True


def remove_admin(target_user_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM admins WHERE user_id = ?", (int(target_user_id),))
        return cur.rowcount > 0


def is_admin(user_id: int) -> bool:
    with get_conn() as conn:
        row = conn.execute("SELECT 1 FROM admins WHERE user_id = ?", (int(user_id),)).fetchone()
        return bool(row)


def list_admins() -> list[int]:
    with get_conn() as conn:
        rows = conn.execute("SELECT user_id FROM admins ORDER BY created_at ASC").fetchall()
        return [int(r["user_id"]) for r in rows]


def ensure_user(user_id: int, username: str = "", full_name: str = "") -> dict:
    now = time.time()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if not row:
            conn.execute(
                """INSERT INTO users(
                       user_id, username, full_name, points, custom_prefix, region,
                       lang, referred_by, referral_rewarded, last_daily_claim, is_banned, created_at
                   ) VALUES(?, ?, ?, 0, ?, ?, NULL, NULL, 0, 0, 0, ?)""",
                (user_id, username or "", full_name or "", DEFAULT_PREFIX, DEFAULT_REGION, now),
            )
            row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        else:
            conn.execute(
                "UPDATE users SET username = ?, full_name = ? WHERE user_id = ?",
                (username or row["username"], full_name or row["full_name"], user_id),
            )
            row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
    return dict(row)


def has_selected_language(user_id: int) -> bool:
    with get_conn() as conn:
        row = conn.execute("SELECT lang FROM users WHERE user_id = ?", (user_id,)).fetchone()
        return bool(row and row["lang"] in ("ar", "en", "fr"))


def set_user_language(user_id: int, lang: str) -> str:
    clean = lang if lang in ("ar", "en", "fr") else DEFAULT_LANG
    with get_conn() as conn:
        conn.execute("UPDATE users SET lang = ? WHERE user_id = ?", (clean, user_id))
    return clean


def get_user_language(user_id: int) -> str:
    with get_conn() as conn:
        row = conn.execute("SELECT lang FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if row and row["lang"] in ("ar", "en", "fr"):
            return row["lang"]
        return DEFAULT_LANG


def bind_referrer(user_id: int, referrer_id: int) -> bool:
    if not referrer_id or referrer_id == user_id:
        return False
    with get_conn() as conn:
        ref_exists = conn.execute("SELECT user_id FROM users WHERE user_id = ?", (referrer_id,)).fetchone()
        if not ref_exists:
            return False
        row = conn.execute("SELECT referred_by, referral_rewarded FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if not row:
            return False
        if row["referred_by"] is None and int(row["referral_rewarded"] or 0) == 0:
            conn.execute("UPDATE users SET referred_by = ? WHERE user_id = ?", (referrer_id, user_id))
            return True
    return False


def try_complete_referral_reward(user_id: int) -> tuple[bool, int, int]:
    now = time.time()
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT referred_by, referral_rewarded FROM users WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if not row:
            return False, 0, 0
        referrer_id = row["referred_by"]
        already_rewarded = int(row["referral_rewarded"] or 0)
        if not referrer_id or already_rewarded == 1 or int(referrer_id) == int(user_id):
            return False, 0, 0

        ref_row = conn.execute("SELECT user_id FROM users WHERE user_id = ?", (int(referrer_id),)).fetchone()
        if not ref_row:
            return False, 0, 0

        conn.execute("UPDATE users SET referral_rewarded = 1 WHERE user_id = ?", (user_id,))
        conn.execute(
            "UPDATE users SET points = points + ? WHERE user_id = ?",
            (REFERRAL_REWARD_POINTS, int(referrer_id)),
        )
        conn.execute(
            "INSERT INTO ledger(user_id, delta, reason, created_at) VALUES(?, ?, ?, ?)",
            (int(referrer_id), REFERRAL_REWARD_POINTS, f"referral_from:{user_id}", now),
        )
        return True, int(referrer_id), REFERRAL_REWARD_POINTS


def claim_daily_gift(user_id: int) -> tuple[bool, str, int]:
    now = time.time()
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT points, last_daily_claim FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if not row:
            return False, "user_missing", 0
        last_claim = float(row["last_daily_claim"] or 0)
        elapsed = now - last_claim
        if last_claim > 0 and elapsed < DAILY_GIFT_COOLDOWN_SEC:
            rem_sec = int(DAILY_GIFT_COOLDOWN_SEC - elapsed)
            hrs = rem_sec // 3600
            mins = (rem_sec % 3600) // 60
            return False, f"{hrs}h {mins}m", int(row["points"])

        new_pts = int(row["points"]) + DAILY_GIFT_POINTS
        conn.execute(
            "UPDATE users SET points = ?, last_daily_claim = ? WHERE user_id = ?",
            (new_pts, now, user_id),
        )
        conn.execute(
            "INSERT INTO ledger(user_id, delta, reason, created_at) VALUES(?, ?, ?, ?)",
            (user_id, DAILY_GIFT_POINTS, "daily_gift", now),
        )
        return True, "ok", new_pts


def normalize_channel_ref(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    if s.startswith("https://t.me/"):
        s = s.replace("https://t.me/", "", 1).strip("/")
        if not s.startswith("+") and not s.startswith("-"):
            s = "@" + s.split("/")[0]
    elif s.startswith("http://t.me/"):
        s = s.replace("http://t.me/", "", 1).strip("/")
        if not s.startswith("+") and not s.startswith("-"):
            s = "@" + s.split("/")[0]
    if s.lstrip("-").isdigit():
        return s
    if not s.startswith("@") and not s.startswith("+"):
        s = "@" + s.split()[0]
    return s


def add_required_channel(raw_channel: str) -> tuple[bool, str]:
    norm = normalize_channel_ref(raw_channel)
    if not norm:
        return False, "invalid"
    try:
        with get_conn() as conn:
            conn.execute(
                "INSERT INTO required_channels(channel_ref, title, created_at) VALUES(?, ?, ?)",
                (norm, norm, time.time()),
            )
        return True, norm
    except sqlite3.IntegrityError:
        return False, "exists"


def remove_required_channel(raw_channel: str) -> bool:
    norm = normalize_channel_ref(raw_channel)
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM required_channels WHERE channel_ref = ? OR channel_ref = ?",
            (norm, raw_channel.strip()),
        )
        return cur.rowcount > 0


def list_required_channels() -> list[str]:
    with get_conn() as conn:
        rows = conn.execute("SELECT channel_ref FROM required_channels ORDER BY id ASC").fetchall()
        return [r["channel_ref"] for r in rows]


def is_user_banned(user_id: int) -> bool:
    with get_conn() as conn:
        row = conn.execute("SELECT is_banned FROM users WHERE user_id = ?", (user_id,)).fetchone()
        return bool(row and int(row["is_banned"]) == 1)


def set_user_ban(target_user_id: int, banned: bool) -> bool:
    val = 1 if banned else 0
    now = time.time()
    with get_conn() as conn:
        row = conn.execute("SELECT user_id FROM users WHERE user_id = ?", (target_user_id,)).fetchone()
        if not row:
            conn.execute(
                """INSERT INTO users(
                       user_id, username, full_name, points, custom_prefix, region,
                       lang, referred_by, referral_rewarded, last_daily_claim, is_banned, created_at
                   ) VALUES(?, '', '', 0, ?, ?, NULL, NULL, 0, 0, ?, ?)""",
                (target_user_id, DEFAULT_PREFIX, DEFAULT_REGION, val, now),
            )
        else:
            conn.execute("UPDATE users SET is_banned = ? WHERE user_id = ?", (val, target_user_id))
    return True


def get_points(user_id: int) -> int:
    with get_conn() as conn:
        row = conn.execute("SELECT points FROM users WHERE user_id = ?", (user_id,)).fetchone()
        return int(row["points"]) if row else 0


def set_user_prefix(user_id: int, prefix: str) -> str:
    s = (prefix or "").strip()
    cleaned = "".join(
        ch for ch in s
        if ch.isprintable() and ord(ch) not in (0x200B, 0x200C, 0x200D, 0xFEFF)
    )
    cleaned = " ".join(cleaned.split())[:20]
    if not cleaned:
        cleaned = DEFAULT_PREFIX
    with get_conn() as conn:
        conn.execute("UPDATE users SET custom_prefix = ? WHERE user_id = ?", (cleaned, user_id))
    return cleaned


def set_user_region(user_id: int, region: str) -> str:
    clean = re.sub(r"[^A-Za-z]", "", (region or "").strip().upper())[:8] or DEFAULT_REGION
    with get_conn() as conn:
        conn.execute("UPDATE users SET region = ? WHERE user_id = ?", (clean, user_id))
    return clean


def add_points_by_id(target_user_id: int, amount: int, reason: str = "owner_add") -> tuple[bool, int]:
    amount = int(amount)
    if amount <= 0:
        return False, get_points(target_user_id)
    now = time.time()
    with get_conn() as conn:
        row = conn.execute("SELECT points FROM users WHERE user_id = ?", (target_user_id,)).fetchone()
        if not row:
            conn.execute(
                """INSERT INTO users(
                       user_id, username, full_name, points, custom_prefix, region,
                       lang, referred_by, referral_rewarded, last_daily_claim, is_banned, created_at
                   ) VALUES(?, '', '', ?, ?, ?, NULL, NULL, 0, 0, 0, ?)""",
                (target_user_id, amount, DEFAULT_PREFIX, DEFAULT_REGION, now),
            )
            new_pts = amount
        else:
            conn.execute(
                "UPDATE users SET points = points + ? WHERE user_id = ?",
                (amount, target_user_id),
            )
            new_pts = int(row["points"]) + amount
        conn.execute(
            "INSERT INTO ledger(user_id, delta, reason, created_at) VALUES(?, ?, ?, ?)",
            (target_user_id, amount, reason, now),
        )
    return True, new_pts


def charge_points(user_id: int, amount: int, reason: str = "account_order") -> tuple[bool, int]:
    amount = int(amount)
    if amount <= 0:
        return True, get_points(user_id)
    now = time.time()
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT points FROM users WHERE user_id = ?", (user_id,)).fetchone()
        cur_pts = int(row["points"]) if row else 0
        if cur_pts < amount:
            return False, cur_pts
        conn.execute("UPDATE users SET points = points - ? WHERE user_id = ?", (amount, user_id))
        conn.execute(
            "INSERT INTO ledger(user_id, delta, reason, created_at) VALUES(?, ?, ?, ?)",
            (user_id, -amount, reason, now),
        )
        return True, cur_pts - amount


def refund_points(user_id: int, amount: int, reason: str = "failed_generation_refund") -> int:
    amount = int(amount)
    if amount <= 0:
        return get_points(user_id)
    now = time.time()
    with get_conn() as conn:
        conn.execute("UPDATE users SET points = points + ? WHERE user_id = ?", (amount, user_id))
        conn.execute(
            "INSERT INTO ledger(user_id, delta, reason, created_at) VALUES(?, ?, ?, ?)",
            (user_id, amount, reason, now),
        )
        row = conn.execute("SELECT points FROM users WHERE user_id = ?", (user_id,)).fetchone()
        return int(row["points"]) if row else 0


def create_point_code(points: int, max_uses: int, created_by: int, custom_code: str = "") -> tuple[bool, str]:
    points = int(points)
    max_uses = int(max_uses)
    if points <= 0 or points > 1_000_000:
        return False, "عدد النقاط يجب أن يكون بين 1 و 1,000,000."
    if max_uses <= 0 or max_uses > 100_000:
        return False, "عدد مرات الاستخدام يجب أن يكون بين 1 و 100,000."

    clean_custom = re.sub(r"[^A-Z0-9_-]", "", (custom_code or "").strip().upper())
    code = clean_custom if len(clean_custom) >= 3 else f"PTS-{secrets.token_hex(3).upper()}"

    try:
        with get_conn() as conn:
            conn.execute(
                """INSERT INTO point_codes(code, points, max_uses, uses, created_by, created_at, active)
                   VALUES(?, ?, ?, 0, ?, ?, 1)""",
                (code, points, max_uses, created_by, time.time()),
            )
        return True, code
    except sqlite3.IntegrityError:
        return False, f"الكود `{code}` موجود مسبقاً."


def redeem_point_code(user_id: int, raw_code: str) -> tuple[bool, str, int]:
    code = re.sub(r"[^A-Z0-9_-]", "", (raw_code or "").strip().upper())
    if not code:
        return False, "يرجى إرسال كود صالح.", 0

    now = time.time()
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        cp = conn.execute("SELECT * FROM point_codes WHERE code = ? AND active = 1", (code,)).fetchone()
        if not cp:
            return False, "الكود غير صحيح أو غير مفعل.", 0
        if int(cp["uses"]) >= int(cp["max_uses"]):
            return False, "تم استهلاك هذا الكود بالكامل.", 0
        claimed = conn.execute(
            "SELECT 1 FROM code_claims WHERE code = ? AND user_id = ?", (code, user_id)
        ).fetchone()
        if claimed:
            return False, "لقد استخدمت هذا الكود من قبل.", 0

        pts = int(cp["points"])
        conn.execute("INSERT INTO code_claims(code, user_id, claimed_at) VALUES(?, ?, ?)", (code, user_id, now))
        conn.execute("UPDATE point_codes SET uses = uses + 1 WHERE code = ?", (code,))
        conn.execute("UPDATE users SET points = points + ? WHERE user_id = ?", (pts, user_id))
        conn.execute(
            "INSERT INTO ledger(user_id, delta, reason, created_at) VALUES(?, ?, ?, ?)",
            (user_id, pts, f"redeem:{code}", now),
        )
        row = conn.execute("SELECT points FROM users WHERE user_id = ?", (user_id,)).fetchone()
        return True, f"تم إضافة +{pts} نقطة إلى رصيدك!", int(row["points"]) if row else pts


def store_stats() -> dict:
    with get_conn() as conn:
        users_cnt = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        pts_sum = conn.execute("SELECT COALESCE(SUM(points), 0) AS s FROM users").fetchone()["s"]
        codes_cnt = conn.execute("SELECT COUNT(*) AS c FROM point_codes WHERE active = 1").fetchone()["c"]
        banned_cnt = conn.execute("SELECT COUNT(*) AS c FROM users WHERE is_banned = 1").fetchone()["c"]
        ch_cnt = conn.execute("SELECT COUNT(*) AS c FROM required_channels").fetchone()["c"]
        admins_cnt = conn.execute("SELECT COUNT(*) AS c FROM admins").fetchone()["c"]
    return {
        "users": users_cnt,
        "total_points": pts_sum,
        "active_codes": codes_cnt,
        "banned": banned_cnt,
        "channels": ch_cnt,
        "admins": admins_cnt,
    }


init_store_db()


# =====================================================
#  إضافات: عجلة الحظ، الأيام المتتالية، المتصدرون
#  (تعتمد على جدول ledger الموجود، بدون تغيير قاعدة البيانات)
# =====================================================
WHEEL_PRIZES = [0, 1, 2, 3, 5, 10]
WHEEL_WEIGHTS = [20, 30, 25, 13, 9, 3]  # نسبة كل جائزة من 100
STREAK_BONUS_EVERY = 7
STREAK_BONUS_POINTS = 5


def spin_wheel(user_id: int) -> tuple:
    """(True, الجائزة, الرصيد) أو (False, الوقت المتبقي, الرصيد)."""
    now = time.time()
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT points FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if not row:
            return False, "24h 0m", 0
        last = conn.execute(
            "SELECT MAX(created_at) AS t FROM ledger WHERE user_id = ? AND reason = 'wheel'", (user_id,)
        ).fetchone()["t"]
        if last and now - last < DAILY_GIFT_COOLDOWN_SEC:
            rem = int(DAILY_GIFT_COOLDOWN_SEC - (now - last))
            return False, f"{rem // 3600}h {rem % 3600 // 60}m", int(row["points"])
        prize = secrets.SystemRandom().choices(WHEEL_PRIZES, weights=WHEEL_WEIGHTS)[0]
        conn.execute("UPDATE users SET points = points + ? WHERE user_id = ?", (prize, user_id))
        conn.execute(
            "INSERT INTO ledger(user_id, delta, reason, created_at) VALUES(?, ?, 'wheel', ?)",
            (user_id, prize, now),
        )
        return True, prize, int(row["points"]) + prize


def daily_streak(user_id: int) -> int:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT created_at FROM ledger WHERE user_id = ? AND reason = 'daily_gift' ORDER BY created_at DESC",
            (user_id,),
        ).fetchall()
    streak, previous = 0, time.time()
    for r in rows:
        if previous - r["created_at"] >= 2 * DAILY_GIFT_COOLDOWN_SEC:
            break
        streak, previous = streak + 1, r["created_at"]
    return streak


def award_streak_bonus(user_id: int) -> int:
    """تُستدعى بعد نجاح الهدية اليومية فقط."""
    streak = daily_streak(user_id)
    if not streak or streak % STREAK_BONUS_EVERY:
        return 0
    refund_points(user_id, STREAK_BONUS_POINTS, "streak_bonus")
    return STREAK_BONUS_POINTS


_NET_SPENT = "SUM(-l.delta)"
_ORDER_ROWS = "(l.reason LIKE 'order:%' OR l.reason LIKE 'refund_failed:%')"


def generated_count(user_id: int) -> int:
    with get_conn() as conn:
        row = conn.execute(
            f"SELECT {_NET_SPENT} AS s FROM ledger l WHERE l.user_id = ? AND {_ORDER_ROWS}", (user_id,)
        ).fetchone()
    return int(row["s"] or 0) // POINTS_PER_ACCOUNT


def top_creators(limit: int = 10) -> list:
    with get_conn() as conn:
        rows = conn.execute(
            f"""SELECT u.full_name AS name, {_NET_SPENT} AS s
                FROM ledger l JOIN users u ON u.user_id = l.user_id
                WHERE u.is_banned = 0 AND {_ORDER_ROWS}
                GROUP BY l.user_id HAVING s > 0 ORDER BY s DESC LIMIT ?""",
            (limit,),
        ).fetchall()
    return [(r["name"], int(r["s"]) // POINTS_PER_ACCOUNT) for r in rows]
