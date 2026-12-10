"""Saytga kirishlar statistikasi: hozir onlayn, bugun, shu oy, kunlar bo'yicha.

Tashqi servis (Google Analytics va h.k.) ishlatilmaydi — hammasi o'z bazamizda.
Mehmonning IP manzili ochiq saqlanmaydi: (maxfiy kalit + oy + IP + brauzer) xeshi.
Har oy xesh almashadi, shuning uchun bir odamni oyma-oy kuzatib bo'lmaydi.
Ro'yxatdan o'tgan foydalanuvchi "u<id>" bilan hisoblanadi (telefon va kompyuter — bitta odam).
Botlar, statik fayllar, holat so'rovlari va admin sahifalari hisobga olinmaydi.
"""
import hashlib
import threading
import time
from datetime import datetime, timedelta

from . import db

ONLINE_SEC = 300          # oxirgi 5 daqiqada sahifa ochgan = onlayn
WRITE_EVERY = 30          # bir mehmon uchun bazaga ko'pi bilan 30 soniyada bir marta yoziladi
KEEP_DAYS = 400

BOT_WORDS = ("bot", "crawl", "spider", "slurp", "curl", "wget", "python", "httpx", "aiohttp", "go-http", "java/",
             "headless", "lighthouse", "monitor", "uptime", "preview", "facebookexternalhit", "telegram", "whatsapp",
             "okhttp", "scrapy", "postman", "insomnia")
SKIP_PREFIX = ("/static/", "/job/", "/admin", "/favicon", "/robots", "/sitemap", "/_", "/health")

_last = {}
_lock = threading.Lock()
_salt = None


def _secret():
    global _salt
    if _salt is None:
        _salt = db.secret_key()
    return _salt


def is_bot(ua: str) -> bool:
    ua = (ua or "").lower()
    return not ua or any(w in ua for w in BOT_WORDS)


def visitor_id(uid, ip, ua, month):
    if uid:
        return f"u{int(uid)}"
    raw = f"{_secret()}|{month}|{ip}|{ua}".encode("utf-8", "ignore")
    return "g" + hashlib.sha256(raw).hexdigest()[:16]


def track(request, response, ip):
    """Middleware'dan chaqiriladi. Hech qachon xato chiqarmaydi."""
    try:
        if request.method != "GET" or response.status_code >= 400:
            return
        path = request.url.path
        if path.startswith(SKIP_PREFIX) or "/f/" in path:
            return
        if not (response.headers.get("content-type") or "").startswith("text/html"):
            return
        ua = request.headers.get("user-agent", "")
        if is_bot(ua):
            return
        uid = None
        try:
            uid = request.session.get("uid")
        except Exception:
            pass
        now_dt = datetime.now()
        day = now_dt.strftime("%Y-%m-%d")
        vid = visitor_id(uid, ip, ua[:200], day[:7])
        t = time.time()
        key = (day, vid)
        with _lock:
            if t - _last.get(key, 0) < WRITE_EVERY:
                return
            _last[key] = t
            if len(_last) > 20000:
                _last.clear()
        db.ex("""INSERT INTO visits(day, vid, uid, first, last, hits) VALUES(?,?,?,?,?,1)
                 ON CONFLICT(day, vid) DO UPDATE SET last=excluded.last, hits=hits+1,
                 uid=COALESCE(excluded.uid, uid)""", (day, vid, uid, t, t))
    except Exception:
        pass


# Hisoblagich qo'shilgunga qadar bo'lgan kunlar: ro'yxatdan o'tgan foydalanuvchilarning
# bazadagi izlaridan tiklanadi (kirish, deklaratsiya, AI so'rovi, to'lov, murojaat, ro'yxatdan o'tish).
# Mehmonlar (ro'yxatdan o'tmaganlar) uchun eski ma'lumot yo'q — ular faqat hisoblagich yoqilgandan keyin sanaladi.
HISTORY_SOURCES = (
    "SELECT actor_id uid, created t FROM audit WHERE actor_id IS NOT NULL",
    "SELECT user_id uid, created t FROM jobs",
    "SELECT user_id uid, created t FROM usage",
    "SELECT id uid, created t FROM users",
    "SELECT user_id uid, created t FROM payments",
    "SELECT user_id uid, created t FROM tickets",
    "SELECT author_id uid, created t FROM ticket_msgs",
    "SELECT user_id uid, created t FROM companies",
)


def backfill():
    """Bir marta ishlaydi: eski faollikdan kunlik kirishlarni tiklaydi."""
    if db.get_setting("visits_backfill_v1"):
        return 0
    seen = {}
    for sql in HISTORY_SOURCES:
        try:
            rows = db.q(sql, ())
        except Exception:
            continue
        for r in rows:
            uid, t = r["uid"], (r["t"] or "")[:19]
            if not uid or len(t) < 10:
                continue
            try:
                ts = datetime.strptime(t, "%Y-%m-%d %H:%M:%S").timestamp() if len(t) == 19 else \
                    datetime.strptime(t[:10], "%Y-%m-%d").timestamp()
            except ValueError:
                continue
            key = (t[:10], uid)
            a, b = seen.get(key, (ts, ts))
            seen[key] = (min(a, ts), max(b, ts))
    for (day, uid), (a, b) in seen.items():
        db.ex("""INSERT INTO visits(day, vid, uid, first, last, hits) VALUES(?,?,?,?,?,1)
                 ON CONFLICT(day, vid) DO UPDATE SET first=MIN(first, excluded.first), last=MAX(last, excluded.last)""",
              (day, f"u{int(uid)}", int(uid), a, b))
    db.set_setting("visits_backfill_v1", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    return len(seen)


def cleanup():
    old = (datetime.now() - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    db.ex("DELETE FROM visits WHERE day < ?", (old,))


NOT_ADMIN = "(v.uid IS NULL OR v.uid NOT IN (SELECT id FROM users WHERE role='admin'))"


def stats(days=30):
    now_dt = datetime.now()
    today = now_dt.strftime("%Y-%m-%d")
    yday = (now_dt - timedelta(days=1)).strftime("%Y-%m-%d")
    month = now_dt.strftime("%Y-%m")
    t = time.time()

    def one(sql, args):
        r = db.q(sql, args, one=True)
        return {"n": r["n"] or 0, "u": r["u"] or 0}

    online = one(f"""SELECT COUNT(DISTINCT v.vid) n, COUNT(DISTINCT v.uid) u FROM visits v
                     WHERE v.day IN (?,?) AND v.last >= ? AND {NOT_ADMIN}""", (today, yday, t - ONLINE_SEC))
    day = one(f"SELECT COUNT(*) n, COUNT(DISTINCT v.uid) u FROM visits v WHERE v.day=? AND {NOT_ADMIN}", (today,))
    mon = one(f"""SELECT COUNT(DISTINCT v.vid) n, COUNT(DISTINCT v.uid) u FROM visits v
                  WHERE v.day LIKE ? AND {NOT_ADMIN}""", (month + "%",))
    start = (now_dt - timedelta(days=days - 1)).strftime("%Y-%m-%d")
    rows = {r["day"]: r for r in db.q(f"""SELECT v.day, COUNT(*) n, COUNT(v.uid) u FROM visits v
                                          WHERE v.day >= ? AND {NOT_ADMIN} GROUP BY v.day""", (start,))}
    daily = []
    for i in range(days):
        d = (now_dt - timedelta(days=days - 1 - i)).strftime("%Y-%m-%d")
        r = rows.get(d)
        daily.append({"day": d, "n": r["n"] if r else 0, "u": r["u"] if r else 0})
    peak = max([x["n"] for x in daily] + [1])
    recent = db.q("""SELECT us.id, us.login, us.name, MAX(v.last) last FROM visits v JOIN users us ON us.id=v.uid
                     WHERE us.role!='admin' GROUP BY us.id ORDER BY last DESC LIMIT 15""")
    recent = [dict(r, ago=_ago(t - r["last"])) for r in recent]
    total = one(f"SELECT COUNT(DISTINCT v.vid) n, COUNT(DISTINCT v.uid) u FROM visits v WHERE {NOT_ADMIN}", ())
    first = db.q(f"SELECT MIN(v.day) d FROM visits v WHERE {NOT_ADMIN}", (), one=True)["d"]
    months = db.q(f"""SELECT substr(v.day,1,7) m, COUNT(DISTINCT v.vid) n, COUNT(DISTINCT v.uid) u,
                             COUNT(DISTINCT v.day) days FROM visits v WHERE {NOT_ADMIN}
                      GROUP BY m ORDER BY m DESC""", ())
    since = db.get_setting("visits_backfill_v1") or ""
    return {"online": online, "today": day, "month": mon, "daily": daily, "peak": peak, "recent": recent,
            "total": total, "first": first, "months": months, "guests_since": since[:10]}


def _ago(sec):
    sec = int(max(0, sec))
    if sec < 300:
        return ("hozir onlayn", "сейчас онлайн")
    if sec < 3600:
        return (f"{sec // 60} daqiqa oldin", f"{sec // 60} мин назад")
    if sec < 86400:
        return (f"{sec // 3600} soat oldin", f"{sec // 3600} ч назад")
    return (f"{sec // 86400} kun oldin", f"{sec // 86400} дн назад")
