"""Soliq qo'mitasi markaziy bazasi: STIR bo'yicha korxona ma'lumoti (my.soliq.uz remote-access-api).

Kalit (X-API-KEY) admin sozlamalarida saqlanadi, Telegram nusxasiga tushmaydi.
Javoblar 7 kun keshlanadi (bir STIR uchun qayta-qayta so'rov yubormaslik uchun).
"""
import json
import re
import ssl
import urllib.error
import urllib.request
from datetime import datetime, timedelta

from fastapi import Form, Request
from fastapi.responses import JSONResponse, RedirectResponse

from . import db
from .main import app, flash, user

DEFAULT_URL = "https://my.soliq.uz/api/remote-access-api/company/info/%s?type=full"
DAY_LIMIT = 100          # bitta foydalanuvchi uchun kunlik so'rov (keshdan tashqari)

def ready():
    return bool(db.get_setting("soliq_key"))


def _fetch(inn):
    url = (db.get_setting("soliq_url") or DEFAULT_URL).replace("%s", inn)
    req = urllib.request.Request(url, headers={"X-API-KEY": db.get_setting("soliq_key") or "",
                                               "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=25, context=ssl.create_default_context()) as r:
            return json.loads(r.read().decode("utf-8") or "null")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "ignore")[:300]
        if e.code == 404:
            return None
        raise RuntimeError(f"Soliq API {e.code}: {body}")


def _walk(o, path=""):
    if isinstance(o, dict):
        for k, v in o.items():
            yield path + "/" + k, k, v
            yield from _walk(v, path + "/" + k)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from _walk(v, f"{path}[{i}]")


def _pick(d, *keys):
    for k in keys:
        if isinstance(d, dict) and d.get(k) not in (None, ""):
            return d[k]
    return None


FORMS = [("MAS'ULIYATI CHEKLANGAN JAMIYATI", "ООО"), ("MAS'ULIYATI CHEKLANGAN JAMIYAT", "ООО"), ("MCHJ", "ООО"),
         ("AKSIYADORLIK JAMIYATI", "АО"), ("AJ", "АО"), ("XUSUSIY KORXONA", "ЧП"), ("XK", "ЧП"),
         ("QO'SHMA KORXONA", "СП"), ("QK", "СП"), ("OILAVIY KORXONA", "СП"), ("UNITAR KORXONA", "УП"), ("DAVLAT UNITAR KORXONASI", "ГУП")]


def ais_name(name):
    """«"ALFA IMPEX" MAS'ULIYATI CHEKLANGAN JAMIYAT» → «ООО "ALFA IMPEX"» (AIS 8/9/14-grafalaridagi uslub)."""
    if not name:
        return name
    n = re.sub(r"\s+", " ", str(name).replace("ʻ", "'").replace("’", "'")).strip()
    up = n.upper()
    for f, ru in FORMS:
        if up.endswith(" " + f) or up.startswith(f + " "):
            core = (n[: -len(f)] if up.endswith(" " + f) else n[len(f):]).strip(" ,")
            if not core.startswith('"'):
                core = f'"{core.strip(chr(34))}"'
            return f"{ru} {core}"
    return n


def normalize(raw):
    """Javobdan deklaratsiya uchun kerakli maydonlar (javob tuzilmasi o'zgarsa ham chidamli)."""
    if not raw:
        return None
    co = raw.get("company") if isinstance(raw, dict) and isinstance(raw.get("company"), dict) else raw
    out = {
        "name": _pick(co, "name"), "short": _pick(co, "shortName"), "name_ais": ais_name(_pick(co, "name")),
        "soato": str(_pick(co, "soato") or "") or None,
        "address": _pick(co, "streetName", "address"),
        "oked": _pick(co, "oked"), "vat": _pick(co, "vatNumber"),
        "reg_date": _pick(co, "registrationDate"),
        "status": _pick(co.get("statusDetail") or {}, "name_uz_latn", "name_ru", "name") if isinstance(co, dict) else None,
        "status_ru": _pick(co.get("statusDetail") or {}, "name_ru", "name_uz_latn", "name") if isinstance(co, dict) else None,
        "status_code": str(_pick(co.get("statusDetail") or {}, "code") or "") if isinstance(co, dict) else "",
        "liquidated": _pick(co, "liquidationDate"),
    }
    # rahbar, manzil, telefon — javobning boshqa bo'limlarida bo'lishi mumkin
    for path, k, v in _walk(raw):
        lk, lp = k.lower(), path.lower()
        if not out.get("director") and isinstance(v, dict) and ("director" in lk or "manager" in lk or "head" in lk):
            fio = _pick(v, "fullName", "fio", "name") or " ".join(
                x for x in (_pick(v, "lastName"), _pick(v, "firstName"), _pick(v, "middleName")) if x)
            if fio:
                out["director"] = fio
                out["phone"] = out.get("phone") or _pick(v, "phone", "phoneNumber")
        if not out.get("address") and isinstance(v, str) and "address" in lk and "billing" in lp + lk:
            out["address"] = v
        if not out.get("phone") and isinstance(v, (str, int)) and lk in ("phone", "phonenumber", "mobile"):
            out["phone"] = str(v)
        if not out.get("email") and isinstance(v, str) and "email" in lk and "@" in v:
            out["email"] = v
    return {k: v for k, v in out.items() if v not in (None, "")}


def lookup(inn, u=None, force=False):
    """(ma'lumot, xato). Kesh → API."""
    inn = re.sub(r"\D", "", inn or "")
    if len(inn) != 9:
        return None, "STIR 9 raqamdan iborat bo'lishi kerak / ИНН должен состоять из 9 цифр"
    row = db.q("SELECT * FROM soliq_cache WHERE inn=?", (inn,), one=True)
    if row and not force and row["fetched"] > (datetime.now() - timedelta(days=7)).isoformat():
        data = db.jload(row["data"]) or {}
        if data.get("_raw"):                    # keshdagi eski yozuvlar ham yangi maydonlar bilan (name_ais, status_ru)
            fresh = normalize(data["_raw"]) or {}
            data = {**data, **{k: v for k, v in fresh.items() if v not in (None, "")}}
        return data, None
    if not ready():
        return None, "Soliq API kaliti kiritilmagan / Ключ API налоговой не введён"
    if u is not None and u["role"] != "admin":
        today = datetime.now().date().isoformat()
        k = f"soliq_n_{u['id']}_{today}"
        n = int(db.get_setting(k, "0") or 0)
        if n >= DAY_LIMIT:
            return None, "Bugungi so'rovlar soni tugadi / Лимит запросов на сегодня исчерпан"
        db.set_setting(k, str(n + 1))
    try:
        raw = _fetch(inn)
    except Exception as e:
        return None, str(e)[:300]
    data = normalize(raw)
    if data is None:
        return None, "Soliq bazasida topilmadi / Не найдено в базе налоговой"
    data["_raw"] = raw
    db.ex("INSERT INTO soliq_cache(inn,data,fetched) VALUES(?,?,?) ON CONFLICT(inn) DO UPDATE SET data=excluded.data, "
          "fetched=excluded.fetched", (inn, json.dumps(data, ensure_ascii=False), datetime.now().isoformat()))
    return data, None


@app.get("/api/soliq/company")
def api_soliq(request: Request, inn: str = ""):
    u = user(request)
    data, err = lookup(inn, u)
    if not data:
        return JSONResponse({"found": False, "error": err})
    pub = {k: v for k, v in data.items() if k != "_raw"}
    try:                       # yo'riqnoma (8/9/14-grafa): manzil viloyat/shahar va tumandan boshlanadi
        from . import aisdb
        pub["address"] = (aisdb.address_with_region(pub.get("address"), pub.get("soato")) or pub.get("address") or "").translate(
            str.maketrans({"ʻ": "'", "ʼ": "'", "‘": "'", "’": "'", "`": "'"})) or None
    except Exception:
        pass
    return JSONResponse({"found": True, **pub})


@app.post("/admin/soliq")
def admin_soliq(request: Request, soliq_key: str = Form(""), soliq_url: str = Form(""), test_inn: str = Form("")):
    me = user(request, admin=True)
    if soliq_key.strip():
        db.set_setting("soliq_key", soliq_key.strip())
        db.audit(me, "Soliq API kalitini yangiladi")
    if soliq_url.strip():
        u = soliq_url.strip()
        if not u.startswith("https://") or "%s" not in u:
            flash(request, "URL https:// bilan boshlanishi va %s (STIR o'rni) bo'lishi kerak", "err")
            return RedirectResponse("/admin/settings#soliq", 303)
        db.set_setting("soliq_url", u)
    if test_inn.strip():
        d, err = lookup(test_inn, me, force=True)
        if d:
            flash(request, f"Ulanish ishlayapti: {d.get('name')} · {d.get('address') or ''}")
        else:
            flash(request, f"Sinov: {err}", "err")
    elif soliq_key.strip():
        flash(request, "Kalit saqlandi")
    return RedirectResponse("/admin/settings#soliq", 303)
