"""AIS «Декларант» bazasi bilan ishlash: ma'lumotnomalar, STIR bo'yicha kompaniya, namunasiz shablon."""
import json
import re

from fastapi import Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from . import aisdb, db
from .main import app, flash, own_company, render, user


def can_ais(u):
    """AIS bazasidagi mijozlar ma'lumoti faqat brokerning o'ziga (admin) ko'rinadi."""
    return u["role"] == "admin" and aisdb.available()


# ---------------------------------------------------------------- admin: baza holati
@app.get("/admin/ais", response_class=HTMLResponse)
def ais_page(request: Request):
    u = user(request, admin=True)
    st = aisdb.status()
    have = {re.sub(r"\D", "", c["inn"] or "") for c in db.q("SELECT inn FROM companies WHERE user_id=?", (u["id"],))}
    comps = []
    if aisdb.available():
        for inn, e in sorted(aisdb.companies().items(), key=lambda kv: -len(kv[1]["decls"])):
            regs = {}
            for x in e["decls"]:
                k = x["regime"] + (" ПНД" if x["kind"] == "ПНД" else "")
                regs[k] = regs.get(k, 0) + 1
            comps.append({"inn": inn, "name": e["name"], "n": len(e["decls"]), "regs": regs,
                          "last": e["decls"][0]["date"], "added": inn in have})
    return render(request, "admin_ais.html", u, st=st, comps=comps)


@app.post("/admin/ais/refresh")
def ais_refresh(request: Request, src: str = Form("")):
    u = user(request, admin=True)
    if src.strip():
        db.set_setting("ais_src_dir", src.strip())
    try:
        n = aisdb.refresh()
        db.audit(u, "AIS ma'lumotnomalarini yangiladi", json.dumps(n))
        flash(request, f"Yangilandi: postlar {n['posts']}, banklar {n['banks']}, omborlar {n['warehouses']}, "
                       f"rejimlar {n['modes']}, kompaniyalar {n['companies']}")
    except FileNotFoundError as e:
        flash(request, f"AIS bazasi topilmadi: {e}. Papka yo'lini tekshiring.", "err")
    except Exception as e:
        flash(request, f"Xato: {e}", "err")
    return RedirectResponse("/admin/ais", 303)


# ---------------------------------------------------------------- API
@app.get("/api/ais/company")
def api_company(request: Request, inn: str = ""):
    u = user(request)
    if not can_ais(u):
        return JSONResponse({"found": False})
    e = aisdb.company(inn)
    if not e:
        return JSONResponse({"found": False})
    lat = {"ИМ": "IM", "ЭК": "EK", "НД": "ND", "ТР": "TR"}
    regs = sorted({lat.get(x["regime"][:2], x["regime"][:2]) + x["regime"][2:] + ("PND" if x["kind"] == "ПНД" else "")
                   for x in e["decls"]})
    return JSONResponse({"found": True, "inn": e["inn"], "name": e["name"], "n": len(e["decls"]),
                         "regimes": regs, "last": e["decls"][0]["date"]})


@app.get("/api/ais/refs")
def api_refs(request: Request, kind: str = "banks", q: str = ""):
    user(request)
    R = aisdb.refs()
    rows = R.get(kind) if kind in ("banks", "warehouses", "posts") else None
    if not rows:
        return JSONResponse([])
    full = [w for w in _fold(q).split() if w not in _STOP]
    if not full:
        return JSONResponse([])
    words = [w if w.isdigit() or len(w) <= 6 else w[:6] for w in full]   # «мирабадский» ≈ «миробод»
    scored = []
    for r in rows:
        hay = _fold(" ".join(str(v) for v in r.values()))
        if all(w in hay for w in words):
            nm = _fold(r.get("name", "") or r.get("code", ""))
            sc = sum((2 if f in hay else 1) + (2 if w in nm else 0) for f, w in zip(full, words)) \
                + (3 if any(str(r.get(k, "")) == q.strip() for k in ("mfo", "inn", "code", "license")) else 0)
            scored.append((-sc, len(str(r.get("name", ""))), r))
    scored.sort(key=lambda x: (x[0], x[1]))
    seen, out = set(), []
    for _, _, r in scored:
        k = json.dumps(r, sort_keys=True, ensure_ascii=False)
        if k not in seen:
            seen.add(k)
            out.append(r)
        if len(out) >= 30:
            break
    return JSONResponse(out)


_STOP = {"filial", "filiali", "filiala", "fil", "bank", "banka", "banki", "banku", "at", "atb", "akb", "aj", "atib", "sh", "t", "g",
         "shahar", "gorad", "gorod"}


_TR = {"а": "a", "б": "b", "в": "v", "г": "g", "ғ": "g", "д": "d", "е": "e", "ё": "e", "ж": "j", "з": "z", "и": "i", "й": "i",
       "к": "k", "қ": "k", "л": "l", "м": "m", "н": "n", "о": "a", "ў": "a", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
       "ф": "f", "х": "h", "ҳ": "h", "ц": "s", "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "", "ы": "i", "ь": "", "э": "e", "ю": "yu",
       "я": "ya"}


def _fold(t):
    """Kirill/lotin, o/a, q/k, x/h farqlarisiz qidiruv uchun: «Мирабадский», «Миробод», «mirobod» → bir xil."""
    t = str(t).lower().replace("o'", "a").replace("g'", "g").replace("ʻ", "").replace("’", "")
    t = "".join(_TR.get(ch, ch) for ch in t)
    t = t.replace("kh", "h").replace("x", "h").replace("q", "k").replace("o", "a").replace("c", "s").replace("y", "i")
    t = re.sub(r"[`'\"«»().,;:/\\-]", " ", t)
    return re.sub(r"\s+", " ", t)


# ---------------------------------------------------------------- kompaniya STIR bo'yicha
def _save_templates(c, inn):
    """AIS bazasidan faqat kompaniyaning doimiy rekvizitlari olinadi (oldingi deklaratsiya shablon sifatida saqlanmaydi).
    Qaytaradi: AIS'da shu STIR bo'yicha uchragan rejimlar ro'yxati (xabar uchun)."""
    e = aisdb.company(inn)
    if not e:
        return []
    req, _ = aisdb.latest_requisites(inn)
    if req:
        old = db.jload(c["req_json"], {}) if c["req_json"] else {}
        if isinstance(old, dict) and old.get("broker_contract"):
            req["broker_contract"] = old["broker_contract"]
        db.ex("UPDATE companies SET req_json=? WHERE id=?", (json.dumps(req, ensure_ascii=False), c["id"]))
    return sorted({str(x.get("regime") or "") for x in e["decls"] if x.get("regime")})


@app.post("/companies/ais")
def company_from_ais(request: Request, inn: str = Form(...)):
    u = user(request, admin=True)
    from .extra import company_limit_ok
    inn = re.sub(r"\D", "", inn)
    e = aisdb.company(inn)
    if not e:
        flash(request, "Bu STIR AIS bazasida topilmadi", "err")
        return RedirectResponse("/companies", 303)
    ex = db.q("SELECT * FROM companies WHERE user_id=? AND inn=?", (u["id"], inn), one=True)
    if ex:
        keys = _save_templates(ex, inn)
        flash(request, "Rekvizitlar AIS bazasidan yangilandi — tekshirib saqlang")
        return RedirectResponse(f"/company/{ex['id']}", 303)
    if not company_limit_ok(u):
        flash(request, "Tarifingizdagi kompaniya yacheykalari soni tugadi", "err")
        return RedirectResponse("/companies", 303)
    cid = db.ex("INSERT INTO companies(user_id,name,inn,created) VALUES(?,?,?,?)",
                (u["id"], e["name"][:200], inn, db.now()))
    c = own_company(u, cid)
    keys = _save_templates(c, inn)
    db.audit(u, "kompaniyani AIS bazasidan qo'shdi", e["name"], u["id"])
    flash(request, "Kompaniya AIS bazasidan qo'shildi — rekvizitlarni tekshirib saqlang")
    return RedirectResponse(f"/company/{cid}", 303)


@app.post("/company/{cid}/ais-sync")
def company_ais_sync(request: Request, cid: int):
    u = user(request, admin=True)
    c = own_company(u, cid)
    req, _ = aisdb.latest_requisites(c["inn"]) if c["inn"] else ({}, None)
    if req:
        old = db.jload(c["req_json"], {}) if c["req_json"] else {}
        if isinstance(old, dict) and old.get("broker_contract"):
            req["broker_contract"] = old["broker_contract"]
        db.ex("UPDATE companies SET req_json=? WHERE id=?", (json.dumps(req, ensure_ascii=False), c["id"]))
    flash(request, "Rekvizitlar AIS bazasidan olindi — tekshirib saqlang / Реквизиты взяты из базы АИС — проверьте и сохраните"
          if req else "AIS bazasida bu STIR bo'yicha deklaratsiya yo'q", "ok" if req else "err")
    return RedirectResponse(f"/company/{cid}", 303)


# ---------------------------------------------------------------- doimiy rekvizitlar (namunasiz)
REQ_FORM = [
    # (blok, kalit, uz, ru)
    ("consignee", "name", "8-grafa: nomi", "Графа 8: наименование"),
    ("consignee", "address", "8-grafa: manzil", "Графа 8: адрес"),
    ("consignee", "address2", "8-grafa: qo'shimcha", "Графа 8: доп. сведения"),
    ("consignee", "inn", "8-grafa: STIR", "Графа 8: ИНН"),
    ("consignee", "soato", "8-grafa: tuman (SOATO)", "Графа 8: район (СОАТО)"),
    ("consignee", "phone", "8-grafa: telefon", "Графа 8: телефон"),
    ("financial", "name", "9-grafa: nomi", "Графа 9: наименование"),
    ("financial", "address", "9-grafa: manzil", "Графа 9: адрес"),
    ("financial", "inn", "9-grafa: STIR", "Графа 9: ИНН"),
    ("financial", "soato", "9-grafa: tuman (SOATO)", "Графа 9: район (СОАТО)"),
    ("bank", "name", "28-grafa: bank nomi", "Графа 28: банк"),
    ("bank", "bank_inn", "28-grafa: bank STIR", "Графа 28: ИНН банка"),
    ("bank", "holder_inn", "28-grafa: hisob egasi STIR", "Графа 28: ИНН владельца счёта"),
    ("_", "P30T2", "31-grafa 11-band: 01 — davlat xaridi, 02 — emas (odatiy)", "Графа 31 п. 11: 01 — госзакупка, 02 — нет (обычно)"),
]


def company_req(c):
    """Kompaniyaning doimiy rekvizitlari: saqlangan → asosiy shablondan → AIS bazasidan."""
    req = db.jload(c["req_json"]) if c["req_json"] else None
    if isinstance(req, dict):                   # faqat doimiy grafalar (8, 9, 28, 31-11); 7/30/50/C — har deklaratsiyada
        req = aisdb.clean_req(req)
    if req:
        return req, "saved"
    if c["template_json"]:
        return aisdb.requisites_of(db.jload(c["template_json"])), "template"
    return {}, ""


@app.post("/company/{cid}/req")
async def company_req_save(request: Request, cid: int):
    u = user(request)
    c = own_company(u, cid)
    form = await request.form()
    req = {}
    for blk, k, _, _ in REQ_FORM:
        v = str(form.get(f"{blk}.{k}") or "").strip()[:300]
        if not v:
            continue
        if k in ("inn", "bank_inn", "holder_inn", "payer_inn", "pinfl"):
            v = re.sub(r"\D", "", v)
        if blk == "_":
            req[k] = v
        else:
            req.setdefault(blk, {})[k] = v
    old = db.jload(c["req_json"], {}) if c["req_json"] else {}
    if isinstance(old, dict) and old.get("broker_contract"):     # alohida formadan saqlanadi — bu yerda o'chmasin
        req["broker_contract"] = old["broker_contract"]
    cons_inn = (req.get("consignee") or {}).get("inn")
    if req.get("bank") and cons_inn and not req["bank"].get("holder_inn"):   # 28-grafa hisob egasi = 8-grafa STIR
        req["bank"]["holder_inn"] = cons_inn
    db.ex("UPDATE companies SET req_json=?, inn=COALESCE(NULLIF(inn,''),?) WHERE id=?",
          (json.dumps(req, ensure_ascii=False), (req.get("consignee") or {}).get("inn"), c["id"]))
    flash(request, "Rekvizitlar saqlandi — endi namunasiz deklaratsiya qilish mumkin")
    return RedirectResponse(f"/company/{cid}#req", 303)


def broker_contract_text(c):
    """54-grafa 4-band: broker bilan shartnoma — AIS formatida «7 от 06.11.2026г» (60 belgigacha)."""
    try:
        bc = (db.jload(c["req_json"], {}) or {}).get("broker_contract") or {}
    except (TypeError, KeyError, IndexError):
        return None
    if not isinstance(bc, dict) or not bc.get("number"):
        return None
    t = str(bc["number"]).strip()
    d = str(bc.get("date") or "")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
        t += f" от {d[8:10]}.{d[5:7]}.{d[:4]}г"
    return t[:60]


@app.post("/company/{cid}/broker_contract")
async def company_broker_contract(request: Request, cid: int):
    u = user(request)
    c = own_company(u, cid)
    form = await request.form()
    num = str(form.get("number") or "").strip()[:40]
    d = str(form.get("date") or "").strip()
    if d and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
        d = ""
    req = db.jload(c["req_json"], {}) if c["req_json"] else {}
    if not isinstance(req, dict):
        req = {}
    if num:
        req["broker_contract"] = {"number": num, "date": d or None}
    else:
        req.pop("broker_contract", None)
    db.ex("UPDATE companies SET req_json=? WHERE id=?", (json.dumps(req, ensure_ascii=False), c["id"]))
    db.audit(u, "broker shartnomasini saqladi" if num else "broker shartnomasini o'chirdi", c["name"], c["id"])
    flash(request, "Broker bilan shartnoma saqlandi — 54-grafaga yoziladi" if num else "Broker bilan shartnoma o'chirildi")
    return RedirectResponse(f"/company/{cid}#bcontract", 303)


def auto_template(u, c, key, new_inn=""):
    """Namuna XML bo'lmasa shablon tuzish. Qaytaradi (shablon, manba) yoki (None, sabab)."""
    inn = re.sub(r"\D", "", (c["inn"] if c else new_inn) or "")
    own, _ = company_req(c) if c else ({}, "")
    branch = (own.get("consignee") or {}).get("name") or (c["name"] if c else "")
    req = {}                    # asos: skelet (faqat tuzilma) + kompaniya rekvizitlari; oldingi deklaratsiya shablon emas
    if c:
        req, _ = company_req(c)
    if not req and can_ais(u) and inn:
        req, _ = aisdb.latest_requisites(inn)
    if not req or not (req.get("consignee") or {}).get("name"):
        return None, "rekvizit yo'q"
    t = aisdb.build_template(key, req)
    if not t:
        return None, "skelet yo'q"
    if can_ais(u):                 # 14 va 54-grafa: brokerning o'z ma'lumoti (profil bo'sh bo'lsa ham)
        for k, v in aisdb.own_broker().items():
            t.setdefault(k, v)
    return t, "namunasiz (rekvizitlar + rejim qoidalari)"


def auto_possible(u, c, key):
    if c and c["req_json"] and company_req(c)[1] == "saved":
        return True
    if c and c["template_json"] and aisdb.skeleton(key):
        return True
    if can_ais(u) and c and c["inn"] and aisdb.company(c["inn"]):
        return True
    return False


REQ_NEED = [("consignee", "name", "8-grafa nomi", "графа 8: наименование"), ("consignee", "inn", "8-grafa STIR", "графа 8: ИНН"),
            ("consignee", "address", "8-grafa manzil", "графа 8: адрес"), ("consignee", "soato", "8-grafa SOATO", "графа 8: СОАТО"),
            ("financial", "name", "9-grafa nomi", "графа 9: наименование"), ("financial", "inn", "9-grafa STIR", "графа 9: ИНН"),
            ("bank", "name", "28-grafa bank", "графа 28: банк"), ("bank", "bank_inn", "28-grafa bank STIR", "графа 28: ИНН банка"),
]   # 30, 50, 7 va C-grafalar majburiy emas (foydalanuvchi talabi): yo'q bo'lsa AI hujjatlardan oladi


def req_missing(c, lang="uz"):
    """Deklaratsiya uchun kompaniyaning qaysi doimiy rekvizitlari yetishmaydi."""
    req, _ = company_req(c)
    miss = []
    for blk, k, name, name_ru in REQ_NEED:
        b = req if blk == "_" else (req.get(blk) or {})
        ok = any(b.values()) if k is None else bool(b.get(k))
        if not ok:
            miss.append(name_ru if lang == "ru" else name)
    return miss


@app.get("/admin/ais/selftest", response_class=HTMLResponse)
def ais_selftest(request: Request):
    u = user(request, admin=True)
    from . import selftest
    res = selftest.run()
    if res is None:
        flash(request, "Avval AIS bazasini yangilang", "err")
        return RedirectResponse("/admin/ais", 303)
    return render(request, "admin_selftest.html", u, r=res)
