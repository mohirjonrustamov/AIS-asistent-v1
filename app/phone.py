"""Telefonni Telegram Gateway orqali tasdiqlash: ro'yxatdan o'tish, parolni tiklash, birinchi kirish.

Kod mijozning Telegram'iga rasmiy «Verification Codes» chatidan keladi (botga /start shart emas).
Narx: yetkazilgan har bir kod uchun ~$0.01; yetkazilmasa pul qaytadi. O'z raqamingizga — bepul.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import urllib.request

from fastapi import Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from . import db
from .main import _ip, app, flash, render, user

GW_URL = "https://gatewayapi.telegram.org/"
CODE_TTL = 300        # kod amal qilish muddati, soniya
MAX_TRIES = 5         # bitta kodga xato urinishlar
RESEND_WAIT = 60      # qayta yuborishgacha kutish, soniya
_SENDS = {}           # xotiradagi cheklov: kalit -> [vaqtlar]


# ------------------------------------------------------------------ yordamchilar
def norm_phone(raw):
    d = re.sub(r"\D", "", raw or "")
    if len(d) == 9:                      # 901234567 -> +998901234567
        d = "998" + d
    if not (10 <= len(d) <= 15):
        return None
    return "+" + d


def mask(phone):
    return phone[:4] + " ** *** " + phone[-4:] if phone and len(phone) > 8 else phone


def gw_ready():
    return bool(db.get_setting("gw_token")) or bool(os.environ.get("AIS_GW_MOCK"))


def reg_nocode():
    """Admin yoqsa: ro'yxatdan o'tish kodsiz (ism, login, parol) — Telegram kodlari ishlatilmaydi."""
    return db.get_setting("reg_nocode", "0") == "1"


def reg_open():
    return db.get_setting("reg_open", "1") == "1" and (reg_nocode() or gw_ready())


def require_phone():
    return not reg_nocode() and gw_ready() and db.get_setting("require_phone", "1") == "1"


_REG_IP = {}


def _reg_ip_limited(request, limit=5, window=3600):
    ip = request.client.host if request.client else "?"
    now = time.time()
    hits = [t for t in _REG_IP.get(ip, []) if now - t < window]
    _REG_IP[ip] = hits
    if len(hits) >= limit:
        return True
    hits.append(now)
    return False


def _gw(method, params):
    mock = os.environ.get("AIS_GW_MOCK")
    if mock:   # sinov rejimi: kod faylga yoziladi
        with open(mock, "w") as f:
            json.dump(params, f)
        return {"ok": True, "result": {"request_id": "mock" + secrets.token_hex(4), "request_cost": 0.01,
                                       "remaining_balance": 9.99}}
    req = urllib.request.Request(GW_URL + method, data=json.dumps(params).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + db.get_setting("gw_token", "")})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode())


def _limited(request, phone):
    now = time.time()
    rules = ((f"ip:{_ip(request)}", 3600, 6), (f"ph:{phone}", 1800, 3))
    for key, win, lim in rules:
        if len([t for t in _SENDS.get(key, []) if now - t < win]) >= lim:
            return True
    day = db.q("SELECT COUNT(*) n FROM verifications WHERE phone=? AND created>=date('now','localtime')", (phone,), one=True)["n"]
    return day >= 6


def send_code(request, phone, purpose):
    """Kod yuboradi. (ok, xabar) qaytaradi; kod xeshi sessiyada saqlanadi."""
    if _limited(request, phone):
        return False, "Juda ko'p so'rov. Birozdan keyin urinib ko'ring."
    code = f"{secrets.randbelow(10**6):06d}"
    try:
        res = _gw("sendVerificationMessage", {"phone_number": phone, "code": code, "ttl": CODE_TTL,
                                              "payload": purpose[:20]})
    except Exception:
        res = {"ok": False, "error": "NETWORK"}
    if not res.get("ok"):
        err = str(res.get("error", ""))
        db.audit(None, "kod yuborilmadi", mask(phone), None, err[:60])
        if "PHONE" in err.upper():
            return False, "Bu raqamga Telegram orqali kod yuborib bo'lmadi. Raqamda Telegram ochilganini tekshiring."
        return False, "Kod yuborishda xato. Birozdan keyin urinib ko'ring."
    r = res.get("result") or {}
    for key in (f"ip:{_ip(request)}", f"ph:{phone}"):
        _SENDS.setdefault(key, []).append(time.time())
    db.ex("INSERT INTO verifications(phone,purpose,request_id,cost,ip,created) VALUES(?,?,?,?,?,?)",
          (phone, purpose, r.get("request_id"), r.get("request_cost"), _ip(request), db.now()))
    if r.get("remaining_balance") is not None:
        db.set_setting("gw_balance", str(r["remaining_balance"]))
    request.session["otp"] = {"phone": phone, "purpose": purpose, "h": _h(code, phone),
                              "exp": time.time() + CODE_TTL, "tries": 0, "sent": time.time(),
                              "rid": r.get("request_id")}
    return True, ""


def _h(code, phone):
    return hmac.new(db.secret_key().encode(), f"{phone}:{code}".encode(), hashlib.sha256).hexdigest()


def check_code(request, purpose, code):
    """(ok, xabar). Muvaffaqiyatda telefon raqamini qaytaradi."""
    o = request.session.get("otp")
    if not o or o.get("purpose") != purpose:
        return False, "Kod so'ralmagan. Qaytadan boshlang."
    if time.time() > o["exp"]:
        return False, "Kod muddati tugadi. Yangi kod so'rang."
    if o["tries"] >= MAX_TRIES:
        return False, "Urinishlar tugadi. Yangi kod so'rang."
    code = re.sub(r"\D", "", code or "")
    if not hmac.compare_digest(_h(code, o["phone"]), o["h"]):
        o["tries"] += 1
        request.session["otp"] = o
        return False, "Kod noto'g'ri"
    request.session.pop("otp", None)
    db.ex("UPDATE verifications SET ok=1 WHERE request_id=?", (o.get("rid"),))
    return True, o["phone"]


def _otp_ctx(request):
    o = request.session.get("otp") or {}
    return {"phone_m": mask(o.get("phone", "")), "wait": max(0, int(o.get("sent", 0) + RESEND_WAIT - time.time()))}


def _phone_taken(phone, except_uid=None):
    r = db.q("SELECT id FROM users WHERE phone=? AND phone_verified=1", (phone,), one=True)
    return r and r["id"] != except_uid


# ------------------------------------------------------------------ ro'yxatdan o'tish
@app.get("/register", response_class=HTMLResponse)
def register_page(request: Request):
    from .growth import remember_ref
    remember_ref(request)
    if request.session.get("uid"):
        return RedirectResponse("/kabinet", 303)
    return render(request, "register.html", open=reg_open(), step="form", nocode=reg_nocode(),
                  f=request.session.get("reg_form", {}))


LOGIN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{2,31}")


def _register_nocode(request, name, org, login, phone, password, password2, agree):
    login = (login or "").strip()
    request.session["reg_form"] = {"name": name[:80], "org": org[:120], "login": login[:32], "phone": (phone or "")[:20]}
    ph = norm_phone(phone) if (phone or "").strip() else None
    err = None
    if len(name.strip()) < 2:
        err = "Ismingizni yozing / Укажите имя"
    elif not LOGIN_RE.fullmatch(login):
        err = ("Login 3–32 belgi: lotin harfidan boshlansin, faqat harf, raqam, «_», «.», «-» / "
               "Логин 3–32 символа: начинается с латинской буквы, только буквы, цифры, «_», «.», «-»")
    elif (phone or "").strip() and not ph:
        err = "Telefon raqami noto'g'ri. Masalan: +998 90 123 45 67"
    elif len(password) < 8:
        err = "Parol kamida 8 belgi bo'lsin"
    elif password != password2:
        err = "Yangi parollar bir xil emas"
    elif not agree:
        err = "Foydalanish shartlariga rozilik bering"
    elif db.q("SELECT id FROM users WHERE login=? COLLATE NOCASE", (login,), one=True):
        err = "Bu login band — boshqasini tanlang / Этот логин занят — выберите другой"
    elif _reg_ip_limited(request):
        err = "Juda ko'p urinish. Bir soatdan keyin qayta urinib ko'ring / Слишком много попыток, попробуйте через час"
    if err:
        flash(request, err, "err")
        return RedirectResponse("/register", 303)
    from .extra import plans_cfg
    c = plans_cfg()["Bepul"]
    uid = db.ex("""INSERT INTO users(login,name,pass_hash,role,plan,monthly_limit,daily_limit,active,created,phone,phone_verified,org)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (login, name.strip()[:80], db.hash_pw(password), "user", "Bepul", c["month"], c["day"], 1, db.now(),
                 ph, 0, org.strip()[:120]))
    from .growth import on_register
    on_register(request, uid)
    request.session.clear()
    request.session["uid"] = uid
    u = db.q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    db.audit(u, "ro'yxatdan o'tdi (kodsiz)", login, uid, _ip(request))
    from .extra import notify
    notify(f"Yangi mijoz ro'yxatdan o'tdi (kodsiz): {name.strip()[:80]}{' — ' + org.strip() if org.strip() else ''} (login {login})",
           "ticket")
    flash(request, "Xush kelibsiz! Akkaunt yaratildi. Kirish uchun loginingiz: " + login)
    return RedirectResponse("/kabinet", 303)


@app.post("/register")
def register_do(request: Request, name: str = Form(...), org: str = Form(""), phone: str = Form(""),
                password: str = Form(...), password2: str = Form(...), agree: str = Form(""), login: str = Form("")):
    if not reg_open():
        return RedirectResponse("/register", 303)
    if reg_nocode():
        return _register_nocode(request, name, org, login, phone, password, password2, agree)
    ph = norm_phone(phone)
    request.session["reg_form"] = {"name": name[:80], "org": org[:120], "phone": phone[:20]}
    err = None
    if not ph:
        err = "Telefon raqami noto'g'ri. Masalan: +998 90 123 45 67"
    elif len(name.strip()) < 2:
        err = "Ismingizni yozing"
    elif len(password) < 8:
        err = "Parol kamida 8 belgi bo'lsin"
    elif password != password2:
        err = "Yangi parollar bir xil emas"
    elif not agree:
        err = "Foydalanish shartlariga rozilik bering"
    elif _phone_taken(ph) or db.q("SELECT id FROM users WHERE login=?", (ph,), one=True):
        err = "Bu raqam bilan akkaunt bor. Kiring yoki parolni tiklang."
    if err:
        flash(request, err, "err")
        return RedirectResponse("/register", 303)
    ok, msg = send_code(request, ph, "register")
    if not ok:
        flash(request, msg, "err")
        return RedirectResponse("/register", 303)
    request.session["reg"] = {"name": name.strip()[:80], "org": org.strip()[:120], "phone": ph, "pw": db.hash_pw(password)}
    return RedirectResponse("/register/code", 303)


@app.get("/register/code", response_class=HTMLResponse)
def register_code_page(request: Request):
    if not request.session.get("reg"):
        return RedirectResponse("/register", 303)
    return render(request, "register.html", open=True, step="code", action="/register/code",
                  resend="/register/resend", **_otp_ctx(request))


@app.post("/register/code")
def register_code(request: Request, code: str = Form(...)):
    reg = request.session.get("reg")
    if not reg:
        return RedirectResponse("/register", 303)
    ok, res = check_code(request, "register", code)
    if not ok:
        flash(request, res, "err")
        return RedirectResponse("/register/code", 303)
    if _phone_taken(reg["phone"]):
        flash(request, "Bu raqam bilan akkaunt bor. Kiring yoki parolni tiklang.", "err")
        return RedirectResponse("/login", 303)
    from .extra import plans_cfg
    c = plans_cfg()["Bepul"]
    uid = db.ex("""INSERT INTO users(login,name,pass_hash,role,plan,monthly_limit,daily_limit,active,created,phone,phone_verified,org)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (reg["phone"], reg["name"], reg["pw"], "user", "Bepul", c["month"], c["day"], 1, db.now(), reg["phone"], 1, reg["org"]))
    from .growth import on_register
    on_register(request, uid)
    request.session.clear()
    request.session["uid"] = uid
    u = db.q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    db.audit(u, "ro'yxatdan o'tdi", mask(reg["phone"]), uid, _ip(request))
    from .extra import notify
    notify(f"Yangi mijoz ro'yxatdan o'tdi: {reg['name']}{' — ' + reg['org'] if reg['org'] else ''} ({mask(reg['phone'])})", "ticket")
    flash(request, "Xush kelibsiz! Akkaunt yaratildi.")
    return RedirectResponse("/kabinet", 303)


@app.post("/register/resend")
def register_resend(request: Request):
    reg = request.session.get("reg")
    o = request.session.get("otp") or {}
    if reg and time.time() - o.get("sent", 0) >= RESEND_WAIT:
        ok, msg = send_code(request, reg["phone"], "register")
        flash(request, "Yangi kod yuborildi" if ok else msg, "ok" if ok else "err")
    return RedirectResponse("/register/code", 303)


# ------------------------------------------------------------------ parolni tiklash
@app.get("/forgot", response_class=HTMLResponse)
def forgot_page(request: Request):
    return render(request, "register.html", open=gw_ready(), step="forgot")


@app.post("/forgot")
def forgot_do(request: Request, phone: str = Form(...)):
    ph = norm_phone(phone)
    if not gw_ready() or not ph:
        flash(request, "Telefon raqami noto'g'ri. Masalan: +998 90 123 45 67", "err")
        return RedirectResponse("/forgot", 303)
    u = db.q("SELECT id FROM users WHERE phone=? AND phone_verified=1 AND active=1", (ph,), one=True)
    if u:
        ok, msg = send_code(request, ph, "reset")
        if not ok:
            flash(request, msg, "err")
            return RedirectResponse("/forgot", 303)
    else:   # raqam bazada bormi-yo'qligini oshkor qilmaymiz
        request.session["otp"] = {"phone": ph, "purpose": "reset", "h": "x", "exp": time.time() + CODE_TTL,
                                  "tries": 0, "sent": time.time()}
    request.session["reset_phone"] = ph
    return RedirectResponse("/forgot/code", 303)


@app.get("/forgot/code", response_class=HTMLResponse)
def forgot_code_page(request: Request):
    if not request.session.get("reset_phone"):
        return RedirectResponse("/forgot", 303)
    return render(request, "register.html", open=True, step="reset", action="/forgot/code",
                  resend="/forgot/resend", **_otp_ctx(request))


@app.post("/forgot/code")
def forgot_code(request: Request, code: str = Form(...), password: str = Form(...), password2: str = Form(...)):
    if len(password) < 8 or password != password2:
        flash(request, "Parol kamida 8 belgi bo'lsin" if len(password) < 8 else "Yangi parollar bir xil emas", "err")
        return RedirectResponse("/forgot/code", 303)
    ok, res = check_code(request, "reset", code)
    if not ok:
        flash(request, res, "err")
        return RedirectResponse("/forgot/code", 303)
    u = db.q("SELECT * FROM users WHERE phone=? AND phone_verified=1 AND active=1", (res,), one=True)
    if not u:
        flash(request, "Kod noto'g'ri", "err")
        return RedirectResponse("/forgot", 303)
    db.ex("UPDATE users SET pass_hash=? WHERE id=?", (db.hash_pw(password), u["id"]))
    db.audit(u, "parolni tikladi", mask(res), u["id"], _ip(request))
    request.session.clear()
    flash(request, "Parol o'zgartirildi")
    return RedirectResponse("/login", 303)


@app.post("/forgot/resend")
def forgot_resend(request: Request):
    ph = request.session.get("reset_phone")
    o = request.session.get("otp") or {}
    if ph and time.time() - o.get("sent", 0) >= RESEND_WAIT:
        if db.q("SELECT id FROM users WHERE phone=? AND phone_verified=1 AND active=1", (ph,), one=True):
            send_code(request, ph, "reset")
        else:
            o["sent"] = time.time()
            request.session["otp"] = o
        flash(request, "Yangi kod yuborildi")
    return RedirectResponse("/forgot/code", 303)


# ------------------------------------------------------------------ admin yaratgan mijoz: birinchi kirishda tasdiqlash
@app.get("/verify-phone", response_class=HTMLResponse)
def verify_phone_page(request: Request):
    u = user(request, _skip_phone=True)
    if u["phone_verified"]:
        return RedirectResponse("/kabinet", 303)
    o = request.session.get("otp") or {}
    step = "code" if o.get("purpose") == "verify" else "phone"
    return render(request, "register.html", u, open=True, step="verify_" + step, action="/verify-phone/code",
                  resend="/verify-phone/resend", cur=u["phone"] or "", **_otp_ctx(request))


@app.post("/verify-phone")
def verify_phone_send(request: Request, phone: str = Form(...)):
    u = user(request, _skip_phone=True)
    ph = norm_phone(phone)
    if not ph:
        flash(request, "Telefon raqami noto'g'ri. Masalan: +998 90 123 45 67", "err")
    elif _phone_taken(ph, u["id"]):
        flash(request, "Bu raqam boshqa akkauntga bog'langan", "err")
    else:
        ok, msg = send_code(request, ph, "verify")
        if not ok:
            flash(request, msg, "err")
    return RedirectResponse("/verify-phone", 303)


@app.post("/verify-phone/code")
def verify_phone_code(request: Request, code: str = Form(...)):
    u = user(request, _skip_phone=True)
    ok, res = check_code(request, "verify", code)
    if not ok:
        flash(request, res, "err")
        return RedirectResponse("/verify-phone", 303)
    db.ex("UPDATE users SET phone=?, phone_verified=1 WHERE id=?", (res, u["id"]))
    db.audit(u, "telefonni tasdiqladi", mask(res), u["id"], _ip(request))
    flash(request, "Telefon tasdiqlandi")
    return RedirectResponse("/kabinet", 303)


@app.post("/verify-phone/resend")
def verify_phone_resend(request: Request):
    user(request, _skip_phone=True)
    o = request.session.get("otp") or {}
    if o.get("purpose") == "verify" and time.time() - o.get("sent", 0) >= RESEND_WAIT:
        ok, msg = send_code(request, o["phone"], "verify")
        flash(request, "Yangi kod yuborildi" if ok else msg, "ok" if ok else "err")
    return RedirectResponse("/verify-phone", 303)


@app.post("/verify-phone/change")
def verify_phone_change(request: Request):
    user(request, _skip_phone=True)
    request.session.pop("otp", None)
    return RedirectResponse("/verify-phone", 303)


# ------------------------------------------------------------------ admin sozlamalari
@app.post("/admin/gateway")
def admin_gateway(request: Request, gw_token: str = Form(""), reg_open_: str = Form("", alias="reg_open"),
                  require_phone_: str = Form("", alias="require_phone"), reg_nocode_: str = Form("", alias="reg_nocode")):
    me = user(request, admin=True)
    if gw_token.strip():
        db.set_setting("gw_token", gw_token.strip())
    db.set_setting("reg_open", "1" if reg_open_ else "0")
    if reg_nocode_ != db.get_setting("reg_nocode", "0") and (reg_nocode_ or db.get_setting("reg_nocode", "0") == "1"):
        db.audit(me, "kodsiz ro'yxatdan o'tish", "yoqildi" if reg_nocode_ else "o'chirildi", None)
    db.set_setting("reg_nocode", "1" if reg_nocode_ else "0")
    db.set_setting("require_phone", "1" if require_phone_ else "0")
    db.audit(me, "Telegram Gateway sozladi", "", None, "token yangilandi" if gw_token.strip() else "")
    flash(request, "Sozlamalar saqlandi")
    return RedirectResponse("/admin/settings#gateway", 303)


@app.post("/admin/gateway/test")
def admin_gateway_test(request: Request, phone: str = Form(...)):
    me = user(request, admin=True)
    ph = norm_phone(phone)
    if not ph:
        flash(request, "Telefon raqami noto'g'ri. Masalan: +998 90 123 45 67", "err")
        return RedirectResponse("/admin/settings#gateway", 303)
    ok, msg = send_code(request, ph, "test")
    request.session.pop("otp", None)
    db.audit(me, "Gateway sinov kodi", mask(ph), None, "ok" if ok else msg)
    flash(request, "Yuborildi" if ok else msg, "ok" if ok else "err")
    return RedirectResponse("/admin/settings#gateway", 303)


def gw_stats():
    m = db.q("SELECT COUNT(*) n, COALESCE(SUM(cost),0) c, COALESCE(SUM(ok),0) v FROM verifications WHERE created LIKE ?",
             (db.now()[:7] + "%",), one=True)
    return {"ready": bool(db.get_setting("gw_token")), "reg_open": db.get_setting("reg_open", "1") == "1",
            "require": db.get_setting("require_phone", "1") == "1", "balance": db.get_setting("gw_balance"),
            "nocode": db.get_setting("reg_nocode", "0") == "1",
            "n": m["n"], "cost": m["c"], "verified": m["v"]}


@app.get("/terms")
def terms(request: Request):
    return RedirectResponse("/oferta", 301)        # eski havola — to'liq ommaviy oferta
