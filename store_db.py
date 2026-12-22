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
            is_banned INTEGER NOT NULL DEFAULT 0,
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
        if "is_banned" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN is_banned INTEGER NOT NULL DEFAULT 0")


def ensure_user(user_id: int, username: str = "", full_name: str = "") -> dict:
    now = time.time()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if not row:
            conn.execute(
                """INSERT INTO users(user_id, username, full_name, points, custom_prefix, region, is_banned, created_at)
                   VALUES(?, ?, ?, 0, ?, ?, 0, ?)""",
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
                """INSERT INTO users(user_id, username, full_name, points, custom_prefix, region, is_banned, created_at)
                   VALUES(?, '', '', 0, ?, ?, ?, ?)""",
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
    clean = re.sub(r"[^A-Za-z0-9_-]", "", (prefix or "").strip())[:14]
    if not clean:
        clean = DEFAULT_PREFIX
    with get_conn() as conn:
        conn.execute("UPDATE users SET custom_prefix = ? WHERE user_id = ?", (clean, user_id))
    return clean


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
                """INSERT INTO users(user_id, username, full_name, points, custom_prefix, region, is_banned, created_at)
                   VALUES(?, '', '', ?, ?, ?, 0, ?)""",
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
    return {"users": users_cnt, "total_points": pts_sum, "active_codes": codes_cnt, "banned": banned_cnt}


init_store_db()
