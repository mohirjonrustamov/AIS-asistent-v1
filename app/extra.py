"""3-bosqich: 2 bosqichli kirish, Telegram, obuna/to'lovlar, AIS natijasi, fon vazifalari."""
import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import struct
import threading
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

from fastapi import File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from . import db
from .main import _ip, app, flash, login_blocked, login_failed, render, save_uploads, user

# ================================================================== tariflar
# Narx: UZS/oy. month/day — amallar soni (deklaratsiya, tekshiruv, TN VED, tranzit — har biri 1 amal).
# companies: kompaniya yacheykalari soni (0 = cheklanmagan).
PLANS_DEFAULT = {
    "Bepul": {"price": 0, "month": 5, "day": 5, "companies": 1},   # bir martalik sinov: jami 5 amal (oylik emas)
    "Standart": {"price": 199000, "month": 150, "day": 25, "companies": 10},
    "Pro": {"price": 490000, "month": 450, "day": 60, "companies": 0},
    "Korporativ": {"price": 390000, "month": 350, "day": 50, "companies": 0},
}
PLAN_ORDER = ["Bepul", "Standart", "Pro", "Korporativ"]
YEAR_DISCOUNT = 0   # 12 oylik to'lovga chegirma, % (olib tashlandi: og'ir hujjatlarda ham kamida 30% foyda)


def plans_cfg():
    try:
        cfg = json.loads(db.get_setting("plans_cfg") or "{}")
    except json.JSONDecodeError:
        cfg = {}
    out = {}
    for k, v in PLANS_DEFAULT.items():
        out[k] = {**v, **(cfg.get(k) or {})}
    return out


def show_prices():
    return db.get_setting("show_prices") == "1"


def period_amount(plan, months):
    p = plans_cfg()[plan]["price"] * months
    return int(round(p * (100 - YEAR_DISCOUNT) / 100, -3)) if months >= 12 and YEAR_DISCOUNT else p


def add_months(d, n):
    import calendar
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def apply_plan(uid, plan, until=None):
    c = plans_cfg()[plan]
    db.ex("UPDATE users SET plan=?, monthly_limit=?, daily_limit=?, plan_until=? WHERE id=?",
          (plan, c["month"], c["day"], until, uid))


def expire_if_needed(u):
    """Obuna muddati o'tgan bo'lsa — Bepul tarifga o'tkazadi. Yangilangan foydalanuvchini qaytaradi."""
    if u["role"] == "admin" or not u["plan_until"] or u["plan"] == "Bepul":
        return u, False
    if u["plan_until"] < date.today().isoformat():
        apply_plan(u["id"], "Bepul", None)
        db.audit(None, "obuna tugadi", u["login"], u["id"], f"{u['plan']} → Bepul")
        return db.q("SELECT * FROM users WHERE id=?", (u["id"],), one=True), True
    return u, False


def company_limit_ok(u):
    if u["role"] == "admin":
        return True
    lim = plans_cfg().get(u["plan"], {}).get("companies", 0)
    if not lim:
        return True
    n = db.q("SELECT COUNT(*) n FROM companies WHERE user_id=?", (u["id"],), one=True)["n"]
    return n < lim


# ================================================================== Telegram
def _tg(method, data=None, files=None, timeout=20):
    token = db.get_setting("tg_token")
    if not token:
        return None
    url = f"https://api.telegram.org/bot{token}/{method}"
    if files:
        boundary = secrets.token_hex(12)
        body = b""
        for k, v in (data or {}).items():
            body += f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        for k, (fname, content) in files.items():
            body += (f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{fname}"\r\n'
                     f'Content-Type: application/octet-stream\r\n\r\n').encode() + content + b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        req = urllib.request.Request(url, data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    else:
        req = urllib.request.Request(url, data=urllib.parse.urlencode(data or {}).encode())
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def notify(text, event="other"):
    """Adminga Telegram xabari (fon oqimida — sahifa kutmaydi)."""
    if not (db.get_setting("tg_token") and db.get_setting("tg_chat")):
        return
    if db.get_setting(f"tg_ev_{event}", "1") != "1":
        return

    def run():
        try:
            _tg("sendMessage", {"chat_id": db.get_setting("tg_chat"), "text": "AIS asistent\n" + text,
                                "disable_web_page_preview": "true"})
        except Exception:
            pass
    threading.Thread(target=run, daemon=True).start()


def tg_backup_now():
    """Bazaning tozalangan nusxasi (API kalit, maxfiy kalitlarsiz) Telegram'ga."""
    path = db.backup(force=True)
    tmp = path + ".tg"
    src, dst = sqlite3.connect(path), sqlite3.connect(tmp)
    with dst:
        src.backup(dst)
    src.close()
    dst.execute("DELETE FROM settings WHERE key IN ('api_key','secret_key','tg_token','gw_token','soliq_key','cf_token')")
    dst.commit()
    dst.execute("VACUUM")
    dst.close()
    with open(tmp, "rb") as f:
        content = f.read()
    os.remove(tmp)
    res = _tg("sendDocument", {"chat_id": db.get_setting("tg_chat"),
                               "caption": f"AIS asistent zaxira nusxa {datetime.now():%Y-%m-%d %H:%M}"},
              files={"document": (f"ais_{datetime.now():%Y%m%d}.db", content)}, timeout=120)
    db.set_setting("tg_backup_last", date.today().isoformat())
    return res


# ================================================================== fon vazifalari
_started = False


def _daily():
    today = date.today().isoformat()
    try:
        db.backup()
    except Exception:
        pass
    if db.get_setting("tg_backup") == "1" and db.get_setting("tg_backup_last") != today and db.get_setting("tg_chat"):
        try:
            tg_backup_now()
        except Exception:
            pass
    try:                                   # AIS Deklarant bazasi yangilangan bo'lsa — nusxani yangilash
        from . import aisdb
        src = os.path.join(aisdb.src_dir(), "data.gs")
        dst = os.path.join(aisdb.AIS_DIR, "data.gs")
        if os.path.exists(src) and (not os.path.exists(dst) or os.path.getmtime(src) > os.path.getmtime(dst) + 60):
            aisdb.refresh()
    except Exception:
        pass
    if db.get_setting("daily_last") != today:
        db.set_setting("daily_last", today)
        for u in db.q("SELECT * FROM users WHERE plan_until IS NOT NULL AND plan!='Bepul' AND role!='admin'"):
            expire_if_needed(u)
        soon = (date.today() + timedelta(days=3)).isoformat()
        rows = db.q("SELECT login, plan, plan_until FROM users WHERE plan_until IS NOT NULL AND plan_until<=? AND plan_until>=? AND plan!='Bepul'",
                    (soon, today))
        if rows:
            notify("Obunasi 3 kun ichida tugaydi:\n" + "\n".join(f"• {r['login']} — {r['plan']} ({r['plan_until']})" for r in rows), "plan")


def _loop():
    while True:
        try:
            _daily()
        except Exception:
            pass
        time.sleep(1800)


def _start_bg():
    global _started
    if not _started and not os.environ.get("AIS_NO_BG"):
        _started = True
        threading.Thread(target=lambda: (time.sleep(20), _loop()), daemon=True).start()


_start_bg()


# ================================================================== 2 bosqichli kirish (TOTP)
def totp(secret, t=None, step=30, digits=6):
    key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8))
    counter = int((t if t is not None else time.time()) // step)
    h = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    code = (struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code).zfill(digits)


def totp_ok(secret, code):
    code = (code or "").replace(" ", "").strip()
    if not (code.isdigit() and len(code) == 6):
        return False
    now = time.time()
    return any(hmac.compare_digest(totp(secret, now + d * 30), code) for d in (-1, 0, 1))


def _hash_code(c):
    return hashlib.sha256(c.replace("-", "").upper().encode()).hexdigest()


def backup_code_use(u, code):
    codes = json.loads(u["totp_backup"] or "[]")
    h = _hash_code(code or "")
    if h in codes:
        codes.remove(h)
        db.ex("UPDATE users SET totp_backup=? WHERE id=?", (json.dumps(codes), u["id"]))
        return True
    return False


@app.get("/login/2fa", response_class=HTMLResponse)
def login_2fa_page(request: Request):
    if not request.session.get("pending_uid"):
        return RedirectResponse("/login", 303)
    return render(request, "login_2fa.html")


@app.post("/login/2fa")
def login_2fa(request: Request, code: str = Form(...)):
    uid, t0 = request.session.get("pending_uid"), request.session.get("pending_t", 0)
    if not uid or time.time() - t0 > 300:
        request.session.clear()
        flash(request, "Vaqt tugadi, qaytadan kiring", "err")
        return RedirectResponse("/login", 303)
    u = db.q("SELECT * FROM users WHERE id=? AND active=1", (uid,), one=True)
    key = f"{u['login'] if u else uid}#2fa"
    if not u or login_blocked(request, key):
        request.session.clear()
        flash(request, "Juda ko'p xato urinish. 15 daqiqadan keyin qayta urinib ko'ring.", "err")
        return RedirectResponse("/login", 303)
    if totp_ok(u["totp_secret"], code) or backup_code_use(u, code):
        request.session.clear()
        request.session["uid"] = u["id"]
        db.audit(u, "kirdi (2FA)", "", u["id"], _ip(request))
        return RedirectResponse("/kabinet", 303)
    login_failed(request, key)
    db.audit(None, "2FA kod xato", u["login"], u["id"], _ip(request))
    flash(request, "Kod noto'g'ri", "err")
    return RedirectResponse("/login/2fa", 303)


# ================================================================== Akkaunt: parol va 2FA
@app.get("/account", response_class=HTMLResponse)
def account(request: Request):
    u = user(request)
    new_secret = request.session.get("totp_new")
    uri = None
    if new_secret:
        uri = f"otpauth://totp/AIS%20asistent:{urllib.parse.quote(u['login'])}?secret={new_secret}&issuer=AIS%20asistent"
    codes = request.session.pop("backup_codes", None)
    left = len(json.loads(u["totp_backup"] or "[]")) if u["totp_secret"] else 0
    return render(request, "account.html", u, new_secret=new_secret, uri=uri, codes=codes, left=left,
                  key_spaced=" ".join(new_secret[i:i + 4] for i in range(0, len(new_secret), 4)) if new_secret else "")


@app.post("/account/password")
def account_password(request: Request, old: str = Form(...), new: str = Form(...), new2: str = Form(...)):
    u = user(request)
    if not db.check_pw(old, u["pass_hash"]):
        flash(request, "Joriy parol noto'g'ri", "err")
    elif new != new2:
        flash(request, "Yangi parollar bir xil emas", "err")
    elif len(new) < 8:
        flash(request, "Parol kamida 8 belgi bo'lsin", "err")
    else:
        db.ex("UPDATE users SET pass_hash=? WHERE id=?", (db.hash_pw(new), u["id"]))
        db.audit(u, "parolni o'zgartirdi", "", u["id"], _ip(request))
        flash(request, "Parol o'zgartirildi")
    return RedirectResponse("/account", 303)


@app.post("/account/2fa/start")
def account_2fa_start(request: Request):
    user(request)
    request.session["totp_new"] = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
    return RedirectResponse("/account", 303)


@app.post("/account/2fa/confirm")
def account_2fa_confirm(request: Request, code: str = Form(...)):
    u = user(request)
    sec = request.session.get("totp_new")
    if not sec or not totp_ok(sec, code):
        flash(request, "Kod noto'g'ri", "err")
        return RedirectResponse("/account", 303)
    codes = [f"{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}" for _ in range(8)]
    db.ex("UPDATE users SET totp_secret=?, totp_backup=? WHERE id=?", (sec, json.dumps([_hash_code(c) for c in codes]), u["id"]))
    request.session.pop("totp_new", None)
    request.session["backup_codes"] = codes
    db.audit(u, "2FA yoqdi", "", u["id"], _ip(request))
    flash(request, "Ikki bosqichli kirish yoqildi")
    return RedirectResponse("/account", 303)


@app.post("/account/2fa/off")
def account_2fa_off(request: Request, password: str = Form(...)):
    u = user(request)
    if not db.check_pw(password, u["pass_hash"]):
        flash(request, "Joriy parol noto'g'ri", "err")
        return RedirectResponse("/account", 303)
    db.ex("UPDATE users SET totp_secret=NULL, totp_backup=NULL WHERE id=?", (u["id"],))
    db.audit(u, "2FA o'chirdi", "", u["id"], _ip(request))
    flash(request, "Ikki bosqichli kirish o'chirildi")
    return RedirectResponse("/account", 303)


@app.post("/admin/users/{uid}/2fa-reset")
def admin_2fa_reset(request: Request, uid: int):
    me = user(request, admin=True)
    db.ex("UPDATE users SET totp_secret=NULL, totp_backup=NULL WHERE id=?", (uid,))
    db.audit(me, "2FA ni bekor qildi", f"#{uid}", uid)
    flash(request, "Saqlandi")
    return RedirectResponse("/admin", 303)


# ================================================================== Obuna va to'lov
@app.post("/plans/request")
async def plan_request(request: Request, plan: str = Form(...), months: int = Form(1), method: str = Form(""),
                       note: str = Form(""), file: UploadFile = File(None)):
    u = user(request)
    if plan not in ("Standart", "Pro") or months not in (1, 3, 6, 12):
        return RedirectResponse("/plans", 303)
    if db.q("SELECT id FROM payments WHERE user_id=? AND status='kutilmoqda'", (u["id"],), one=True):
        flash(request, "Sizda tekshirilayotgan so'rov bor", "err")
        return RedirectResponse("/plans", 303)
    amount = period_amount(plan, months)
    pid = db.ex("INSERT INTO payments(user_id,plan,months,amount,method,note,status,created) VALUES(?,?,?,?,?,?,?,?)",
                (u["id"], plan, months, amount, method[:40], note.strip()[:500], "kutilmoqda", db.now()))
    if file and file.filename:
        saved = await save_uploads([file], os.path.join(db.UPLOADS, "payments", f"p{pid}"))
        db.ex("UPDATE payments SET file_path=? WHERE id=?", (saved[0]["path"], pid))
    db.audit(u, "obuna so'radi", f"#{pid}", u["id"], f"{plan} × {months} oy, {amount:,} UZS".replace(",", " "))
    notify(f"Yangi to'lov so'rovi #{pid}\n{u['login']} ({u['name'] or ''}): {plan} × {months} oy = {amount:,} UZS\nUsul: {method}\n{note}".replace(",", " "), "pay")
    flash(request, "So'rov yuborildi. To'lov tasdiqlangach tarif yoqiladi.")
    return RedirectResponse("/plans", 303)


@app.get("/admin/billing", response_class=HTMLResponse)
def admin_billing(request: Request):
    u = user(request, admin=True)
    pays = db.q("""SELECT p.*, u.login, u.name, u.plan cur_plan, u.plan_until FROM payments p JOIN users u ON u.id=p.user_id
                   ORDER BY CASE p.status WHEN 'kutilmoqda' THEN 0 ELSE 1 END, p.id DESC LIMIT 200""")
    m = datetime.now().strftime("%Y-%m")
    cost = db.q("""SELECT j.module, COUNT(DISTINCT j.id) n, COALESCE(SUM(s.cost_usd),0) c FROM jobs j JOIN usage s ON s.job_id=j.id
                   GROUP BY j.module""")
    per = {r["module"]: {"n": r["n"], "avg": r["c"] / r["n"] if r["n"] else 0} for r in cost}
    api_m = db.q("SELECT COALESCE(SUM(cost_usd),0) s FROM usage WHERE created LIKE ?", (m + "%",), one=True)["s"]
    rev_m = db.q("SELECT COALESCE(SUM(amount),0) s FROM payments WHERE status='tasdiqlandi' AND decided LIKE ?", (m + "%",), one=True)["s"]
    rate = None
    try:
        r = json.loads(db.get_setting(f"cbu_{date.today().isoformat()}") or "null")
        rate = r.get("USD") if isinstance(r, dict) else None
    except Exception:
        pass
    if not rate:
        last = db.q("SELECT value FROM settings WHERE key LIKE 'cbu_%' ORDER BY key DESC LIMIT 1", one=True)
        try:
            rate = json.loads(last["value"]).get("USD") if last else None
        except Exception:
            rate = None
    rate = rate or 12000
    subs = db.q("SELECT plan, COUNT(*) n FROM users WHERE role!='admin' AND active=1 GROUP BY plan")
    mj = db.q("SELECT MAX(s) m FROM (SELECT SUM(cost_usd) s FROM usage WHERE job_id IS NOT NULL GROUP BY job_id)", one=True)
    return render(request, "admin_billing.html", u, pays=pays, cfg=plans_cfg(), order=PLAN_ORDER, show=show_prices(),
                  pay_info=db.get_setting("pay_info") or "", per=per, api_m=api_m, rev_m=rev_m, rate=rate,
                  subs={r["plan"]: r["n"] for r in subs}, disc=YEAR_DISCOUNT, pi=_payinfo(), ops=__import__("app.legal", fromlist=["op"]).op(), op_keys=__import__("app.legal", fromlist=["OP_KEYS"]).OP_KEYS,
                  max_job=float((mj and mj["m"]) or 0))


def _payinfo():
    from . import payqr
    return payqr.info(db)


@app.post("/admin/billing/plans")
async def admin_billing_plans(request: Request):
    me = user(request, admin=True)
    form = await request.form()
    cfg = {}
    for p in PLAN_ORDER:
        cfg[p] = {}
        for k in ("price", "month", "day", "companies"):
            v = str(form.get(f"{p}_{k}", "")).replace(" ", "")
            if v.isdigit():
                cfg[p][k] = int(v)
    db.set_setting("plans_cfg", json.dumps(cfg))
    db.set_setting("show_prices", "1" if form.get("show_prices") else "0")
    db.set_setting("pay_info", str(form.get("pay_info", ""))[:2000])
    from . import payqr
    card = payqr.digits(str(form.get("pay_card") or ""))
    if card and not 12 <= len(card) <= 19:
        flash(request, "Karta raqami 16 ta raqam bo'lishi kerak / Номер карты — 16 цифр", "err")
        return RedirectResponse("/admin/billing", 303)
    db.set_setting("pay_card", card)
    db.set_setting("pay_holder", str(form.get("pay_holder") or "").strip()[:80])
    from .legal import OP_KEYS
    for k, _, _ in OP_KEYS:
        if k in form:
            db.set_setting(k, str(form.get(k) or "").strip()[:300])
    qf = form.get("pay_qr")
    if form.get("pay_qr_del"):
        old = db.get_setting("pay_qr_path")
        if old and os.path.exists(old):
            os.remove(old)
        db.set_setting("pay_qr_path", "")
    elif qf is not None and getattr(qf, "filename", ""):
        ext = os.path.splitext(qf.filename)[1].lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp"):
            flash(request, "QR rasm PNG/JPG bo'lishi kerak", "err")
            return RedirectResponse("/admin/billing", 303)
        data = await qf.read()
        if len(data) > 3 * 1024 * 1024:
            flash(request, "QR rasm 3 MB dan kichik bo'lsin", "err")
            return RedirectResponse("/admin/billing", 303)
        folder = os.path.join(db.UPLOADS, "payinfo")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "qr" + ext)
        open(path, "wb").write(data)
        db.set_setting("pay_qr_path", path)
    db.audit(me, "tariflarni o'zgartirdi", "", None, ("narxlar ochiq" if form.get("show_prices") else "narxlar yopiq"))
    flash(request, "Sozlamalar saqlandi")
    return RedirectResponse("/admin/billing", 303)


@app.post("/admin/payment/{pid}")
def admin_payment(request: Request, pid: int, action: str = Form(...), admin_note: str = Form("")):
    me = user(request, admin=True)
    p = db.q("SELECT * FROM payments WHERE id=?", (pid,), one=True)
    if not p or p["status"] != "kutilmoqda":
        return RedirectResponse("/admin/billing", 303)
    if action == "ok" and p["plan"] == "Paket":          # amal paketi: qo'shimcha amallar
        from .growth import add_credits
        add_credits(p["user_id"], p["months"])
        db.ex("UPDATE payments SET status='tasdiqlandi', admin_note=?, decided=? WHERE id=?", (admin_note, db.now(), pid))
        db.audit(me, "amal paketini tasdiqladi", f"#{pid}", p["user_id"], f"+{p['months']} amal")
        flash(request, "Saqlandi")
        return RedirectResponse("/admin/billing", 303)
    if action == "ok":
        u = db.q("SELECT * FROM users WHERE id=?", (p["user_id"],), one=True)
        start = date.today()
        if u["plan"] == p["plan"] and u["plan_until"] and u["plan_until"] >= start.isoformat():
            start = date.fromisoformat(u["plan_until"])
        until = add_months(start, p["months"]).isoformat()
        apply_plan(u["id"], p["plan"], until)
        db.ex("UPDATE payments SET status='tasdiqlandi', admin_note=?, decided=? WHERE id=?", (admin_note, db.now(), pid))
        db.audit(me, "to'lovni tasdiqladi", f"#{pid}", u["id"], f"{p['plan']} {until} gacha")
    else:
        db.ex("UPDATE payments SET status='rad etildi', admin_note=?, decided=? WHERE id=?", (admin_note, db.now(), pid))
        db.audit(me, "to'lovni rad etdi", f"#{pid}", p["user_id"], admin_note)
    flash(request, "Saqlandi")
    return RedirectResponse("/admin/billing", 303)


@app.get("/admin/payment/{pid}/file")
def admin_payment_file(request: Request, pid: int):
    me = user(request, admin=True)
    p = db.q("SELECT * FROM payments WHERE id=?", (pid,), one=True)
    if not p or not p["file_path"] or not os.path.exists(p["file_path"]):
        return RedirectResponse("/admin/billing", 303)
    db.audit(me, "to'lov chekini ko'rdi", f"#{pid}", p["user_id"])
    import mimetypes
    mt = mimetypes.guess_type(p["file_path"])[0] or "application/octet-stream"
    inline = mt.startswith("image/") or mt == "application/pdf"          # chek skrinshoti brauzerda ochiladi
    return FileResponse(p["file_path"], media_type=mt, filename=os.path.basename(p["file_path"]),
                        content_disposition_type="inline" if inline else "attachment")


@app.get("/pay/qr.svg")
def pay_qr_svg(request: Request):
    """Karta raqami QR kodi (faqat tizimga kirganlarga)."""
    user(request)
    from . import payqr
    from fastapi.responses import Response
    card = payqr.digits(db.get_setting("pay_card") or "")
    if not card:
        return Response(status_code=404)
    return Response(payqr.svg(card), media_type="image/svg+xml", headers={"Cache-Control": "private, max-age=600"})


@app.get("/pay/qr-img")
def pay_qr_img(request: Request):
    """Admin yuklagan Click/Payme «pul qabul qilish» QR rasmi."""
    user(request)
    p = db.get_setting("pay_qr_path")
    if not p or not os.path.exists(p):
        return RedirectResponse("/pay/qr.svg", 303)
    return FileResponse(p, headers={"Cache-Control": "private, max-age=600"})


@app.post("/admin/users/{uid}/until")
def admin_user_until(request: Request, uid: int, plan_until: str = Form("")):
    me = user(request, admin=True)
    v = plan_until.strip() or None
    if v:
        try:
            date.fromisoformat(v)
        except ValueError:
            v = None
    db.ex("UPDATE users SET plan_until=? WHERE id=?", (v, uid))
    db.audit(me, "obuna muddatini o'zgartirdi", f"#{uid}", uid, v or "muddatsiz")
    flash(request, "Saqlandi")
    return RedirectResponse("/admin", 303)


# ================================================================== Telegram sozlamalari
@app.post("/admin/telegram")
def admin_telegram(request: Request, tg_token: str = Form(""), tg_backup: str = Form(""),
                   ev_ticket: str = Form(""), ev_pay: str = Form(""), ev_limit: str = Form(""),
                   ev_security: str = Form(""), ev_plan: str = Form("")):
    me = user(request, admin=True)
    if tg_token.strip():
        db.set_setting("tg_token", tg_token.strip())
    db.set_setting("tg_backup", "1" if tg_backup else "0")
    for k, v in (("ticket", ev_ticket), ("pay", ev_pay), ("limit", ev_limit), ("security", ev_security), ("plan", ev_plan)):
        db.set_setting(f"tg_ev_{k}", "1" if v else "0")
    db.audit(me, "Telegram sozladi", "", None, "token yangilandi" if tg_token.strip() else "")
    flash(request, "Sozlamalar saqlandi")
    return RedirectResponse("/admin/settings#telegram", 303)


@app.post("/admin/telegram/detect")
def admin_telegram_detect(request: Request):
    user(request, admin=True)
    try:
        if db.get_setting("tg_users_bot") == "1":      # mijozlar boti ishlayapti — oxirgi /start yozgan chat
            lp = json.loads(db.get_setting("tg_last_private") or "null")
            res = {"result": [{"message": {"chat": {"type": "private", "id": lp["id"], "first_name": lp.get("name", "")}}}]} if lp else {}
        else:
            res = _tg("getUpdates", {"limit": "20"}) or {}
        chats = [m.get("message", {}).get("chat", {}) for m in res.get("result", []) if m.get("message")]
        chats = [c for c in chats if c.get("type") == "private"]
        if chats:
            db.set_setting("tg_chat", str(chats[-1]["id"]))
            db.set_setting("tg_chat_name", (chats[-1].get("first_name") or "") + " " + (chats[-1].get("username") and "@" + chats[-1]["username"] or ""))
            flash(request, "Telegram ulandi")
        else:
            flash(request, "Botga avval /start yozing, keyin qayta bosing", "err")
    except Exception as e:
        flash(request, f"Xato: {type(e).__name__}", "err")
    return RedirectResponse("/admin/settings#telegram", 303)


@app.post("/admin/telegram/test")
def admin_telegram_test(request: Request, what: str = Form("msg")):
    me = user(request, admin=True)
    try:
        if what == "backup":
            tg_backup_now()
            db.audit(me, "Telegram'ga zaxira yubordi")
        else:
            _tg("sendMessage", {"chat_id": db.get_setting("tg_chat"), "text": "AIS asistent: sinov xabari ✅"})
        flash(request, "Yuborildi")
    except Exception as e:
        flash(request, f"Xato: {type(e).__name__}", "err")
    return RedirectResponse("/admin/settings#telegram", 303)
