"""SQLite bazasi: foydalanuvchilar, kompaniyalar, hujjatlar, ishlar, xarajat, reestr."""
import hashlib
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.environ.get("AIS_DATA") or os.path.join(BASE, "data")   # testlar alohida papkada ishlaydi
UPLOADS = os.path.join(DATA, "uploads")
OUTPUTS = os.path.join(DATA, "outputs")
DB_PATH = os.path.join(DATA, "ais.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, login TEXT UNIQUE NOT NULL, name TEXT, pass_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'user', plan TEXT NOT NULL DEFAULT 'Bepul',
  monthly_limit INTEGER NOT NULL DEFAULT 5, daily_limit INTEGER NOT NULL DEFAULT 3,
  active INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS companies(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, name TEXT NOT NULL, inn TEXT,
  template_json TEXT, template_src TEXT, notes TEXT, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS company_docs(
  id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL, kind TEXT NOT NULL, title TEXT,
  path TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, company_id INTEGER, module TEXT NOT NULL,
  status TEXT NOT NULL, files_json TEXT, ai_json TEXT, decl_json TEXT, result_json TEXT,
  xml_path TEXT, ais_status TEXT, error TEXT, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS usage(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, job_id INTEGER, model TEXT,
  in_tok INTEGER, out_tok INTEGER, cache_tok INTEGER, cost_usd REAL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reestr(
  id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL, hs TEXT, regime TEXT, descr TEXT,
  price_cur REAL, cur TEXT, price_usd REAL, unit TEXT, disp TEXT, origin TEXT,
  post TEXT, date TEXT, number TEXT, item_no INTEGER, method TEXT, mxik TEXT,
  ais_status TEXT, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS tickets(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, job_id INTEGER, subject TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'yangi', grant_until TEXT, created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ticket_msgs(
  id INTEGER PRIMARY KEY, ticket_id INTEGER NOT NULL, author_id INTEGER NOT NULL, is_admin INTEGER NOT NULL DEFAULT 0,
  text TEXT, file_path TEXT, file_name TEXT, internal INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS payments(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, plan TEXT NOT NULL, months INTEGER NOT NULL, amount INTEGER NOT NULL,
  method TEXT, note TEXT, file_path TEXT, status TEXT NOT NULL DEFAULT 'kutilmoqda', admin_note TEXT,
  created TEXT NOT NULL, decided TEXT);
CREATE TABLE IF NOT EXISTS verifications(
  id INTEGER PRIMARY KEY, phone TEXT NOT NULL, purpose TEXT NOT NULL, request_id TEXT, cost REAL, ok INTEGER NOT NULL DEFAULT 0,
  ip TEXT, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS company_templates(
  id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL, regime TEXT NOT NULL, template_json TEXT NOT NULL,
  template_src TEXT, created TEXT NOT NULL, UNIQUE(company_id, regime));
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY, actor_id INTEGER, actor TEXT, action TEXT NOT NULL, object TEXT, owner_id INTEGER,
  reason TEXT, created TEXT NOT NULL);
"""

MIGRATIONS = [
    "ALTER TABLE users ADD COLUMN oferta_ver TEXT",
    "ALTER TABLE users ADD COLUMN oferta_at TEXT",
    "CREATE TABLE IF NOT EXISTS soliq_cache(inn TEXT PRIMARY KEY, data TEXT, fetched TEXT)",
    "ALTER TABLE companies ADD COLUMN req_json TEXT",
    "ALTER TABLE company_docs ADD COLUMN number TEXT",
    "ALTER TABLE company_docs ADD COLUMN amount REAL",
    "ALTER TABLE company_docs ADD COLUMN currency TEXT",
    "ALTER TABLE company_docs ADD COLUMN valid_until TEXT",
    "ALTER TABLE users ADD COLUMN totp_secret TEXT",
    "ALTER TABLE users ADD COLUMN totp_backup TEXT",
    "ALTER TABLE users ADD COLUMN plan_until TEXT",
    "ALTER TABLE jobs ADD COLUMN ais_reg TEXT",
    "ALTER TABLE jobs ADD COLUMN ais_date TEXT",
    "ALTER TABLE reestr ADD COLUMN ais_reg TEXT",
    "ALTER TABLE users ADD COLUMN phone TEXT",
    "ALTER TABLE users ADD COLUMN phone_verified INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE users ADD COLUMN org TEXT",
    "ALTER TABLE jobs ADD COLUMN regime TEXT",
    "ALTER TABLE company_docs ADD COLUMN code44 TEXT",
    "ALTER TABLE company_docs ADD COLUMN doc_date TEXT",
    "ALTER TABLE users ADD COLUMN profile_json TEXT",
    "ALTER TABLE company_docs ADD COLUMN note TEXT",
    """CREATE TABLE IF NOT EXISTS visits(day TEXT NOT NULL, vid TEXT NOT NULL, uid INTEGER, first REAL NOT NULL,
       last REAL NOT NULL, hits INTEGER NOT NULL DEFAULT 1, PRIMARY KEY(day, vid))""",
    "CREATE INDEX IF NOT EXISTS visits_last ON visits(last)",
    """CREATE TABLE IF NOT EXISTS cf_daily(day TEXT PRIMARY KEY, uniques INTEGER, requests INTEGER, pageviews INTEGER,
       bytes INTEGER, cached INTEGER, threats INTEGER, fetched TEXT)""",
]


def backup(force=False):
    """Kunlik zaxira nusxa: data/backups/ais_YYYY-MM-DD.db, oxirgi 14 tasi saqlanadi."""
    folder = os.path.join(DATA, "backups")
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, f"ais_{datetime.now():%Y-%m-%d}.db")
    if os.path.exists(target) and not force:
        return None
    src = sqlite3.connect(DB_PATH)
    dst = sqlite3.connect(target)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    old = sorted(f for f in os.listdir(folder) if f.startswith("ais_") and f.endswith(".db"))
    for f in old[:-14]:
        os.remove(os.path.join(folder, f))
    return target


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def init():
    for d in (DATA, UPLOADS, OUTPUTS):
        os.makedirs(d, exist_ok=True)
    with conn() as c:
        try:                                    # WAL: bir vaqtda ko'p o'quvchi + bitta yozuvchi, bir-birini to'smaydi
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
        except sqlite3.OperationalError:
            pass
        c.executescript(SCHEMA)
        for m in MIGRATIONS:
            try:
                c.execute(m)
            except sqlite3.OperationalError:
                pass
    _free_trial_v1()
    try:
        backup()
    except Exception:
        pass


def _free_trial_v1():
    """Bir martalik: bepul tarif oyiga 10 ta emas — jami 5 ta sinov amali."""
    if get_setting("free_trial_v1"):
        return
    try:
        cfg = json.loads(get_setting("plans_cfg") or "{}")
    except json.JSONDecodeError:
        cfg = {}
    if cfg:
        cfg.setdefault(FREE_PLAN, {}).update({"month": 5, "day": 5})
        set_setting("plans_cfg", json.dumps(cfg, ensure_ascii=False))
    ex("UPDATE users SET monthly_limit=5, daily_limit=5 WHERE plan=? AND role!='admin'", (FREE_PLAN,))
    set_setting("free_trial_v1", "1")


@contextmanager
def conn():
    # Ko'p foydalanuvchi bir vaqtda: kutish 15 s («database is locked» o'rniga navbat), WAL — o'qish yozishni to'smaydi
    c = sqlite3.connect(DB_PATH, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA busy_timeout=15000")
    try:
        yield c
        c.commit()
    finally:
        c.close()


def q(sql, args=(), one=False):
    with conn() as c:
        cur = c.execute(sql, args)
        rows = cur.fetchall()
        return (rows[0] if rows else None) if one else rows


def ex(sql, args=()):
    with conn() as c:
        cur = c.execute(sql, args)
        return cur.lastrowid


# --- parollar ---
def hash_pw(pw: str) -> str:
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex()
    return f"{salt}${h}"


def check_pw(pw: str, stored: str) -> bool:
    salt, h = stored.split("$", 1)
    return secrets.compare_digest(hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex(), h)


# --- sozlamalar ---
def get_setting(key, default=None):
    r = q("SELECT value FROM settings WHERE key=?", (key,), one=True)
    return r["value"] if r else default


def set_setting(key, value):
    ex("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def secret_key() -> str:
    k = get_setting("secret_key")
    if not k:
        k = secrets.token_hex(32)
        set_setting("secret_key", k)
    return k


FREE_PLAN = "Bepul"   # bepul tarif = bir martalik sinov: amallar umrbod hisoblanadi, har oy yangilanmaydi


def month_usage(user_id: int, plan: str = "") -> dict:
    m = datetime.now().strftime("%Y-%m")
    d = datetime.now().strftime("%Y-%m-%d")
    jobs_m = q("SELECT COUNT(*) n FROM jobs WHERE user_id=? AND created LIKE ? AND status!='xato'", (user_id, m + "%"), one=True)["n"]
    jobs_d = q("SELECT COUNT(*) n FROM jobs WHERE user_id=? AND created LIKE ? AND status!='xato'", (user_id, d + "%"), one=True)["n"]
    cost = q("SELECT COALESCE(SUM(cost_usd),0) s FROM usage WHERE user_id=? AND created LIKE ?", (user_id, m + "%"), one=True)["s"]
    trial = plan == FREE_PLAN
    if trial:
        jobs_m = q("SELECT COUNT(*) n FROM jobs WHERE user_id=? AND status!='xato'", (user_id,), one=True)["n"]
    return {"month": jobs_m, "day": jobs_d, "cost": cost, "trial": trial}


def jload(s, default=None):
    return json.loads(s) if s else default


def audit(actor, action, obj="", owner_id=None, reason=""):
    ex("INSERT INTO audit(actor_id,actor,action,object,owner_id,reason,created) VALUES(?,?,?,?,?,?,?)",
       (actor["id"] if actor else None, (actor["login"] if actor else "tizim"), action, obj, owner_id, reason, now()))
