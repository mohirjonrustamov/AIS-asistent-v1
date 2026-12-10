"""O'sish funksiyalari (2026-12):
1) video darsliklar, 2) ro'yxatdan o'tmasdan demo, 3) tovarlar bazasi, 4) «hujjat yetishmayapti» eslatmasi,
5) Telegram bot va mijoz havolasi orqali kiruvchi hujjatlar, 6) amal paketlari, 7) ochiq sahifalar
(to'lov kalkulyatori, TN VED qidiruvi, grafa qo'llanmasi), 8) narx bo'yicha xavf ogohlantirishi,
9) broker firma rejimi, 10) taklif dasturi, 11) aniqlik statistikasi."""
import copy
import json
import os
import re
import secrets
import sqlite3
import statistics
import threading
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from decimal import Decimal as D

from fastapi import File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response, StreamingResponse

from . import db
from .main import ALLOWED, MAX_FILE, T, _ip, app, flash, render, save_uploads, user

# ================================================================== baza
MIG = [
    """CREATE TABLE IF NOT EXISTS goods(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, company_id INTEGER, hs TEXT NOT NULL,
       descr TEXT NOT NULL, dkey TEXT NOT NULL, origin TEXT, unit TEXT, price_usd REAL, uses INTEGER NOT NULL DEFAULT 1,
       last_job INTEGER, updated TEXT NOT NULL, UNIQUE(user_id, dkey, hs))""",
    """CREATE TABLE IF NOT EXISTS inbox(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, src TEXT NOT NULL, label TEXT,
       name TEXT NOT NULL, path TEXT NOT NULL, size INTEGER, used_job INTEGER, created TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS client_links(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, token TEXT UNIQUE NOT NULL,
       label TEXT, active INTEGER NOT NULL DEFAULT 1, uploads INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS orgs(id INTEGER PRIMARY KEY, name TEXT NOT NULL, owner_id INTEGER NOT NULL, created TEXT NOT NULL)""",
    "ALTER TABLE users ADD COLUMN credits INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE users ADD COLUMN ref_code TEXT",
    "ALTER TABLE users ADD COLUMN ref_by INTEGER",
    "ALTER TABLE users ADD COLUMN ref_rewarded INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE users ADD COLUMN tg_chat_id TEXT",
    "ALTER TABLE users ADD COLUMN tg_link TEXT",
    "ALTER TABLE users ADD COLUMN org_id INTEGER",
    "ALTER TABLE users ADD COLUMN org_invite INTEGER",
    "ALTER TABLE jobs ADD COLUMN decl0 TEXT",
    "CREATE INDEX IF NOT EXISTS ix_reestr_hs ON reestr(hs)",
    "CREATE INDEX IF NOT EXISTS ix_inbox_user ON inbox(user_id)",
]


def _migrate():
    with db.conn() as c:
        for m in MIG:
            try:
                c.execute(m)
            except sqlite3.OperationalError:
                pass


_migrate()


def _rowcount(sql, args=()):
    with db.conn() as c:
        return c.execute(sql, args).rowcount


def _notify_user(u, text):
    """Foydalanuvchiga Telegram bot orqali xabar (bot ulangan bo'lsa)."""
    chat = (u["tg_chat_id"] if u and "tg_chat_id" in u.keys() else None)
    if not chat or not db.get_setting("tg_token"):
        return
    from .extra import _tg

    def run():
        try:
            _tg("sendMessage", {"chat_id": chat, "text": text, "disable_web_page_preview": "true"})
        except Exception:
            pass
    threading.Thread(target=run, daemon=True).start()


def _L(uz, ru):
    return {"uz": uz, "ru": ru}


# ================================================================== 6) amal paketlari
PACKS_DEFAULT = {"20": 79000, "50": 179000, "100": 329000}


def packs():
    try:
        cfg = json.loads(db.get_setting("packs_cfg") or "{}")
    except json.JSONDecodeError:
        cfg = {}
    out = {k: int(v) for k, v in (cfg or PACKS_DEFAULT).items() if str(k).isdigit() and str(v).isdigit()}
    return dict(sorted(out.items(), key=lambda kv: int(kv[0]))) or PACKS_DEFAULT


def use_credit(uid):
    """Limit tugaganda: qo'shimcha amal (paket/taklif) bo'lsa — bittasini sarflaydi."""
    return _rowcount("UPDATE users SET credits=credits-1 WHERE id=? AND credits>0", (uid,)) > 0


def add_credits(uid, n):
    db.ex("UPDATE users SET credits=COALESCE(credits,0)+? WHERE id=?", (int(n), uid))


@app.post("/plans/pack")
async def pack_request(request: Request, pack: str = Form(...), method: str = Form(""), note: str = Form(""),
                       file: UploadFile = File(None)):
    u = user(request)
    p = packs()
    if pack not in p:
        return RedirectResponse("/plans", 303)
    if db.q("SELECT id FROM payments WHERE user_id=? AND status='kutilmoqda'", (u["id"],), one=True):
        flash(request, "Sizda tekshirilayotgan so'rov bor", "err")
        return RedirectResponse("/plans", 303)
    amount = p[pack]
    pid = db.ex("INSERT INTO payments(user_id,plan,months,amount,method,note,status,created) VALUES(?,?,?,?,?,?,?,?)",
                (u["id"], "Paket", int(pack), amount, method[:40], note.strip()[:500], "kutilmoqda", db.now()))
    if file and file.filename:
        saved = await save_uploads([file], os.path.join(db.UPLOADS, "payments", f"p{pid}"))
        db.ex("UPDATE payments SET file_path=? WHERE id=?", (saved[0]["path"], pid))
    db.audit(u, "amal paketi so'radi", f"#{pid}", u["id"], f"{pack} amal, {amount:,} UZS".replace(",", " "))
    from .extra import notify
    notify(f"Amal paketi so'rovi #{pid}\n{u['login']}: {pack} amal = {amount:,} UZS\nUsul: {method}\n{note}".replace(",", " "), "pay")
    flash(request, "So'rov yuborildi. To'lov tasdiqlangach amallar qo'shiladi.")
    return RedirectResponse("/plans", 303)


@app.post("/admin/billing/packs")
async def admin_packs(request: Request):
    me = user(request, admin=True)
    form = await request.form()
    cfg = {}
    for i in range(1, 5):
        n, pr = re.sub(r"\D", "", str(form.get(f"n{i}") or "")), re.sub(r"\D", "", str(form.get(f"p{i}") or ""))
        if n and pr and int(n) > 0:
            cfg[n] = int(pr)
    db.set_setting("packs_cfg", json.dumps(cfg or PACKS_DEFAULT))
    db.audit(me, "amal paketlarini o'zgartirdi", "", None, json.dumps(cfg))
    flash(request, "Saqlandi")
    return RedirectResponse("/admin/billing#packs", 303)


@app.post("/admin/users/{uid}/credits")
def admin_user_credits(request: Request, uid: int, add: int = Form(0)):
    me = user(request, admin=True)
    if add:
        add_credits(uid, add)
        db.ex("UPDATE users SET credits=MAX(credits,0) WHERE id=?", (uid,))
        db.audit(me, "qo'shimcha amal berdi", f"#{uid}", uid, str(add))
    flash(request, "Saqlandi")
    return RedirectResponse("/admin", 303)


# ================================================================== 3) tovarlar bazasi
def dkey(s):
    s = re.sub(r"[^\w]+", " ", str(s or "").lower().replace("ё", "е")).strip()
    return re.sub(r"\s+", " ", s)[:200]


def _short(descr):
    """31-grafa matnidan tovar nomi (birinchi qator / «1)» raqamisiz, 160 belgigacha)."""
    s = str(descr or "").strip().splitlines()[0] if str(descr or "").strip() else ""
    s = re.sub(r"^\s*\d+\)\s*", "", s)
    return s[:160]


def goods_save(u, j, decl, calc=None):
    rate = D(str(decl.get("rate") or 0) or "0")
    usd = D(str(decl.get("rate_usd") or decl.get("rate") or 0) or "0")
    for it in decl.get("items") or []:
        if not isinstance(it, dict):
            continue
        hs = re.sub(r"\D", "", str(it.get("hs") or ""))
        name = _short(it.get("description"))
        if len(hs) != 10 or len(name) < 3:
            continue
        price = None
        try:
            qty = D(str(it.get("qty") or it.get("net") or 0))
            if qty > 0 and rate > 0 and usd > 0:
                price = float(round(D(str(it.get("invoice_value") or 0)) / qty * rate / usd, 3))
        except Exception:
            price = None
        db.ex("""INSERT INTO goods(user_id,company_id,hs,descr,dkey,origin,unit,price_usd,uses,last_job,updated)
                 VALUES(?,?,?,?,?,?,?,?,1,?,?)
                 ON CONFLICT(user_id,dkey,hs) DO UPDATE SET uses=uses+(CASE WHEN last_job=excluded.last_job THEN 0 ELSE 1 END),
                 last_job=excluded.last_job, updated=excluded.updated, origin=COALESCE(excluded.origin,origin),
                 unit=COALESCE(excluded.unit,unit), price_usd=COALESCE(excluded.price_usd,price_usd),
                 company_id=COALESCE(excluded.company_id,company_id)""",
              (u["id"], j["company_id"], hs, name, dkey(name), it.get("origin"), it.get("qty_unit") or "кг", price,
               j["id"], db.now()))


def goods_prompt(u, company_id=None, limit=60):
    """AI uchun: foydalanuvchi avval tasdiqlagan «tovar → kod» juftliklari."""
    rows = db.q("""SELECT descr, hs FROM goods WHERE user_id=? ORDER BY (company_id=?) DESC, uses DESC, updated DESC LIMIT ?""",
                (u["id"], company_id or 0, limit))
    if not rows:
        return ""
    return ("DEKLARANTNING TOVARLAR BAZASI (avval tasdiqlangan; tovar shu bo'lsa kodni shu bazadan oling, "
            "boshqacha bo'lsa — hujjat bo'yicha):\n" + "\n".join(f"- {r['descr']} → {r['hs']}" for r in rows))


def goods_hints(u, decl):
    """Tekshiruv sahifasi uchun: bazada shu tovar boshqa kod bilan bo'lsa."""
    out = []
    for i, it in enumerate(decl.get("items") or []):
        if not isinstance(it, dict):
            continue
        k = dkey(_short(it.get("description")))
        if len(k) < 3:
            continue
        hs = re.sub(r"\D", "", str(it.get("hs") or ""))
        rows = db.q("SELECT hs, descr, uses FROM goods WHERE user_id=? AND dkey=? ORDER BY uses DESC", (u["id"], k))
        other = [r for r in rows if r["hs"] != hs]
        if other and not any(r["hs"] == hs for r in rows):
            r = other[0]
            out.append(_L(f"{i + 1}-tovar: tovarlar bazangizda shu tovar {r['hs']} kodi bilan ({r['uses']} marta) o'tgan — "
                          f"hozir {hs or 'kod yo‘q'}. Qaysi biri to'g'ri ekanini tekshiring.",
                          f"Товар {i + 1}: в вашей базе товаров этот товар проходил с кодом {r['hs']} ({r['uses']} раз) — "
                          f"сейчас {hs or 'кода нет'}. Проверьте, какой код верный."))
    return out


@app.get("/tovarlar", response_class=HTMLResponse)
def goods_page(request: Request, q: str = ""):
    u = user(request)
    args = [u["id"]]
    where = "g.user_id=?"
    if q.strip():
        where += " AND (g.dkey LIKE ? OR g.hs LIKE ?)"
        dg = re.sub(r"\D", "", q) or "_"
        args += [f"%{dkey(q)}%", dg + "%"]
    rows = db.q(f"""SELECT g.*, c.name company FROM goods g LEFT JOIN companies c ON c.id=g.company_id
                    WHERE {where} ORDER BY g.updated DESC LIMIT 500""", tuple(args))
    comps = db.q("SELECT id, name FROM companies WHERE user_id=? ORDER BY name", (u["id"],))
    return render(request, "goods.html", u, rows=rows, q=q, comps=comps)


@app.post("/tovarlar/add")
def goods_add(request: Request, descr: str = Form(...), hs: str = Form(...), company_id: int = Form(0)):
    u = user(request)
    hs_ = re.sub(r"\D", "", hs)
    if len(hs_) != 10 or len(descr.strip()) < 3:
        flash(request, "TN VED kodi 10 raqam, tovar nomi kamida 3 belgi bo'lsin", "err")
        return RedirectResponse("/tovarlar", 303)
    cid = company_id if company_id and db.q("SELECT id FROM companies WHERE id=? AND user_id=?", (company_id, u["id"]), one=True) else None
    db.ex("""INSERT OR IGNORE INTO goods(user_id,company_id,hs,descr,dkey,uses,updated) VALUES(?,?,?,?,?,1,?)""",
          (u["id"], cid, hs_, descr.strip()[:160], dkey(descr), db.now()))
    flash(request, "Bazaga qo'shildi")
    return RedirectResponse("/tovarlar", 303)


@app.post("/tovarlar/{gid}/edit")
def goods_edit(request: Request, gid: int, descr: str = Form(...), hs: str = Form(...)):
    u = user(request)
    hs_ = re.sub(r"\D", "", hs)
    if len(hs_) != 10:
        flash(request, "TN VED kodi 10 raqam bo'lsin", "err")
        return RedirectResponse("/tovarlar", 303)
    try:
        db.ex("UPDATE goods SET descr=?, dkey=?, hs=?, updated=? WHERE id=? AND user_id=?",
              (descr.strip()[:160], dkey(descr), hs_, db.now(), gid, u["id"]))
    except sqlite3.IntegrityError:
        db.ex("DELETE FROM goods WHERE id=? AND user_id=?", (gid, u["id"]))
    flash(request, "Saqlandi")
    return RedirectResponse("/tovarlar", 303)


@app.post("/tovarlar/{gid}/delete")
def goods_delete(request: Request, gid: int):
    u = user(request)
    db.ex("DELETE FROM goods WHERE id=? AND user_id=?", (gid, u["id"]))
    flash(request, "O'chirildi")
    return RedirectResponse("/tovarlar", 303)


# ================================================================== 4) hujjat yetishmayapti
# (TN VED boshlanishi, 44-grafa hujjat kodlari, uz, ru) — eslatma; aniq talab amaldagi qonunchilik bo'yicha tekshiriladi
REQ_RULES = [
    (("01", "02", "03", "04", "05", "0504", "1601", "1602", "1604", "1605", "2301", "2309"), ("404", "426"),
     "Veterinariya sertifikati / ruxsatnomasi", "Ветеринарный сертификат / разрешение"),
    (("06", "07", "08", "09", "10", "11", "12", "13", "14", "1801", "2401", "4401", "4403", "4404", "4406", "4407"),
     ("419", "410"), "Fitosanitariya sertifikati / karantin ruxsatnomasi", "Фитосанитарный сертификат / карантинное разрешение"),
    (("02", "03", "04", "07", "08", "09", "10", "11", "15", "16", "17", "18", "19", "20", "21", "22", "3303", "3304",
      "3305", "3306", "3307", "3401", "3924", "4818", "9619"), ("406", "855"),
     "Sanitariya-epidemiologiya xulosasi", "Санитарно-эпидемиологическое заключение"),
    (("2203", "2204", "2205", "2206", "2207", "2208", "24"), ("101",),
     "Litsenziya (alkogol / tamaki mahsulotlari importi)", "Лицензия (импорт алкогольной / табачной продукции)"),
    (("3001", "3002", "3003", "3004", "3005", "3006", "9018", "9019", "9021", "9022"), ("415",),
     "Dori vositalari / tibbiy buyumlar uchun ruxsatnoma", "Разрешение на ввоз лекарственных средств / медизделий"),
    (("3808", "3101", "3102", "3103", "3104", "3105"), ("442", "443"),
     "Mineral o'g'itlar va kimyoviy vositalar uchun ruxsatnoma", "Разрешение на ввоз минеральных удобрений и химикатов"),
    (("2903", "3824", "8415", "8418"), ("413",),
     "Ozonni buzuvchi moddalar bo'yicha ruxsatnoma (tarkibida bo'lsa)", "Разрешение по озоноразрушающим веществам (если содержатся)"),
    (("8517", "8525", "8526", "8527", "8528", "8529", "8543"), ("405",),
     "Yuqori chastotali vositalarni olib kirishga ruxsatnoma", "Разрешение на ввоз высокочастотных средств"),
    (("8471", "8517"), ("436",),
     "Kriptografik himoya vositalari uchun ruxsatnoma (bo'lsa)", "Разрешение на средства криптографической защиты (при наличии)"),
    (("84", "85", "87", "94", "95", "6401", "6402", "6403", "6404", "6405", "61", "62", "63", "3917", "3922", "4011",
      "6907", "6908", "7007", "7009", "7321", "7324", "7615", "2710", "3208", "3209", "3210", "2523"), ("417", "441", "422", "423"),
     "Muvofiqlik sertifikati yoki muvofiqlik deklaratsiyasi (majburiy sertifikatlanadigan tovar bo'lsa)",
     "Сертификат или декларация соответствия (если товар подлежит обязательной сертификации)"),
    (("8701", "8702", "8703", "8704", "8711"), ("420", "856"),
     "Ekologiya sertifikati (ekologik sinf)", "Экологический сертификат (экологический класс)"),
    (("93", "3601", "3602", "3603", "3604"), ("425", "403"),
     "IIV ruxsatnomasi (qurol, o'q-dori, portlovchi moddalar)", "Разрешение МВД (оружие, боеприпасы, взрывчатые вещества)"),
]


def req_docs(decl):
    """Tovar kodlari bo'yicha ehtimoliy ruxsat hujjatlari va ularning 44-grafada bor-yo'qligi (faqat import)."""
    if str(decl.get("regime") or "ИМ").upper() not in ("ИМ", "IM"):
        return []
    have = set()
    for d in decl.get("documents") or []:
        if isinstance(d, dict) and d.get("code"):
            have.add(str(d["code"]))
    for it in decl.get("items") or []:
        for d in (it.get("documents") or []) if isinstance(it, dict) else []:
            if isinstance(d, dict) and d.get("code"):
                have.add(str(d["code"]))
    found = {}
    for i, it in enumerate(decl.get("items") or []):
        hs = re.sub(r"\D", "", str((it or {}).get("hs") or "")) if isinstance(it, dict) else ""
        if len(hs) < 4:
            continue
        for k, (pre, codes, uz, ru) in enumerate(REQ_RULES):
            if any(hs.startswith(p) for p in pre):
                f = found.setdefault(k, {"codes": codes, "uz": uz, "ru": ru, "items": [], "names": []})
                f["items"].append(i + 1)
                f["names"].append(_short(it.get("description"))[:60])
    out = []
    for k, f in sorted(found.items()):
        f["ok"] = bool(have & set(f["codes"]))
        out.append(f)
    return out


def client_message(decl, docs):
    miss = [d for d in docs if not d["ok"]]
    if not miss:
        return None
    num = decl.get("number") or ""
    uz = ["Assalomu alaykum! Yuk bo'yicha bojxona rasmiylashtiruvi uchun quyidagi hujjatlar kerak bo'lishi mumkin "
          "(tovaringizga taalluqli bo'lsa, nusxasini yuboring):"]
    ru = ["Здравствуйте! Для таможенного оформления груза могут понадобиться следующие документы "
          "(если они относятся к вашему товару, пришлите копии):"]
    for d in miss:
        names = "; ".join(dict.fromkeys(d["names"]))[:160]
        uz.append(f"• {d['uz']} — {names}")
        ru.append(f"• {d['ru']} — {names}")
    tail = f" (YBD {num})" if num else ""
    return {"uz": "\n".join(uz) + tail, "ru": "\n".join(ru) + tail}


# ================================================================== 8) narx bo'yicha xavf
def price_risk(decl, jid):
    out = []
    try:
        rate = D(str(decl.get("rate") or 0))
        usd = D(str(decl.get("rate_usd") or decl.get("rate") or 0))
    except Exception:
        return out
    if rate <= 0 or usd <= 0:
        return out
    for i, it in enumerate(decl.get("items") or []):
        if not isinstance(it, dict):
            continue
        hs = re.sub(r"\D", "", str(it.get("hs") or ""))
        if len(hs) != 10:
            continue
        try:
            qty = D(str(it.get("qty") or it.get("net") or 0))
            inv = D(str(it.get("invoice_value") or 0))
        except Exception:
            continue
        if qty <= 0 or inv <= 0:
            continue
        price = float(inv / qty * rate / usd)
        unit = it.get("qty_unit") or "кг"
        hist = [r["price_usd"] for r in db.q("""SELECT price_usd FROM reestr WHERE hs=? AND unit=? AND job_id!=? AND price_usd>0
                                                ORDER BY id DESC LIMIT 200""", (hs, unit, jid or 0))]
        if len(hist) < 3:
            continue
        med = statistics.median(hist)
        if price < med * 0.5:
            out.append(_L(f"{i + 1}-tovar ({hs}): birlik narxi {price:,.2f} USD/{unit} — tizimdagi {len(hist)} ta deklaratsiya "
                          f"medianasidan ({med:,.2f}) {100 - price / med * 100:.0f}% past. Bojxona qiymati tekshiruvga tushishi "
                          f"mumkin — invoys, to'lov va narxni asoslovchi hujjatlarni tayyorlang.".replace(",", " "),
                          f"Товар {i + 1} ({hs}): цена {price:,.2f} USD/{unit} — на {100 - price / med * 100:.0f}% ниже медианы "
                          f"{len(hist)} деклараций в системе ({med:,.2f}). Таможенная стоимость может попасть на проверку — "
                          f"подготовьте инвойс, платёжные и подтверждающие цену документы.".replace(",", " ")))
    return out


def review_extras(u, j, decl):
    """Deklaratsiya tekshiruv sahifasi uchun qo'shimcha bloklar."""
    docs = req_docs(decl)
    return {"req_docs": docs, "client_msg": client_message(decl, docs), "price_risk": price_risk(decl, j["id"]),
            "goods_hints": goods_hints(u, decl)}


# ================================================================== 11) aniqlik: AI natijasi va yakuniy deklaratsiya farqi
SKIP_TOP = {"number", "date", "rate", "rate_usd", "rate_eur", "rates", "post", "_rate_cur", "_regime", "_mxik_auto", "_from",
            "blank", "decl_kind"}
GROUPS = [("items.*.hs", "33"), ("items.*.description", "31"), ("items.*.gross", "35"), ("items.*.net", "38"),
          ("items.*.invoice_value", "42"), ("items.*.origin", "34"), ("items.*.qty", "41"), ("items.*.mxik", "31 (MXIK)"),
          ("items.*.duty_rate", "47"), ("items.*", "31–47"), ("exporter", "2"), ("consignee", "8"), ("financial", "9"),
          ("delivery", "20"), ("transport", "18/21/25/26"), ("documents", "44"), ("invoice", "44"), ("contract", "44"),
          ("currency", "22"), ("trade_country", "11"), ("dispatch_country", "15"), ("dest_country", "17"),
          ("declarant", "54"), ("responsible", "50"), ("previous_doc", "40"), ("payment_doc", "C"), ("bank", "28"),
          ("transport_costs", "45"), ("", "boshqa")]


def _flat(o, pre=""):
    out = {}
    if isinstance(o, dict):
        for k, v in o.items():
            if str(k).startswith("_") or (not pre and k in SKIP_TOP):
                continue
            out.update(_flat(v, f"{pre}{k}."))
    elif isinstance(o, list):
        for i, v in enumerate(o):
            out.update(_flat(v, f"{pre}{i}."))
    else:
        v = o
        if isinstance(v, str):
            v = v.strip() or None
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            v = round(float(v), 3)
        out[pre.rstrip(".")] = v
    return out


def _group(path):
    p = re.sub(r"^items\.\d+", "items.*", path)
    for pat, g in GROUPS:
        if pat and (p == pat or p.startswith(pat + ".")):
            return g
    return "boshqa"


def _norm(d):
    """Tizim o'zi bajaradigan o'zgarishlar (tozalash, rejim qoidalari) ikkala tomonda bir xil qo'llanadi."""
    d = copy.deepcopy(d or {})
    for fn in ("strip_closed", "regime_rules"):
        try:
            from . import aisdb
            getattr(aisdb, fn)(d)
        except Exception:
            pass
    try:
        from gtd.build import sanitize
        sanitize(d)
    except Exception:
        pass
    return d


def edits_of(decl0, decl):
    decl0, decl = copy.deepcopy(decl0 or {}), copy.deepcopy(decl or {})
    dc = (decl.get("declarant") or {}) if isinstance(decl.get("declarant"), dict) else {}
    if dc.get("contract") and isinstance(decl0.get("declarant"), dict) and not decl0["declarant"].get("contract"):
        decl0["declarant"]["contract"] = dc["contract"]          # kompaniyadan avtomatik qo'yiladi — tuzatish emas
    a, b = _flat(_norm(decl0)), _flat(_norm(decl))
    changed = [k for k in set(a) | set(b) if (a.get(k) not in (None, "")) or (b.get(k) not in (None, ""))
               if a.get(k) != b.get(k)]
    groups = sorted({_group(k) for k in changed})
    return {"n": len(changed), "grafas": groups}


# ================================================================== yig'ilgan «XML tayyor» ilmog'i
def after_build(u, j, decl, result):
    """XML muvaffaqiyatli yasalgandan keyin: tovarlar bazasi, aniqlik, taklif mukofoti."""
    try:
        goods_save(u, j, decl)
    except Exception:
        pass
    try:
        jj = db.q("SELECT decl0 FROM jobs WHERE id=?", (j["id"],), one=True)
        if jj and jj["decl0"]:
            result["edits"] = edits_of(json.loads(jj["decl0"]), decl)
    except Exception:
        pass
    try:
        ref_reward(u)
    except Exception:
        pass
    return result


# ================================================================== 10) taklif dasturi
REF_BONUS = 5


def ref_code(u):
    if u["ref_code"]:
        return u["ref_code"]
    for _ in range(5):
        code = secrets.token_hex(3).upper()
        if not db.q("SELECT id FROM users WHERE ref_code=?", (code,), one=True):
            db.ex("UPDATE users SET ref_code=? WHERE id=?", (code, u["id"]))
            return code
    return None


def remember_ref(request):
    code = re.sub(r"[^A-Fa-f0-9]", "", request.query_params.get("ref", ""))[:12].upper()
    if code:
        request.session["ref"] = code


def on_register(request, uid):
    try:                                         # ro'yxatdan o'tishda «Roziman» belgisi — oferta va maxfiylik qabul qilindi
        from .legal import accept
        accept(uid, request)
    except Exception:
        pass
    code = request.session.get("ref")
    if not code:
        return
    r = db.q("SELECT id FROM users WHERE ref_code=?", (code,), one=True)
    if r and r["id"] != uid:
        db.ex("UPDATE users SET ref_by=? WHERE id=?", (r["id"], uid))


def ref_reward(u):
    u = db.q("SELECT * FROM users WHERE id=?", (u["id"],), one=True)
    if not u or not u["ref_by"] or u["ref_rewarded"]:
        return
    if _rowcount("UPDATE users SET ref_rewarded=1 WHERE id=? AND ref_rewarded=0", (u["id"],)) == 0:
        return
    add_credits(u["ref_by"], REF_BONUS)
    ref = db.q("SELECT * FROM users WHERE id=?", (u["ref_by"],), one=True)
    db.audit(None, "taklif mukofoti", f"#{u['ref_by']}", u["ref_by"], f"+{REF_BONUS} amal ({u['login']})")
    if ref:
        _notify_user(ref, f"AIS asistent: siz taklif qilgan {u['name'] or u['login']} birinchi deklaratsiyasini tayyorladi — "
                          f"sizga +{REF_BONUS} amal qo'shildi. / Приглашённый вами пользователь подготовил первую "
                          f"декларацию — вам начислено +{REF_BONUS} действий.")


@app.get("/taklif", response_class=HTMLResponse)
def referral_page(request: Request):
    u = user(request)
    code = ref_code(u)
    from .main import SITE_URL
    rows = db.q("SELECT name, login, created, ref_rewarded FROM users WHERE ref_by=? ORDER BY id DESC", (u["id"],))
    return render(request, "referral.html", u, link=f"{SITE_URL}/register?ref={code}", rows=rows, bonus=REF_BONUS)


# ================================================================== 5) kiruvchi hujjatlar: Telegram bot va mijoz havolasi
def inbox_dir(uid):
    p = os.path.join(db.UPLOADS, f"u{uid}", "inbox")
    os.makedirs(p, exist_ok=True)
    return p


def inbox_add(uid, src, label, name, data):
    ext = os.path.splitext(name)[1].lower()
    if ext not in ALLOWED:
        raise ValueError(f"{name}: bu fayl turi qabul qilinmaydi")
    if len(data) > MAX_FILE:
        raise ValueError(f"{name}: fayl 30 MB dan katta")
    safe = re.sub(r"[^\w.\-]+", "_", os.path.basename(name))[:120]
    path = os.path.join(inbox_dir(uid), f"{secrets.token_hex(4)}_{safe}")
    with open(path, "wb") as f:
        f.write(data)
    return db.ex("INSERT INTO inbox(user_id,src,label,name,path,size,created) VALUES(?,?,?,?,?,?,?)",
                 (uid, src, (label or "")[:80], os.path.basename(name)[:160], path, len(data), db.now()))


def inbox_files(uid, ids):
    """Deklaratsiyaga biriktirish: tanlangan kiruvchi fayllar → [{"name","path"}] (nusxa ish papkasiga)."""
    out = []
    for i in ids:
        r = db.q("SELECT * FROM inbox WHERE id=? AND user_id=?", (i, uid), one=True)
        if r and os.path.exists(r["path"]):
            out.append({"name": r["name"], "path": r["path"], "_inbox": r["id"]})
    return out


def inbox_mark(ids, jid):
    for i in ids:
        db.ex("UPDATE inbox SET used_job=? WHERE id=?", (jid, i))


def inbox_recent(uid, days=30):
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    return db.q("SELECT * FROM inbox WHERE user_id=? AND created>=? ORDER BY used_job IS NOT NULL, id DESC LIMIT 60", (uid, since))


def bot_username():
    name = db.get_setting("tg_bot_username")
    if name:
        return name
    from .extra import _tg
    try:
        r = _tg("getMe") or {}
        name = (r.get("result") or {}).get("username")
        if name:
            db.set_setting("tg_bot_username", name)
    except Exception:
        name = None
    return name


def users_bot_on():
    return db.get_setting("tg_users_bot") == "1" and bool(db.get_setting("tg_token"))


@app.get("/inbox", response_class=HTMLResponse)
def inbox_page(request: Request):
    u = user(request)
    rows = db.q("SELECT * FROM inbox WHERE user_id=? ORDER BY id DESC LIMIT 200", (u["id"],))
    links = db.q("SELECT * FROM client_links WHERE user_id=? ORDER BY id DESC", (u["id"],))
    from .main import SITE_URL
    tg = None
    if users_bot_on():
        tg = {"linked": bool(u["tg_chat_id"]), "bot": bot_username(), "code": u["tg_link"]}
    return render(request, "inbox.html", u, rows=rows, links=links, site=SITE_URL, tg=tg)


@app.post("/inbox/tg-link")
def inbox_tg_link(request: Request, off: str = Form("")):
    u = user(request)
    if off:
        db.ex("UPDATE users SET tg_chat_id=NULL, tg_link=NULL WHERE id=?", (u["id"],))
        flash(request, "Telegram uzildi")
    else:
        db.ex("UPDATE users SET tg_link=? WHERE id=?", (secrets.token_urlsafe(12).replace("-", "x").replace("_", "y"), u["id"]))
    return RedirectResponse("/inbox#tg", 303)


@app.get("/inbox/{iid}/file")
def inbox_file(request: Request, iid: int):
    u = user(request)
    r = db.q("SELECT * FROM inbox WHERE id=? AND user_id=?", (iid, u["id"]), one=True)
    if not r or not os.path.exists(r["path"]):
        return RedirectResponse("/inbox", 303)
    return FileResponse(r["path"], filename=r["name"])


@app.post("/inbox/{iid}/delete")
def inbox_delete(request: Request, iid: int):
    u = user(request)
    r = db.q("SELECT * FROM inbox WHERE id=? AND user_id=?", (iid, u["id"]), one=True)
    if r:
        if not r["used_job"]:
            try:
                os.remove(r["path"])
            except OSError:
                pass
        db.ex("DELETE FROM inbox WHERE id=?", (iid,))
    return RedirectResponse("/inbox", 303)


@app.post("/inbox/upload")
async def inbox_upload(request: Request, files: list[UploadFile] = File(...)):
    u = user(request)
    n = 0
    try:
        for f in files or []:
            if f and f.filename:
                inbox_add(u["id"], "sayt", "", f.filename, await f.read())
                n += 1
    except ValueError as e:
        flash(request, str(e), "err")
        return RedirectResponse("/inbox", 303)
    flash(request, f"{n} ta fayl qo'shildi / Добавлено файлов: {n}")
    return RedirectResponse("/inbox", 303)


@app.post("/inbox/links/new")
def link_new(request: Request, label: str = Form("")):
    u = user(request)
    if db.q("SELECT COUNT(*) n FROM client_links WHERE user_id=?", (u["id"],), one=True)["n"] >= 50:
        flash(request, "Havolalar soni 50 tadan oshmasin", "err")
        return RedirectResponse("/inbox#links", 303)
    db.ex("INSERT INTO client_links(user_id,token,label,created) VALUES(?,?,?,?)",
          (u["id"], secrets.token_urlsafe(18), label.strip()[:80] or "Mijoz", db.now()))
    return RedirectResponse("/inbox#links", 303)


@app.post("/inbox/links/{lid}")
def link_toggle(request: Request, lid: int, action: str = Form("off")):
    u = user(request)
    if action == "delete":
        db.ex("DELETE FROM client_links WHERE id=? AND user_id=?", (lid, u["id"]))
    else:
        db.ex("UPDATE client_links SET active=? WHERE id=? AND user_id=?", (1 if action == "on" else 0, lid, u["id"]))
    return RedirectResponse("/inbox#links", 303)


_UPL = {}


def _upl_limited(key, n=40, window=3600):
    now = time.time()
    lst = [t for t in _UPL.get(key, []) if now - t < window]
    _UPL[key] = lst
    return len(lst) >= n


@app.get("/yuklash/{token}", response_class=HTMLResponse)
def client_upload_page(request: Request, token: str, ok: int = 0):
    lk = db.q("SELECT l.*, u.name uname, u.org FROM client_links l JOIN users u ON u.id=l.user_id WHERE l.token=? AND l.active=1",
              (token,), one=True)
    return T.TemplateResponse(request, "client_upload.html", {"lk": lk, "ok": ok, "token": token})


@app.post("/yuklash/{token}")
async def client_upload(request: Request, token: str, files: list[UploadFile] = File(...), note: str = Form("")):
    lk = db.q("SELECT * FROM client_links WHERE token=? AND active=1", (token,), one=True)
    if not lk:
        return RedirectResponse(f"/yuklash/{token}", 303)
    ip = _ip(request)
    names = []
    for f in (files or [])[:20]:
        if not f or not f.filename:
            continue
        if _upl_limited(f"{token}|{ip}") or _upl_limited(token, 200):
            break
        try:
            inbox_add(lk["user_id"], "havola", lk["label"] + (f" — {note.strip()[:60]}" if note.strip() else ""),
                      f.filename, await f.read())
            names.append(f.filename)
            _UPL.setdefault(f"{token}|{ip}", []).append(time.time())
            _UPL.setdefault(token, []).append(time.time())
        except ValueError:
            continue
    if names:
        db.ex("UPDATE client_links SET uploads=uploads+? WHERE id=?", (len(names), lk["id"]))
        owner = db.q("SELECT * FROM users WHERE id=?", (lk["user_id"],), one=True)
        _notify_user(owner, f"AIS asistent: «{lk['label']}» havolasi orqali {len(names)} ta hujjat keldi: "
                            + ", ".join(names)[:300] + "\nSaytda: Kiruvchi hujjatlar")
    return RedirectResponse(f"/yuklash/{token}?ok={len(names)}", 303)


# ---- Telegram bot: long polling (admin yoqsa)
_bot_started = False
BOT_HELP = ("AIS asistent boti.\nHujjatlarni (PDF, rasm, Excel) shu yerga yuboring — ular saytdagi «Kiruvchi hujjatlar» "
            "bo'limiga tushadi va deklaratsiya yaratishda tanlanadi.\nAvval saytda: Kiruvchi hujjatlar → «Telegram'ni ulash».\n\n"
            "Бот AIS asistent. Отправляйте сюда документы (PDF, фото, Excel) — они попадут в раздел «Входящие документы» "
            "на сайте. Сначала на сайте: Входящие документы → «Подключить Telegram».")


def _bot_download(file_id):
    from .extra import _tg
    r = _tg("getFile", {"file_id": file_id}) or {}
    fp = (r.get("result") or {}).get("file_path")
    if not fp:
        raise ValueError("fayl topilmadi")
    url = f"https://api.telegram.org/file/bot{db.get_setting('tg_token')}/{fp}"
    with urllib.request.urlopen(url, timeout=60) as resp:
        return resp.read(), fp


def _bot_handle(m):
    from .extra import _tg
    chat = m.get("chat") or {}
    if chat.get("type") != "private":
        return
    cid = str(chat.get("id"))
    say = lambda t: _tg("sendMessage", {"chat_id": cid, "text": t})
    text = (m.get("text") or "").strip()
    if text.startswith("/start"):
        db.set_setting("tg_last_private", json.dumps({"id": cid, "name": (chat.get("first_name") or "") + " "
                                                      + ("@" + chat["username"] if chat.get("username") else "")}))
        arg = text[6:].strip()
        if arg:
            u = db.q("SELECT * FROM users WHERE tg_link=? AND active=1", (arg,), one=True)
            if u:
                db.ex("UPDATE users SET tg_chat_id=?, tg_link=NULL WHERE id=?", (cid, u["id"]))
                say(f"✅ Ulandi: {u['name'] or u['login']}. Endi hujjatlarni shu yerga yuboring.\n"
                    f"✅ Подключено. Теперь отправляйте документы сюда.")
                return
            say("Havola eskirgan. Saytda qaytadan «Telegram'ni ulash» ni bosing. / Ссылка устарела — нажмите «Подключить Telegram» снова.")
            return
        say(BOT_HELP)
        return
    doc = m.get("document")
    photo = (m.get("photo") or [None])[-1]
    if not doc and not photo:
        if text:
            say(BOT_HELP)
        return
    u = db.q("SELECT * FROM users WHERE tg_chat_id=? AND active=1", (cid,), one=True)
    if not u:
        say("Bu Telegram hech bir akkauntga ulanmagan.\n" + BOT_HELP)
        return
    size = (doc or photo).get("file_size") or 0
    if size > 20 * 1024 * 1024:
        say("Telegram bot orqali 20 MB gacha fayl qabul qilinadi — kattasini saytga yuklang. / До 20 МБ; больше — загрузите на сайте.")
        return
    try:
        data, fp = _bot_download((doc or photo)["file_id"])
        name = (doc or {}).get("file_name") or f"photo_{datetime.now():%Y%m%d_%H%M%S}{os.path.splitext(fp)[1] or '.jpg'}"
        inbox_add(u["id"], "telegram", (m.get("caption") or "")[:80], name, data)
        say(f"✅ Qabul qilindi: {name}\nSaytda: Kiruvchi hujjatlar → deklaratsiya yaratishda tanlang.\n✅ Принято.")
    except ValueError as e:
        say(f"⚠️ {e}. Qabul qilinadi: PDF, JPG, PNG, WEBP, XLSX, XLS, CSV, TXT.")
    except Exception:
        say("⚠️ Faylni yuklab bo'lmadi, qayta yuboring. / Не удалось загрузить файл, отправьте ещё раз.")


def _bot_loop():
    from .extra import _tg
    offset = int(db.get_setting("tg_offset") or 0)
    while True:
        if not users_bot_on():
            time.sleep(30)
            continue
        try:
            r = _tg("getUpdates", {"offset": str(offset + 1), "timeout": "25", "allowed_updates": '["message"]'}, timeout=35) or {}
            for upd in r.get("result") or []:
                offset = max(offset, int(upd.get("update_id", 0)))
                db.set_setting("tg_offset", str(offset))
                if upd.get("message"):
                    try:
                        _bot_handle(upd["message"])
                    except Exception:
                        pass
        except Exception:
            time.sleep(10)


def _start_bot():
    global _bot_started
    if not _bot_started and not os.environ.get("AIS_NO_BG"):
        _bot_started = True
        threading.Thread(target=_bot_loop, daemon=True).start()


_start_bot()


@app.post("/admin/tgbot")
def admin_tgbot(request: Request, on: str = Form("")):
    me = user(request, admin=True)
    db.set_setting("tg_users_bot", "1" if on else "0")
    db.audit(me, "mijozlar botini " + ("yoqdi" if on else "o'chirdi"))
    flash(request, "Saqlandi")
    return RedirectResponse("/admin/settings#telegram", 303)


# ================================================================== 9) broker firma
def org_of(u):
    return db.q("SELECT * FROM orgs WHERE id=?", (u["org_id"],), one=True) if u["org_id"] else None


@app.get("/firma", response_class=HTMLResponse)
def org_page(request: Request):
    u = user(request)
    org = org_of(u)
    invite = db.q("SELECT o.*, w.name owner FROM orgs o JOIN users w ON w.id=o.owner_id WHERE o.id=?", (u["org_invite"],), one=True) \
        if u["org_invite"] else None
    members, jobs, pending = [], [], []
    if org and org["owner_id"] == u["id"]:
        m = datetime.now().strftime("%Y-%m")
        members = db.q("""SELECT us.id, us.login, us.name, us.plan, us.monthly_limit,
                          (SELECT COUNT(*) FROM jobs j WHERE j.user_id=us.id AND j.created LIKE ? AND j.status!='xato') n_m,
                          (SELECT COUNT(*) FROM jobs j WHERE j.user_id=us.id AND j.module='decl' AND j.status='tayyor'
                             AND j.created LIKE ?) xml_m,
                          (SELECT MAX(created) FROM jobs j WHERE j.user_id=us.id) last
                          FROM users us WHERE us.org_id=? ORDER BY us.id""", (m + "%", m + "%", org["id"]))
        pending = db.q("SELECT id, login, name FROM users WHERE org_invite=?", (org["id"],))
        jobs = db.q("""SELECT j.id, j.module, j.status, j.created, j.regime, j.decl_json, us.login, c.name company
                       FROM jobs j JOIN users us ON us.id=j.user_id LEFT JOIN companies c ON c.id=j.company_id
                       WHERE us.org_id=? AND j.status!='ochirilgan' ORDER BY j.id DESC LIMIT 50""", (org["id"],))
        jobs = [dict(x, number=(db.jload(x["decl_json"], {}) or {}).get("number")) for x in jobs]
    return render(request, "org.html", u, org=org, invite=invite, members=members, jobs=jobs, pending=pending)


@app.post("/firma/new")
def org_new(request: Request, name: str = Form(...)):
    u = user(request)
    if u["org_id"] or len(name.strip()) < 2:
        return RedirectResponse("/firma", 303)
    oid = db.ex("INSERT INTO orgs(name,owner_id,created) VALUES(?,?,?)", (name.strip()[:120], u["id"], db.now()))
    db.ex("UPDATE users SET org_id=?, org_invite=NULL WHERE id=?", (oid, u["id"]))
    db.audit(u, "firma yaratdi", name.strip()[:120], u["id"])
    flash(request, "Firma yaratildi")
    return RedirectResponse("/firma", 303)


@app.post("/firma/invite")
def org_invite(request: Request, login: str = Form(...)):
    u = user(request)
    org = org_of(u)
    if not org or org["owner_id"] != u["id"]:
        return RedirectResponse("/firma", 303)
    m = db.q("SELECT * FROM users WHERE login=? COLLATE NOCASE AND active=1", (login.strip(),), one=True)
    if not m or m["id"] == u["id"]:
        flash(request, "Bunday login topilmadi / Логин не найден", "err")
    elif m["org_id"]:
        flash(request, "Bu foydalanuvchi boshqa firmada / Пользователь уже в другой фирме", "err")
    else:
        db.ex("UPDATE users SET org_invite=? WHERE id=?", (org["id"], m["id"]))
        db.audit(u, "firmaga taklif qildi", m["login"], m["id"])
        _notify_user(m, f"AIS asistent: «{org['name']}» firmasi sizni a'zo bo'lishga taklif qildi. Saytda: Firma bo'limi.")
        flash(request, "Taklif yuborildi — foydalanuvchi «Firma» bo'limida qabul qilishi kerak")
    return RedirectResponse("/firma", 303)


@app.post("/firma/answer")
def org_answer(request: Request, accept: str = Form("")):
    u = user(request)
    if u["org_invite"] and not u["org_id"]:
        if accept:
            db.ex("UPDATE users SET org_id=org_invite, org_invite=NULL WHERE id=?", (u["id"],))
            db.audit(u, "firmaga qo'shildi", str(u["org_invite"]), u["id"])
        else:
            db.ex("UPDATE users SET org_invite=NULL WHERE id=?", (u["id"],))
    return RedirectResponse("/firma", 303)


@app.post("/firma/remove/{mid}")
def org_remove(request: Request, mid: int):
    u = user(request)
    org = org_of(u)
    if org and org["owner_id"] == u["id"] and mid != u["id"]:
        db.ex("UPDATE users SET org_id=NULL WHERE id=? AND org_id=?", (mid, org["id"]))
        db.ex("UPDATE users SET org_invite=NULL WHERE id=? AND org_invite=?", (mid, org["id"]))
    elif org and mid == u["id"] and org["owner_id"] != u["id"]:        # a'zo o'zi chiqadi
        db.ex("UPDATE users SET org_id=NULL WHERE id=?", (u["id"],))
    return RedirectResponse("/firma", 303)


# ================================================================== 1) video darsliklar
VID_DIR = os.path.join(db.DATA, "videos")
VID_EXT = {".mp4": "video/mp4", ".webm": "video/webm"}


def videos():
    p = os.path.join(VID_DIR, "manifest.json")
    try:
        lst = json.load(open(p, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        lst = []
    lst = [v for v in lst if isinstance(v, dict) and v.get("slug") and os.path.exists(os.path.join(VID_DIR, v.get("file", "")))]
    return sorted(lst, key=lambda v: (int(v.get("order") or 99), v["slug"]))


def _save_manifest(lst):
    os.makedirs(VID_DIR, exist_ok=True)
    with open(os.path.join(VID_DIR, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(lst, f, ensure_ascii=False, indent=1)


def video_for(path):
    """Shu sahifaga bog'langan video (eng uzun mos prefiks)."""
    best = None
    for v in videos():
        for pre in str(v.get("pages") or "").split():
            if pre and (path == pre or (pre != "/" and path.startswith(pre))):
                if not best or len(pre) > best[0]:
                    best = (len(pre), v)
    return best[1] if best else None


T.env.globals["video_for"] = video_for
T.env.globals["packs"] = packs
T.env.globals["tg_users_bot"] = lambda: db.get_setting("tg_users_bot") == "1"


@app.get("/darslik", response_class=HTMLResponse)
def videos_page(request: Request, v: str = ""):
    vs = videos()
    cur = next((x for x in vs if x["slug"] == v), vs[0] if vs else None)
    return T.TemplateResponse(request, "darslik.html", {"vids": vs, "cur": cur, "logged": bool(request.session.get("uid"))})


@app.get("/video/{slug}")
def video_file(request: Request, slug: str):
    v = next((x for x in videos() if x["slug"] == slug), None)
    if not v:
        return Response("Not found", status_code=404)
    path = os.path.join(VID_DIR, v["file"])
    size = os.path.getsize(path)
    ctype = VID_EXT.get(os.path.splitext(path)[1].lower(), "application/octet-stream")
    rng = request.headers.get("range")
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "public, max-age=86400"}
    if rng and rng.startswith("bytes="):
        a, _, b = rng[6:].split(",")[0].partition("-")
        try:
            start = int(a) if a else max(0, size - int(b))
            end = min(int(b), size - 1) if (a and b) else size - 1
        except ValueError:
            start, end = 0, size - 1
        if start >= size:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        length = end - start + 1

        def it():
            with open(path, "rb") as f:
                f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(256 * 1024, left))
                    if not chunk:
                        break
                    left -= len(chunk)
                    yield chunk
        headers.update({"Content-Range": f"bytes {start}-{end}/{size}", "Content-Length": str(length)})
        return StreamingResponse(it(), status_code=206, media_type=ctype, headers=headers)
    return FileResponse(path, media_type=ctype, headers=headers)


@app.get("/admin/videos", response_class=HTMLResponse)
def admin_videos(request: Request):
    u = user(request, admin=True)
    return render(request, "admin_videos.html", u, vids=videos())


@app.post("/admin/videos/upload")
async def admin_video_upload(request: Request, file: UploadFile = File(...), title_uz: str = Form(...), title_ru: str = Form(""),
                             desc_uz: str = Form(""), desc_ru: str = Form(""), pages: str = Form(""), order: int = Form(50)):
    me = user(request, admin=True)
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in VID_EXT:
        flash(request, "Faqat MP4 yoki WEBM", "err")
        return RedirectResponse("/admin/videos", 303)
    os.makedirs(VID_DIR, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", title_uz.lower().replace("'", ""))[:40].strip("-") or secrets.token_hex(3)
    lst = [v for v in videos() if v["slug"] != slug]
    fname = f"{slug}-{secrets.token_hex(3)}{ext}"
    total = 0
    with open(os.path.join(VID_DIR, fname), "wb") as f:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > 400 * 1024 * 1024:
                break
            f.write(chunk)
    if total > 400 * 1024 * 1024:
        os.remove(os.path.join(VID_DIR, fname))
        flash(request, "Video 400 MB dan katta", "err")
        return RedirectResponse("/admin/videos", 303)
    lst.append({"slug": slug, "file": fname, "title_uz": title_uz.strip()[:120], "title_ru": title_ru.strip()[:120] or title_uz.strip()[:120],
                "desc_uz": desc_uz.strip()[:500], "desc_ru": desc_ru.strip()[:500], "pages": pages.strip()[:200], "order": order})
    _save_manifest(lst)
    db.audit(me, "video qo'shdi", slug)
    flash(request, "Video qo'shildi")
    return RedirectResponse("/admin/videos", 303)


@app.post("/admin/videos/{slug}")
def admin_video_edit(request: Request, slug: str, action: str = Form("save"), title_uz: str = Form(""), title_ru: str = Form(""),
                     desc_uz: str = Form(""), desc_ru: str = Form(""), pages: str = Form(""), order: int = Form(50)):
    me = user(request, admin=True)
    try:
        lst = json.load(open(os.path.join(VID_DIR, "manifest.json"), encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        lst = []
    out = []
    for v in lst:
        if v.get("slug") != slug:
            out.append(v)
            continue
        if action == "delete":
            try:
                os.remove(os.path.join(VID_DIR, v["file"]))
            except OSError:
                pass
            continue
        v.update(title_uz=title_uz.strip()[:120] or v["title_uz"], title_ru=title_ru.strip()[:120] or v.get("title_ru"),
                 desc_uz=desc_uz.strip()[:500], desc_ru=desc_ru.strip()[:500], pages=pages.strip()[:200], order=order)
        out.append(v)
    _save_manifest(out)
    db.audit(me, "videoni " + ("o'chirdi" if action == "delete" else "o'zgartirdi"), slug)
    flash(request, "Saqlandi")
    return RedirectResponse("/admin/videos", 303)


# ================================================================== 2) demo (ro'yxatdan o'tmasdan, AI xarajatisiz)
DEMO_DECL = {
    "blank": "ED", "regime": "ИМ", "procedure": "40", "P240T1": "2", "P47T1": "1", "P55T1": "1", "P60T1": "1", "P61T1": "01",
    "P115T1": "0", "container": "0", "cv_method": "1",
    "transport": {"border_mode": "30", "inland_mode": "30",
                  "departure": {"number": "01A123BC/01XB456", "type": "MAN", "country": "860"},
                  "border": {"number": "01A123BC/01XB456", "type": "MAN", "country": "860"}},
    "delivery": {"P241T1": "02", "incoterm": "FCA", "code": "FCA", "place": "GUANGZHOU", "P53T1": "50"},
    "documents": [{"code": "220", "abbr": "ИНВ", "number": "NS-2026-117", "date": "2026-11-10"},
                  {"code": "202", "abbr": "СМР", "number": "CMR 004512", "date": "2026-11-12"},
                  {"code": "301", "abbr": "КНТ", "number": "NT/CN-08", "date": "2026-06-01"}],
    "items": [{"no": 1, "description": "Машины швейные промышленные, автоматические, прямострочные, модель NS-9000, "
                                       "новые, 2026 года выпуска",
               "brand": "NAMUNA", "hs": "8452210000", "origin": "156", "gross": 1840.0, "net": 1620.0,
               "invoice_value": 18400.0, "qty": 12, "qty_unit": "шт", "places": 12, "pkg_count": 12,
               "pkg_type": "ящики деревянные", "P16T2": "00", "duty_rate": 0,
               "goods_info": {"manufacturer": "NAMUNA MACHINERY CO., LTD", "trademark": "NAMUNA", "model": "NS-9000", "year": "2026"}}],
    "invoice": [{"number": "NS-2026-117", "date": "2026-11-10"}],
    "contract": {"number": "NT/CN-08", "date": "2026-06-01"},
    "consignee": {"name": "«NAMUNA TEKSTIL» MCHJ", "address": "Toshkent sh., Namuna ko'chasi, 1-uy", "inn": "300000001",
                  "soato": "1726277", "phone": "+998 71 000-00-00"},
    "financial": {"name": "«NAMUNA TEKSTIL» MCHJ", "address": "Toshkent sh., Namuna ko'chasi, 1-uy", "inn": "300000001",
                  "soato": "1726277"},
    "bank": {"name": "«NAMUNA BANK» ATB", "bank_inn": "200000001", "holder_inn": "300000001"},
    "declarant": {"place": "Toshkent", "name": "NAMUNA DEKLARANT", "phone": "+998 90 000-00-00"},
    "broker": {"name": "«NAMUNA BROKER» MCHJ", "address": "Toshkent sh., Namuna ko'chasi, 2-uy", "inn": "300000003"},
    "inspection": {"license": "NAMUNA-001", "license_date": None, "soato": None, "address": "Toshkent sh., Namuna ombori"},
    "exporter": {"name": "NAMUNA MACHINERY CO., LTD", "address": "CHINA, GUANGZHOU, SAMPLE ROAD 1"},
    "trade_country": "156", "dispatch_country": "156", "currency": "840", "border_post": "27001", "P62T1": "840",
    "number": "000001", "date": "2026-11-20", "rate_usd": 12000.0, "rate_eur": 13200.0, "rate": 12000.0, "_rate_cur": "840",
    "post": "26002", "_regime": "IM40",
}
DEMO_DOCS = [("invoice", "INVOICE.png", "Invoys (ingliz tilida)", "Инвойс (на английском)"),
             ("cmr", "CMR.png", "CMR (rus tilida)", "CMR (на русском)"),
             ("packing", "PACKING.png", "Packing list (xitoy/ingliz)", "Упаковочный лист (кит./англ.)")]
_DEMO = {}


def demo_result():
    if "r" not in _DEMO:
        from .main import build_all
        xml, calc, msgs, pay = build_all(copy.deepcopy(DEMO_DECL))
        _DEMO["r"] = (xml, calc, msgs, pay)
    return _DEMO["r"]


@app.get("/demo", response_class=HTMLResponse)
def demo_page(request: Request):
    err = None
    try:
        xml, calc, msgs, pay = demo_result()
    except Exception as e:                       # namuna hisoblanmasa ham sahifa ochiladi
        xml, calc, msgs, pay, err = "", {"items": []}, [], {"rows": [], "now": 0}, str(e)
    from gtd.build import box31
    it = (calc.get("items") or [{}])[0]
    try:
        b31 = box31(calc, dict(it)) if it else ""
    except Exception:
        b31 = it.get("description", "")
    return T.TemplateResponse(request, "demo.html", {"d": DEMO_DECL, "calc": calc, "pay": pay, "b31": b31, "docs": DEMO_DOCS,
                                                     "xml_head": "\n".join(xml.splitlines()[:28]), "err": err})


@app.get("/demo/xml")
def demo_xml():
    xml = demo_result()[0]
    return Response(xml, media_type="application/xml",
                    headers={"Content-Disposition": 'attachment; filename="GTD_40_ED_20_11_2026_000001_NAMUNA.xml"'})


# ================================================================== 7) ochiq sahifalar
@app.get("/kalkulyator", response_class=HTMLResponse)
def calc_page(request: Request, value: str = "", cur: str = "USD", freight: str = "", duty: str = "", excise: str = "",
              vat: str = "12", day: str = "", hs: str = ""):
    from gtd import refs
    from . import rates
    num = lambda s: float(re.sub(r"[^\d.]", "", (s or "").replace(",", ".")) or 0)
    res, err = None, None
    d = day or date.today().isoformat()
    try:
        dd = date.fromisoformat(d)
    except ValueError:
        dd, d = date.today(), date.today().isoformat()
    hs_ = re.sub(r"\D", "", hs)
    hs_info = _tn_lookup(hs_) if len(hs_) == 10 else None
    if value:
        try:
            r = rates.get(d) or rates.get((dd - timedelta(days=1)).isoformat()) or {}
            rate = 1.0 if cur == "UZS" else r.get(cur)
            usd = r.get("USD")
            if not rate or not usd:
                raise ValueError("Markaziy bank kursi olinmadi — boshqa sanani tanlang / курс ЦБ не получен")
            cv = D(str(num(value) + num(freight))) * D(str(rate))
            cv_usd = cv / D(str(usd))
            brv = refs.brv_on(dd)
            fee = brv * refs.fee_multiplier(cv_usd)
            dpct, epct, vpct = D(str(num(duty))), D(str(num(excise))), D(str(num(vat)))
            dsum = cv * dpct / 100
            esum = cv * epct / 100
            vsum = (cv + dsum + esum) * vpct / 100
            q2 = lambda x: float(x.quantize(D("1")))
            res = {"rate": rate, "usd": usd, "cv": q2(cv), "cv_usd": float(round(cv_usd, 2)), "brv": q2(brv),
                   "mult": float(refs.fee_multiplier(cv_usd)), "fee": q2(fee), "duty": q2(dsum), "excise": q2(esum),
                   "vat": q2(vsum), "total": q2(fee + dsum + esum + vsum)}
        except ValueError as e:
            err = str(e)
    return T.TemplateResponse(request, "calc.html", {"f": {"value": value, "cur": cur, "freight": freight, "duty": duty,
                                                           "excise": excise, "vat": vat, "day": d, "hs": hs},
                                                     "res": res, "err": err, "hs_info": hs_info,
                                                     "curs": ["USD", "EUR", "RUB", "CNY", "KZT", "TRY", "UZS"]})


_TN = {}


def _tn_db():
    from . import aisdb
    p = os.path.join(aisdb.AIS_DIR, "info.gs")
    if not os.path.exists(p):
        return []
    mt = os.path.getmtime(p)
    if _TN.get("t") != mt:
        c = sqlite3.connect(p)
        try:
            rows = c.execute("SELECT code, title, unit FROM tnved_code").fetchall()
        except sqlite3.Error:
            rows = []
        finally:
            c.close()
        _TN["rows"] = [(re.sub(r"\D", "", a or ""), b or "", u or "", (b or "").lower().replace("ё", "е")) for a, b, u in rows]
        _TN["t"] = mt
    return _TN["rows"]


def _tn_lookup(code):
    for c, t, u, _ in _tn_db():
        if c == code:
            return {"code": c, "title": t, "unit": u}
    return None


UNIT_TXT = {"796": "шт", "166": "кг", "006": "м", "6": "м", "055": "м2", "55": "м2", "112": "л", "113": "м3", "715": "пар",
            "163": "г", "831": "л 100% спирта", "": ""}
_QS = {}


@app.get("/kod-qidiruv", response_class=HTMLResponse)
def tn_search(request: Request, q: str = ""):
    res, limited = [], False
    q = q.strip()[:80]
    if q:
        ip = _ip(request)
        now = time.time()
        _QS[ip] = [t for t in _QS.get(ip, []) if now - t < 60] + [now]
        if len(_QS[ip]) > 40:
            limited = True
        else:
            try:                                   # ochiq statistika uchun: TN VED qidiruvlari soni
                db.ex("INSERT INTO settings(key,value) VALUES('cnt_kod_qidiruv','1') ON CONFLICT(key) "
                      "DO UPDATE SET value=CAST(CAST(value AS INTEGER)+1 AS TEXT)")
            except Exception:
                pass
            digits = re.sub(r"\D", "", q)
            words = [w for w in re.split(r"\s+", q.lower().replace("ё", "е")) if len(w) >= 2 and not w.isdigit()]
            for c, t, u, tl in _tn_db():
                if digits and len(digits) >= 2 and not words:
                    ok = c.startswith(digits)
                else:
                    ok = bool(words) and all(w[:max(3, len(w) - 2)] in tl for w in words) and (not digits or c.startswith(digits))
                if ok:
                    res.append({"code": c, "fmt": f"{c[:4]} {c[4:6]} {c[6:9]} {c[9:]}", "title": t, "unit": UNIT_TXT.get(u, u)})
                    if len(res) >= 80:
                        break
    return T.TemplateResponse(request, "tn_search.html", {"q": q, "res": res, "limited": limited, "count": len(_tn_db())})


_GUIDE = {}


def _parse_bob(text, word):
    """5-bob (ИМ 40) matnidan grafalar: [(raqam, nom, matn)]."""
    text = re.sub(r"[ \t]*(Oldingi\s+tahrirga\s+qarang|См\.?\s+предыдущую\s+редакцию)\.?[ \t]*\n?", "", text)
    pat = re.compile(r"\n\d+\)\s*(«?[\"“]?[\w]+[\"”]?»?)\s*-?\s*" + word + r"[^\n]*?[“«\"]([^”»\"]+)[”»\"]\.?", re.I)
    ms = list(pat.finditer(text))
    out = []
    for k, m in enumerate(ms):
        end = ms[k + 1].start() if k + 1 < len(ms) else len(text)
        body = text[m.end():end].strip()
        body = re.split(r"\n\d{2,3}\.\s", body)[0].strip()
        num = re.sub(r"[^\wА-Яа-я]", "", m.group(1))
        out.append((num, m.group(2).strip(), body))
    return out


def _parse_ru(text):
    """Ruscha 5-bob: «N) графа 31. «Nomi».»"""
    text = re.sub(r"[ \t]*(См\.?\s+предыдущую\s+редакцию)\.?[ \t]*\n?", "", text)
    pat = re.compile(r"\n\d+\)\s*графа\s*([\wА-Яа-я]+)\.\s*«([^»]+)»\.?", re.I)
    ms = list(pat.finditer(text))
    out = []
    for k, m in enumerate(ms):
        end = ms[k + 1].start() if k + 1 < len(ms) else len(text)
        body = re.split(r"\n\d{2,3}\.\s", text[m.end():end].strip())[0].strip()
        out.append((m.group(1).replace("С", "S"), m.group(2).strip(), body))
    return out


def guide():
    if "g" not in _GUIDE:
        base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kb2773")
        try:
            uz = json.load(open(os.path.join(base, "boblar.json"), encoding="utf-8"))["5"]["text"]
            ru = json.load(open(os.path.join(base, "boblar_ru.json"), encoding="utf-8"))["5"]["text"]
        except (OSError, KeyError, json.JSONDecodeError):
            uz = ru = ""
        g_uz = _parse_bob("\n" + uz, "grafa")
        g_ru = {n: (t, b) for n, t, b in _parse_ru("\n" + ru)}
        items = []
        seen = set()
        for n, t, b in g_uz:
            slug = n.lower().replace("с", "s").replace("s", "s")
            if slug in seen:
                continue
            seen.add(slug)
            r = g_ru.get(n) or g_ru.get(n.replace("S", "С")) or ("", "")
            items.append({"slug": slug, "n": n, "t_uz": t, "b_uz": b, "t_ru": r[0], "b_ru": r[1]})
        _GUIDE["g"] = items
    return _GUIDE["g"]


@app.get("/qollanma", response_class=HTMLResponse)
def guide_index(request: Request):
    return T.TemplateResponse(request, "guide.html", {"items": guide(), "cur": None})


@app.get("/qollanma/{slug}", response_class=HTMLResponse)
def guide_page(request: Request, slug: str):
    items = guide()
    cur = next((x for x in items if x["slug"] == slug.lower()), None)
    if not cur:
        return RedirectResponse("/qollanma", 303)
    i = items.index(cur)
    return T.TemplateResponse(request, "guide.html", {"items": items, "cur": cur,
                                                      "prev": items[i - 1] if i else None,
                                                      "next": items[i + 1] if i + 1 < len(items) else None})


# ================================================================== 11) aniqlik statistikasi (ochiq)
def accuracy_stats():
    rows = db.q("SELECT result_json FROM jobs WHERE module='decl' AND status='tayyor' AND result_json LIKE '%\"edits\"%'")
    ns, groups = [], {}
    for r in rows:
        e = (db.jload(r["result_json"], {}) or {}).get("edits") or {}
        if "n" not in e:
            continue
        ns.append(int(e["n"]))
        for g in e.get("grafas") or []:
            groups[g] = groups.get(g, 0) + 1
    total = len(ns)
    if not total:
        return {"total": 0}
    return {"total": total, "zero": round(sum(1 for n in ns if n == 0) / total * 100),
            "le3": round(sum(1 for n in ns if n <= 3) / total * 100), "median": statistics.median(ns),
            "top": sorted(groups.items(), key=lambda kv: -kv[1])[:8],
            "all_decl": db.q("SELECT COUNT(*) n FROM jobs WHERE module='decl' AND status='tayyor'", one=True)["n"]}


BENCH_TTL = 24 * 3600
_bench_busy = threading.Lock()


def bench_refresh():
    """AIS qabul qilgan haqiqiy deklaratsiyalar bo'yicha sinov (selftest) — natija qisqa ko'rinishda saqlanadi."""
    if not _bench_busy.acquire(blocking=False):
        return None
    try:
        from . import selftest
        r = selftest.run(limit_pairs=1000)
        if not r or not r.get("n"):
            return None
        n, tot = r["n"], r["n"] + len(r["fail"])
        false_x = sum(v for k, v in r["val"].items() if not any(x in k for x in selftest.KNOWN_REAL))
        nopay = sum(1 for b in r["pay_bad"] if b.get("nopay"))
        names = {"IM40": "IM 40", "IM40PND": "IM 40 (ПНД)", "ND40": "ND 40", "IM74": "IM 74", "IM70": "IM 70", "EK10": "EK 10"}
        out = {"at": db.now(), "total": tot, "built": n, "built_pct": round(n / tot * 100, 1),
               "pay_ok": r["pay_ok"], "pay_pct": round(r["pay_ok"] / n * 100, 1), "pay_bad": len(r["pay_bad"]), "pay_nopay": nopay,
               "false_xato": false_x, "real_xato": sum(r["val"].values()) - false_x,
               "regimes": [(names.get(k, k), v) for k, v in r["regimes"].most_common()],
               "pairs": r["pairs"], "pair_fields": r.get("pair_fields", 0), "pair_diff": r.get("pair_diff", 0),
               "pair_pct": round((1 - r.get("pair_diff", 0) / max(1, r.get("pair_fields", 0))) * 100, 2),
               "pairs_clean": r.get("pairs_clean", 0), "pairs_clean_pct": round(r.get("pairs_clean", 0) / max(1, r["pairs"]) * 100),
               "verified": r["pay_ok"], "ok_regimes": dict(r.get("ok_regimes") or {})}
        db.set_setting("bench_json", json.dumps(out, ensure_ascii=False))
        return out
    except Exception:
        return None
    finally:
        _bench_busy.release()


def bench_stats(kick=True):
    b = db.jload(db.get_setting("bench_json") or "", None)
    old = not b or "verified" not in b or (datetime.now() - datetime.strptime(b["at"][:19], "%Y-%m-%d %H:%M:%S")).total_seconds() > BENCH_TTL
    if old and kick and not os.environ.get("AIS_NO_BG"):
        threading.Thread(target=bench_refresh, daemon=True).start()
    return b


def suite_stats():
    """Avtomatik testlar soni (tests/ papkasidan) va servisda tayyorlangan deklaratsiyalar."""
    tests, files = 0, []
    d = os.path.join(os.path.dirname(os.path.dirname(__file__)), "tests")
    names = {"test_build": ("XML yasash va to'lovlar", "Сборка XML и платежи"), "test_validate": ("Tekshiruv qoidalari", "Правила проверки"),
             "test_pnd": ("ПНД (dastlabki deklaratsiya)", "ПНД (предварительная)"), "test_web": ("Sayt sahifalari va xavfsizlik", "Страницы и безопасность"),
             "test_speed": ("Tezlik", "Скорость"), "test_scale": ("Ko'p foydalanuvchi yuklamasi", "Нагрузка многих пользователей"),
             "test_flow": ("To'liq ish jarayoni", "Полный рабочий процесс"), "test_ais_accepted": ("AIS qabul qilgan deklaratsiyalar", "Принятые АИС декларации"),
             "test_legal": ("Oferta va rozilik", "Оферта и согласие")}
    last = None
    try:
        with open(os.path.join(d, "last_run.json"), encoding="utf-8") as fh:
            last = json.load(fh)
    except (OSError, ValueError):
        last = None
    try:
        if last and last.get("files"):
            for f, k in last["files"].items():
                tests += k
                files.append((names.get(f, (f[5:], f[5:])), k))
        else:
            for f in sorted(os.listdir(d)):
                if f.startswith("test_") and f.endswith(".py"):
                    k = sum(1 for ln in open(os.path.join(d, f), encoding="utf-8") if re.match(r"\s*def test_", ln))
                    tests += k
                    files.append((names.get(f[:-3], (f[5:-3], f[5:-3])), k))
    except OSError:
        pass
    files.sort(key=lambda x: -x[1])
    rows = db.q("SELECT regime, COUNT(*) n FROM jobs WHERE module='decl' AND status IN ('tayyor','tekshirish') GROUP BY regime")
    ok = bool(last) and not last.get("failed") and last.get("passed", 0) > 0
    return {"tests": tests, "files": files, "ok": ok, "at": (last or {}).get("at"), "decl": sum(r["n"] for r in rows),
            "xml": db.q("SELECT COUNT(*) n FROM jobs WHERE module='decl' AND xml_path IS NOT NULL", one=True)["n"]}


def public_stats(b=None):
    """Ochiq raqamlar: foydalanuvchilar, to'lovchilar, amallar, tekshirilgan deklaratsiyalar va barcha rejimlar."""
    from .regimes import REGIMES
    one = lambda sql, a=(): (db.q(sql, a, one=True) or {"n": 0})["n"] or 0
    jobs = {r["module"]: r["n"] for r in db.q("SELECT module, COUNT(*) n FROM jobs WHERE status!='xato' GROUP BY module")}
    kod = int(db.get_setting("cnt_kod_qidiruv") or 0)
    prep = {r["regime"]: r["n"] for r in db.q("SELECT regime, COUNT(*) n FROM jobs WHERE module='decl' AND status!='xato' "
                                               "AND regime IS NOT NULL GROUP BY regime")}
    ver = (b or {}).get("ok_regimes") or {}
    regs = []
    for r in REGIMES:
        k = r["key"]
        regs.append({"code": f'{r["dir"]} {r["code"]}' + (" (ПНД)" if k == "IM40PND" else ""), "uz": r["uz"], "ru": r["ru"],
                     "ver": ver.get(k, 0), "prep": prep.get(k, 0)})
    verified = (b or {}).get("verified") or 0
    tested = (b or {}).get("total") or 0
    weeks, today = [], date.today()
    start = today - timedelta(days=today.weekday() + 7 * 11)
    cnt = {r["d"]: r["n"] for r in db.q("SELECT substr(created,1,10) d, COUNT(*) n FROM jobs WHERE status!='xato' AND created>=? "
                                        "GROUP BY d", (start.isoformat(),))}
    for w in range(12):
        a = start + timedelta(days=7 * w)
        weeks.append((a.strftime("%d.%m"), sum(cnt.get((a + timedelta(days=k)).isoformat(), 0) for k in range(7))))
    return {"users": one("SELECT COUNT(*) n FROM users WHERE role!='admin'"),
            "paid": one("SELECT COUNT(DISTINCT user_id) n FROM payments WHERE status='tasdiqlandi'"),
            "decl": jobs.get("decl", 0), "verified": verified, "tested": tested, "decl_all": jobs.get("decl", 0) + verified,
            "xml": one("SELECT COUNT(*) n FROM jobs WHERE module='decl' AND xml_path IS NOT NULL"),
            "tnved": jobs.get("tnved", 0) + kod, "check": jobs.get("check", 0), "tranzit": jobs.get("tranzit", 0),
            "actions": sum(jobs.values()) + kod + verified, "weeks": weeks, "wmax": max([n for _, n in weeks] + [1]),
            "regimes": regs, "reg_max": max([x["ver"] + x["prep"] for x in regs] + [1])}


@app.get("/aniqlik", response_class=HTMLResponse)
def accuracy_page(request: Request):
    b = bench_stats()
    return T.TemplateResponse(request, "accuracy.html", {"st": public_stats(b), "b": b, "t": suite_stats()})


# ================================================================== sayt xaritasi uchun
def public_paths():
    out = [("/demo", "0.9", "monthly"), ("/darslik", "0.8", "weekly"), ("/kalkulyator", "0.8", "monthly"),
           ("/kod-qidiruv", "0.8", "monthly"), ("/qollanma", "0.8", "monthly"), ("/aniqlik", "0.5", "weekly")]
    out += [(f"/qollanma/{g['slug']}", "0.6", "yearly") for g in guide()]
    return out
