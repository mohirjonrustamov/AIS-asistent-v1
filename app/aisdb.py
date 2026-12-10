"""AIS «Декларант» (GOLD SOFT) bazasidan o'qish — faqat o'qish, nusxadan.

data.gs  — broker tergan deklaratsiyalar (DECLARATION/COMMODITY/GR44_DETALIS/GR40 ...)
info.gs  — ma'lumotnomalar (postlar, banklar, omborlar, tumanlar, rejimlar, 44-grafa kodlari)

Bazalar foydalanuvchi kompyuterida qoladi: sayt ularni data/ais/ ga nusxalaydi va o'qiydi,
hech qayerga yubormaydi.
"""
import json
import os
import re
import shutil
import sqlite3
import time

from . import db

AIS_DIR = os.environ.get("AIS_AIS_DIR") or os.path.join(db.DATA, "ais")
DEFAULT_SRC = r"C:\Program Files (x86)\GOLD SOFT\list"
SEP = "\u0379"          # AIS ichki ajratgichi (n:Name͹АВТО͹Num͹...)


def src_dir():
    return db.get_setting("ais_src_dir", "") or os.environ.get("AIS_GS_DIR") or DEFAULT_SRC


def _copy(name):
    """Bazani (wal bilan) nusxalab olamiz — AIS ochiq bo'lsa ham xavfsiz o'qiladi."""
    os.makedirs(AIS_DIR, exist_ok=True)
    src = os.path.join(src_dir(), name)
    if not os.path.exists(src):
        raise FileNotFoundError(src)
    dst = os.path.join(AIS_DIR, name)
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(src + ext):
            shutil.copy2(src + ext, dst + ext)
        elif os.path.exists(dst + ext):
            os.remove(dst + ext)
    return dst


def _open(name):
    p = os.path.join(AIS_DIR, name)
    if not os.path.exists(p):
        return None
    c = sqlite3.connect(p)
    c.row_factory = sqlite3.Row
    return c


def available():
    return os.path.exists(os.path.join(AIS_DIR, "info.gs"))


def status():
    out = {"src": src_dir(), "src_ok": os.path.isdir(src_dir())}
    for n in ("info.gs", "data.gs"):
        p = os.path.join(AIS_DIR, n)
        out[n] = time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(p))) if os.path.exists(p) else None
    out["counts"] = db.jload(db.get_setting("ais_counts", ""), {})
    return out


# ================================================================ ma'lumotnomalar
REFS = {}


def _s(v):
    return "" if v is None else str(v).strip()


def build_refs():
    c = _open("info.gs")
    if not c:
        return {}
    R = {}
    R["posts"] = [{"code": _s(r["Code"]), "name": _s(r["Name"]), "loc": _s(r["Location"]),
                   "border": bool(r["IsBorder"]), "ved": bool(r["IsVed"])}
                  for r in c.execute("SELECT * FROM onlinePost ORDER BY Code")]
    R["banks"] = [{"mfo": _s(r["Mfo"]), "inn": _s(r["Inn"]), "name": _s(r["Name"]), "address": _s(r["Address"])}
                  for r in c.execute("SELECT * FROM onlineBank ORDER BY Name")]
    R["warehouses"] = [{"code": _s(r["Code"]), "name": _s(r["Name"]), "address": _s(r["Address"]),
                        "start": _s(r["Start"])[:10], "finish": _s(r["Finish"])[:10], "district": _s(r["District"])}
                       for r in c.execute("SELECT * FROM onlineWarehouse ORDER BY Code")]
    R["districts"] = {_s(r["code"]): _s(r["name"]) for r in c.execute("SELECT * FROM district")}
    R["countries"] = {_s(r["code"]): _s(r["name"]) for r in c.execute("SELECT * FROM countries")}
    R["currencies"] = {_s(r["code"]): _s(r["title"]) for r in c.execute("SELECT * FROM currency")}
    R["deal"] = {_s(r["code"]): _s(r["name"]) for r in c.execute("SELECT * FROM deal")}
    R["transport"] = {_s(r["code"]): _s(r["name"]) for r in c.execute("SELECT * FROM transport")}
    R["docs44"] = {_s(r["code"]): {"title": _s(r["title"]), "start": _s(r["Start"])[:10],
                                   "finish": _s(r["Finish"])[:10]}
                   for r in c.execute("SELECT * FROM document_all")}
    modes = []
    for r in c.execute("SELECT * FROM modes ORDER BY id"):
        modes.append({"name": _s(r["name"]), "code": _s(r["code"]), "title": _s(r["title"]),
                      "valid36": _s(r["valid36"]), "open": _s(r["open"]), "law": _s(r["law"])})
    R["modes"] = modes
    try:
        R["validate"] = [{k: _s(r[k]) for k in r.keys()} for r in c.execute("SELECT * FROM validate")]
    except sqlite3.Error:
        R["validate"] = []
    c.close()
    return R


def refs():
    global REFS
    if not REFS:
        p = os.path.join(AIS_DIR, "refs.json")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                REFS = json.load(f)
    return REFS


def refresh():
    """AIS bazalarini qayta nusxalash va ma'lumotnomalarni yangilash."""
    global REFS
    _copy("info.gs")
    try:
        _copy("data.gs")
    except FileNotFoundError:
        pass
    R = build_refs()
    with open(os.path.join(AIS_DIR, "refs.json"), "w", encoding="utf-8") as f:
        json.dump(R, f, ensure_ascii=False)
    REFS = R
    _SKEL.clear()
    counts = {"posts": len(R["posts"]), "banks": len(R["banks"]), "warehouses": len(R["warehouses"]),
              "modes": len(R["modes"]), "docs44": len(R["docs44"]), "companies": len(companies())}
    db.set_setting("ais_counts", json.dumps(counts))
    return counts


def mode_info(regime, proc):
    for m in refs().get("modes") or []:
        if m["name"] == regime and m["code"].lstrip("0") == str(proc).lstrip("0"):
            return m
    return None


# ================================================================ deklaratsiyalar
def _deleted(c):
    try:
        return {r[0] for r in c.execute("SELECT DECLARATION_ID FROM DELETE_GTD")}
    except sqlite3.Error:
        return set()


def companies():
    """Bazadagi barcha 8-grafa kompaniyalari: STIR → oxirgi deklaratsiyalar bo'yicha."""
    c = _open("data.gs")
    if not c:
        return {}
    dele = _deleted(c)
    out = {}
    for r in c.execute("""SELECT ID_DECLARATION id, GR8_INN inn, GR8_NAME name, GR2_INN inn2, GR2_NAME name2,
                                 GR1_A rg, GR1_B pr, Gr1_3 kind, GR7_B dt, Gr54_number num FROM DECLARATION
                          WHERE GR1_A IS NOT NULL ORDER BY ID_DECLARATION DESC"""):
        if r["id"] in dele:
            continue
        exp = _s(r["rg"]) in ("ЭК", "РЭ")          # eksportda bizning kompaniya — 2-grafa
        inn = re.sub(r"\D", "", str(r["inn2"] if exp else r["inn"]) if (r["inn2"] if exp else r["inn"]) else "")
        if not inn:
            continue
        e = out.setdefault(inn, {"inn": inn, "name": _s(r["name2"] if exp else r["name"]), "decls": []})
        e["decls"].append({"id": r["id"], "regime": f"{r['rg']}{r['pr']}", "kind": _s(r["kind"]),
                           "date": _s(r["dt"]), "number": _s(r["num"])})
    c.close()
    return out


def company(inn):
    return companies().get(re.sub(r"\D", "", str(inn or "")))


def _kv(s):
    """'n:Infos_SAVE͹͹ID͹0͹Name͹АВТО͹Num͹123ABC01͹CountryCode͹398' → dict"""
    s = _s(s)
    if s.startswith("n:"):
        s = s[2:]
    p = s.split(SEP)
    return {p[i]: p[i + 1] for i in range(0, len(p) - 1, 2)}


def _specs(s):
    p = re.split("[;\u037e]", _s(s))       # AIS yunoncha «;» (U+037E) ishlatadi
    return {p[i]: p[i + 1] for i in range(0, len(p) - 1, 2)}


def _n(v):
    if v in (None, ""):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(f) if f == int(f) else round(f, 6)


def _d(v):
    return _s(v)[:10] or None


def _inn(v):
    s = re.sub(r"\D", "", _s(v))
    return s or None


def kurs(day, code):
    """AIS info.gs dagi MB kursi (shu sana yoki undan oldingi eng yaqin)."""
    c = _open("info.gs")
    if not c or not day:
        return None
    r = c.execute("SELECT kurs, count FROM kurs WHERE code=? AND date<=? ORDER BY date DESC LIMIT 1",
                  (str(code), str(day)[:10])).fetchone()
    c.close()
    return _n(r["kurs"] / (r["count"] or 1)) if r else None


def _ref_district(code):
    c = _open("info.gs")
    if not c:
        return ""
    r = c.execute("SELECT name FROM district WHERE code=?", (str(code),)).fetchone()
    c.close()
    return _s(r["name"]) if r else ""


def to_decl(decl_id):
    """data.gs dagi bitta deklaratsiya → saytning semantik JSON shabloni (gtd.parse bilan bir xil tuzilma)."""
    c = _open("data.gs")
    if not c:
        raise FileNotFoundError("data.gs")
    r = c.execute("SELECT * FROM DECLARATION WHERE ID_DECLARATION=?", (decl_id,)).fetchone()
    if not r:
        raise KeyError(decl_id)
    g = lambda k: _s(r[k]) or None
    od = c.execute("SELECT * FROM OTHER_DATA WHERE DECLARATION_ID=?", (decl_id,)).fetchone()
    t18, t21 = _kv(r["GR18_C"]), _kv(r["GR21_C"])
    d = {
        "blank": "ED" if g("BLANK_NUM", ) and g("Gr1_3") != "ПНД" else g("BLANK_NUM") or "ED",
        "regime": g("GR1_A"), "procedure": g("GR1_B"),
        "decl_kind": g("Gr1_3"),
        "post": g("GR7_A"), "date": _d(r["GR7_B"]), "number": g("Gr54_number"),
        "exporter": {"name": g("GR2_NAME"), "address": g("GR2_ADDRESS"), "address2": g("GR2_INFO"),
                     "on_behalf": g("Gr2_name2"), "inn": _inn(r["GR2_INN"]), "soato": g("GR2_DISTRICT"),
                     "okpo": g("GR2_OKPO"), "phone": g("GR2_PHONE")},
        "consignee": {"name": g("GR8_NAME"), "address": g("GR8_ADDRESS"), "address2": g("GR8_INFO"),
                      "okpo": g("GR8_OKPO"), "inn": _inn(r["GR8_INN"]), "soato": g("GR8_DISTRICT"),
                      "phone": g("GR8_PHONE")},
        "financial": {"name": g("GR9_NAME"), "address": g("GR9_ADDRESS"), "okpo": g("GR9_OKPO"),
                      "inn": _inn(r["GR9_INN"]), "soato": g("GR9_DISTRICT")},
        "trade_country": g("GR11"), "P240T1": g("Gr11_l"),
        "broker": {"name": g("GR14_NAME"), "address": g("GR14_ADDRESS"), "inn": _inn(r["GR14_INN"])},
        "dispatch_country": g("GR15"),
        "P47T1": g("GR18_A"), "container": g("GR19") or "0",
        "delivery": {"code": g("GR20_A"), "incoterm": g("GR20_B"), "P53T1": g("GR20_E"),
                     "place": g("GR20_C"), "P241T1": g("Gr20_typeSend")},
        "P55T1": g("GR21_A"),
        "currency": g("GR22_A"), "rate": _n(r["GR23_B"]),
        "rate_usd": _n(od["DOLLAR"]) if od else None, "rate_eur": _n(od["EURO"]) if od else None,
        "P60T1": g("GR23_A"), "P61T1": g("GR24_A"), "P62T1": g("GR24_B"),
        "bank": {"holder_inn": _inn(r["GR28_1B"]), "bank_inn": _inn(r["Gr28_innBank"]), "name": g("GR28_2")},
        "border_post": g("GR29"),
        "inspection": {"address": g("Gr30_mesto"), "license": g("Gr30_num"), "soato": g("Gr30_district"),
                       "license_date": _d(r["Gr30_date"])},
        "warehouse": {"license": g("GR49_A"), "license_date": _d(r["GR49_B"])},
        "responsible": {"text": g("GR50"), "poa_text": g("Gr50_num"), "pinfl": _inn(r["Gr50_inn"])},
        "dest_country": g("GR17"),
        "declarant": {"place": g("GR54_PLACE"), "name": g("GR54_FIO"), "pinfl": _inn(r["GR54_NUM"]),
                      "phone": g("GR54_PHONE"), "contract": g("Gr54_doc"), "email": g("Gr54_email")},
        "payment_doc": {"payer_inn": _inn(r["GRC_1B"]), "P97T1": g("GRC_1C"), "P98T1": g("GRC_1D"),
                        "number": g("GRC_1E"), "date": _d(r["GrC_date"]), "bank_inn": _inn(r["GrC_innBank"])},
        "P115T1": g("TypeGTD") or "0",
        "transport": {
            "departure": {"number": t18.get("Num"), "type": t18.get("Name"),
                          "country": t18.get("CountryCode") or g("GR18_D")},
            "border": {"number": t21.get("Num"), "type": t21.get("Name"),
                       "country": t21.get("CountryCode") or g("GR21_D")},
            "border_mode": g("GR25"), "inland_mode": g("GR26")},
    }
    if g("Gr1_3") == "ПНД":
        d["blank"] = g("BLANK_NUM")
        d["reg_number"] = g("GR7_C")
    if not d["rate_eur"]:
        d["rate_eur"] = kurs(d["date"], "978")
    if not d["inspection"].get("license") and g("Gr30_district"):
        dn = district_name(g("Gr30_district")) or _ref_district(g("Gr30_district"))
        d["inspection"]["address"] = f"{g('Gr30_district')} {dn}".strip()
    # 40-grafa: oldingi hujjat
    p40 = c.execute("SELECT * FROM GR40 WHERE DECLARATION_ID=? ORDER BY ID_GR40", (decl_id,)).fetchall()
    if p40:
        d["previous_doc"] = {"post": _s(p40[0]["POST"]), "date": _d(p40[0]["DATE"]),
                             "number": _s(p40[0]["REG_NUM"]), "kind": "ТД",
                             "crossed": _d(r["GrC_date"])}
    comms = c.execute("SELECT * FROM COMMODITY WHERE DECLARATION_ID=? ORDER BY NUMBER", (decl_id,)).fetchall()
    docs_by = {}
    for x in c.execute("SELECT * FROM GR44_DETALIS WHERE DECLARATION_ID=? ORDER BY COMMODITY_ID, num, ID_GR44_DETALIS",
                       (decl_id,)):
        rec = {"code": _s(x["POINT"]), "abbr": _s(x["DOC_TYPE"]) or None, "number": _s(x["DOC_NUM"]) or None,
               "date": _d(x["DOC_DATE"]), "sum": _n(x["DOC_SUM"]), "cur": _s(x["SUM_CODE"]) or None,
               "note": _s(x["ADD_INFO"]) or None}
        docs_by.setdefault(x["COMMODITY_ID"], []).append({k: v for k, v in rec.items() if v is not None})
    shared = []
    try:
        for x in c.execute("SELECT * FROM GR44_ALL WHERE DECLARATION_ID=? ORDER BY num, ID_GR44_ALL", (decl_id,)):
            rec = {"code": _s(x["POINT"]), "abbr": _s(x["DOC_TYPE"]) or None, "number": _s(x["DOC_NUM"]) or None,
                   "date": _d(x["DOC_DATE"]), "sum": _n(x["DOC_SUM"]), "cur": _s(x["SUM_CODE"]) or None,
                   "note": _s(x["ADD_INFO"]) or None}
            shared.append({k: v for k, v in rec.items() if v is not None})
    except sqlite3.Error:
        pass
    first_docs = ([x for x in docs_by.get(comms[0]["ID_COMMODITY"], []) if x["code"] != "875"] if comms else [])
    first_docs = sorted(first_docs + [x for x in shared if x not in first_docs], key=lambda x: x["code"])
    d["documents"] = first_docs
    acc = c.execute("SELECT GR4 FROM ACC_MAIN WHERE DECLARATION_ID=?", (decl_id,)).fetchone()
    invs = re.findall(r"ИНВ №(.+?) от (\d\d)\.(\d\d)\.(\d{4})г;", _s(acc["GR4"]) if acc else "")
    d["invoice"] = ([{"number": n, "date": f"{y}-{m}-{dd}"} for n, dd, m, y in invs] or
                    [{"number": x.get("number"), "date": x.get("date")} for x in first_docs if x["code"] == "220"])
    k = next((x for x in first_docs if x["code"] == "301"), None)
    d["contract"] = {"number": k.get("number"), "date": k.get("date")} if k else {}
    items = []
    for cm in comms:
        cid = cm["ID_COMMODITY"]
        det = c.execute("SELECT * FROM GR31_DETALIS WHERE COMMODITY_ID=? ORDER BY NUM", (cid,)).fetchall()
        pay = {_s(p["NAME"]): p for p in c.execute("SELECT * FROM GR47_DETALIS WHERE COMMODITY_ID=?", (cid,))}
        sp = _specs(cm["GoodSpecs"])
        desc = _s(det[0]["NAME"]) if det else _s(cm["GR31_NAME"])
        line1 = _s(cm["GR31_NAME"])[3:].replace("\r\n", "\n").split("\n2. ")[0]
        m = re.search(r" - (\d+(?:[.,]\d+)?) (\S+)$", desc)
        if not _s(cm["GR41"]) and m and "кол." in line1:
            desc = desc[: m.start()]
        it = {"no": cm["NUMBER"], "description": desc,
              "brand": _s(cm["Gr31_marka"]) or None,
              "places": sum(int(x["CONT_COUNT"] or 0) for x in det),
              "pkg_count": _n(sum(int(x["PACK_COUNT"] or 0) for x in det)) or None,
              "pkg_type": _s(det[0]["PACK_NAME"]) if det and det[0]["PACK_NAME"] else None,
              "hs": _s(cm["GR33"]), "origin": _s(cm["GR34"]),
              "gross": _n(cm["GR35"]), "net": _n(cm["GR38"]),
              "invoice_value": _n(cm["GR42"]), "customs_value": _n(cm["GR45_B"]), "stat_value": _n(cm["GR46"]),
              "dop_unit": _s(cm["GR41"]) or None,
              "P213T2": _s(cm["Investment"]) or "000", "P214T2": _s(cm["TechnicalScope"]) or None,
              "year": _s(cm["TechnicalYaer"]) or None, "extra_desc": _s(cm["TechnicalParameter"]) or None,
              "P30T2": _s(cm["PublicProcurement"]) or "01", "P16T2": _s(cm["GR37_B"]) or "00",
              "P17T2": _s(cm["GR37_C"]) or "000", "P22T2": _s(cm["GR43"]) or "1", "P37T2": "0",
              "duty_rate": _n(pay["20"]["ADVAL_STAVKA"]) if "20" in pay else 0,
              "duty_rate_21": _n(pay["21"]["ADVAL_STAVKA"]) if "21" in pay else None,
              "vat_rate": _n(cm["NDS"])}
        mq = re.search(r"кол\. ([\d.,]+) ", line1)
        qty = _n(cm["GR31_UNIT"]) or (_n(mq.group(1).replace(",", ".")) if mq else None) or \
            _n(sum(float(x["ALL_COUNT"] or 0) for x in det))
        if qty:
            it["qty"] = qty
            mu = re.search(r"кол\. [\d.,]+ (\S+?),? ", line1 + " ")
            it["qty_unit"] = mu.group(1).rstrip(",") if mu else "шт"
        it["show_weight"] = "вес:" in line1
        if "\r\n" not in _s(cm["GR31_NAME"]):
            it["box31_lf"] = True
        acc = c.execute("SELECT * FROM ACC_ADD WHERE COMMODITY_ID=?", (cid,)).fetchone()
        if acc and (acc["TRANSPORTGRAN"] or 0) > 0:
            d.setdefault("transport_costs", []).append(
                {"item": cm["NUMBER"], "code": "17", "currency": g("GR22_A"),
                 "sum_uzs": _n(acc["TRANSPORTGRAN"]), "place": _s(acc["CITY"]) or None})
        dp = pay.get("20")
        if dp is not None and (dp["SPEC_STAVKA"] or 0) > 0 and _s(dp["CURRENCY"]) not in ("", "860"):
            it["duty_min"] = {"amount": _n(dp["SPEC_STAVKA"]), "cur": _s(dp["CURRENCY"]), "per": "kg"}
        if "27" in pay and (pay["27"]["ADVAL_STAVKA"] or 0) > 0:
            it["excise_rate"] = _n(pay["27"]["ADVAL_STAVKA"])
        fees = [{"type": k, "mult": _n(v["SPEC_STAVKA"])} for k, v in pay.items()
                if k not in ("10", "20", "21", "27", "29") and (v["SPEC_STAVKA"] or 0) > 0]
        if fees:
            it["extra_fees"] = fees
        if "29" in pay and _s(pay["29"]["TYPE"]) == "ОП":
            d["vat_deferred"] = True
            d["vat_until"] = _d(r["GR48"])
        for code, p in pay.items():
            if _s(p["TYPE"]) == "ОО" and code != "21":
                it.setdefault("exempt", []).append(code)
        own = docs_by.get(cid, [])
        mx = next((x for x in own if x["code"] == "875"), None)
        if mx:
            it["mxik"] = mx.get("number")
        diff = [x for x in own if x["code"] != "875" and x not in first_docs]
        if diff:
            it["documents"] = diff
        gi = {"manufacturer": sp.get("Manufacturer"), "trademark": sp.get("Brand"), "model": sp.get("Model"),
              "year": sp.get("Year"), "extra": sp.get("TechnicalCharacteristics")}
        gi = {k: v for k, v in gi.items() if v}
        if gi:
            it["goods_info"] = gi
        items.append({k: v for k, v in it.items() if v not in (None, "")})
    d["items"] = items
    d["cv_method"] = _s(comms[0]["METHOD"]) if comms else "1"
    d.setdefault("transport_costs", [])
    c.close()

    def clean(o):
        if isinstance(o, dict):
            return {k: clean(v) for k, v in o.items() if v not in (None, "", {})}
        if isinstance(o, list):
            return [clean(v) for v in o]
        return o
    return clean(d)


# ================================================================ namunasiz shablon
# Rejim darajasidagi qoidalar (mijoz ma'lumotisiz) — shablon «skeleti»
SKEL_KEYS = ["blank", "regime", "procedure", "decl_kind", "P240T1", "P47T1", "P55T1", "P60T1", "P61T1", "P115T1",
             "container", "cv_method", "P23T26", "dts_p10"]
# Kompaniyaga tegishli doimiy rekvizitlar
REQ_KEYS = ["consignee", "financial", "bank", "P30T2"]
# Doimiy rekvizitlar — faqat kompaniyaning o'zgarmas ma'lumotlari. 7 (post), 30 (ko'rik joyi), 50 (javobgar shaxs),
# C (IDN), 8/9 OKPO har yuk/kontraktda o'zgaradi — ular hujjatlardan yoki deklaratsiya sahifasida kiritiladi.
REQ_ALLOWED = {"consignee": ("name", "address", "address2", "inn", "soato", "phone"),
               "financial": ("name", "address", "inn", "soato"),
               "bank": ("name", "bank_inn", "holder_inn")}


def clean_req(req):
    if not isinstance(req, dict):
        return {}
    out = {}
    for blk, keys in REQ_ALLOWED.items():
        b = req.get(blk)
        if isinstance(b, dict):
            b = {k: b[k] for k in keys if b.get(k) not in (None, "")}
            if b:
                out[blk] = b
    if req.get("P30T2") in ("01", "02"):
        out["P30T2"] = req["P30T2"]
    return out
KB_SKEL = os.path.join(os.path.dirname(__file__), "kb_ais", "skeletons.json")


def skeleton_of(t):
    sk = {k: t[k] for k in SKEL_KEYS if k in t}
    sk["blank"] = "ED"                       # PND blanka raqami — har bir PND ning o'ziniki
    tr = t.get("transport") or {}
    sk["transport"] = {"border_mode": tr.get("border_mode"), "inland_mode": tr.get("inland_mode"),
                       "departure": {}, "border": {}}
    dl = t.get("delivery") or {}
    sk["delivery"] = {k: dl[k] for k in ("P241T1",) if k in dl}
    sk["documents"] = [d for d in t.get("documents") or [] if d.get("code") == "904"]
    sk["items"] = []
    sk["invoice"] = []
    sk["contract"] = {}
    sk["transport_costs"] = []
    if t.get("previous_doc"):
        sk["previous_doc"] = {"kind": t["previous_doc"].get("kind", "ТД")}
    return sk


def requisites_of(t):
    """Shablondan kompaniyaning doimiy rekvizitlari (8/9/28/30/50-grafalar, C-grafa to'lovchi)."""
    r = {k: json.loads(json.dumps(t[k], ensure_ascii=False)) for k in REQ_KEYS if t.get(k)}
    p30 = {str(it.get("P30T2")) for it in t.get("items") or [] if isinstance(it, dict) and it.get("P30T2")}
    if len(p30) == 1:                            # 31-grafa 11-band: kompaniyaning odatiy belgisi (davlat korxonasi — 01)
        r["P30T2"] = p30.pop()
    return clean_req(r)


_SKEL = {}


def skeleton(key):
    """Rejim skeleti: AIS bazasidagi shu rejimning eng so'nggi to'liq deklaratsiyasidan, bo'lmasa — saqlangan."""
    if key not in _SKEL:
        _SKEL[key] = _skeleton(key)
    return _SKEL[key]


def _skeleton(key):
    from .regimes import template_key
    from gtd.build import build_xml
    if _open("data.gs"):
        ids = sorted({(x["id"]) for co in companies().values() for x in co["decls"]}, reverse=True)
        for i in ids:
            try:
                t = to_decl(i)
                if template_key(t) != key:
                    continue
                build_xml(json.loads(json.dumps(t)))
                return skeleton_of(t)
            except Exception:
                continue
    try:
        with open(KB_SKEL, encoding="utf-8") as f:
            sk = json.load(f).get(key)
            if sk:
                return sk
    except (OSError, ValueError):
        pass
    return _derived_skeleton(key)


def _derived_skeleton(key):
    """AIS bazasida shu rejim namunasi yo'q: yo'nalish bo'yicha asosiy skelet (ИМ 40 / ЭК 10) olinadi va
    1-grafa (yo'nalish, rejim kodi) yo'riqnomaga ko'ra almashtiriladi. Qolgan grafalar rules2773 bo'yicha."""
    from .regimes import BY_KEY
    r = BY_KEY.get(key)
    if not r:
        return None
    base_key = "EK10" if r["dir"] == "EK" else "IM40"
    if base_key == key:
        return None
    base = skeleton(base_key)
    if not base:
        return None
    t = json.loads(json.dumps(base, ensure_ascii=False))
    t["regime"] = {"IM": "ИМ", "EK": "ЭК", "TR": "ТР", "ND": "НД"}.get(r["dir"], r["dir"])
    t["procedure"] = r["code"]
    t.pop("decl_kind", None)
    t["documents"] = []
    t.pop("previous_doc", None)
    t["_derived"] = base_key
    return t


def build_template(key, req, profile_decl=None):
    """Skelet + kompaniya rekvizitlari → to'liq shablon (namuna XML'siz)."""
    sk = skeleton(key)
    if not sk:
        return None
    t = json.loads(json.dumps(sk, ensure_ascii=False))
    for k, v in clean_req(req).items():          # faqat doimiy rekvizitlar; 7/30/50/C/OKPO — hujjatlardan
        if v:
            t[k] = v
    if t.get("decl_kind") != "ПНД":
        t["blank"] = "ED"
        t.pop("reg_number", None)
    # kompaniya qaysi grafada: import — 8, eksport — 2 (9 ham kompaniya), tranzit — 9 (tashuvchi)
    from . import rules2773
    rl = rules2773.role(key)
    comp = t.get("consignee") if isinstance(t.get("consignee"), dict) else {}
    if rl == "2" and comp:
        t["exporter"] = comp
        t["consignee"] = {}
        t.setdefault("financial", comp)
    elif rl == "9" and comp:
        t["financial"] = comp
        t["consignee"] = {}
    # transport turi va konteyner — har yukda hujjatdan (skelet olingan deklaratsiya ЖД/konteynerli bo'lgan bo'lishi mumkin)
    tr = t.get("transport") if isinstance(t.get("transport"), dict) else {}
    tr["border_mode"] = tr["inland_mode"] = None
    t["transport"] = tr
    t["container"] = None
    t["_from"] = "skeleton"
    return t


def branch_key(name):
    """Filialni ajratuvchi so'z: «Южное УМГ ...» → «южное». Bir STIR — ko'p filial (УМГ) bo'lishi mumkin."""
    stop = {"узтрансгаз", "uztransgaz", "акционерное", "общество", "бухарская", "бухарское", "область", "респ",
            "республика", "узбекистан", "ташкент", "филиал", "компания"}
    for w in re.findall(r"[A-Za-zА-Яа-яЁё]{5,}", name or ""):
        if w.lower() not in stop:
            return w.lower()[:6]
    return ""


def template_for(inn, regime_key=None, branch=None):
    """Kompaniya uchun shablon: shu rejimdagi eng so'nggi to'liq deklaratsiyadan.
    branch — kompaniyaning 8-grafa nomi: boshqa filialning deklaratsiyasi olinmaydi."""
    co = company(inn)
    if not co:
        return None, None
    from .regimes import template_key
    from gtd.build import build_xml
    for x in co["decls"]:
        try:
            t = to_decl(x["id"])
            if regime_key and template_key(t) != regime_key:
                continue
            bk = branch_key(branch)
            if bk and bk not in ((t.get("consignee") or {}).get("name") or "").lower():
                continue
            build_xml(json.loads(json.dumps(t)))
        except Exception:
            continue
        if t.get("decl_kind") != "ПНД":
            t.pop("reg_number", None)
            t["blank"] = "ED"
        return t, x
    return None, None


def latest_requisites(inn):
    t, x = template_for(inn)
    return (requisites_of(t), x) if t else (None, None)


# ================================================================ rejim bo'yicha grafa tekshiruvi
KB_MODES = os.path.join(os.path.dirname(__file__), "kb_ais", "modes.json")
RG = {"ИМ": "ИМ", "ЭК": "ЭК", "НД": "ИМ", "IM": "ИМ", "EK": "ЭК", "ND": "ИМ"}


def modes():
    m = refs().get("modes")
    if m:
        return m
    try:
        with open(KB_MODES, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def open_map(regime, proc):
    rg = RG.get(_s(regime).upper(), _s(regime))
    for m in modes():
        if m["name"] == rg and m["code"].lstrip("0") == _s(proc).lstrip("0"):
            return {k: v == "1" for k, v in re.findall(r'key="(\w+)" value="(\d)"', m["open"])}, m
    return None, None


def _has(v):
    if isinstance(v, dict):
        return any(_has(x) for x in v.values())
    if isinstance(v, list):
        return any(_has(x) for x in v)
    return v not in (None, "", 0, "0")


# grafa → deklaratsiyadagi qiymat(lar)
GRAFA_VAL = {
    "Gr9": lambda d: (d.get("financial") or {}).get("name"),
    "Gr11": lambda d: d.get("trade_country"),
    "Gr15": lambda d: d.get("dispatch_country"),
    "Gr20a": lambda d: (d.get("delivery") or {}).get("incoterm"),
    "Gr21": lambda d: ((d.get("transport") or {}).get("border") or {}).get("number"),
    "Gr24": lambda d: d.get("P61T1"),
    "Gr28": lambda d: (d.get("bank") or {}).get("name"),
    "Gr30": lambda d: d.get("inspection"),
    "Gr34": lambda d: [it.get("origin") for it in d.get("items") or []],
    "Gr40": lambda d: d.get("previous_doc", {}).get("number") if d.get("previous_doc") else None,
    "Gr48": lambda d: d.get("vat_deferred"),
    "Gr49": lambda d: d.get("warehouse"),
}
REQUIRED = {
    "Gr8": ("8", "qabul qiluvchi/jo'natuvchi", lambda d: (d.get("consignee") or {}).get("name") or (d.get("exporter") or {}).get("name")),
    "Gr14": ("14", "deklarant/broker", lambda d: (d.get("broker") or {}).get("name")),
    "Gr28": ("28", "bank rekvizitlari", lambda d: (d.get("bank") or {}).get("name")),
    "Gr30": ("30", "tovar joylashgan joy (ko'rik joyi)", lambda d: d.get("inspection")),
    "Gr54": ("54", "deklarant (F.I.Sh., JSHSHIR)", lambda d: (d.get("declarant") or {}).get("name")),
}

REQUIRED_RU = {"8": "получатель/отправитель", "14": "декларант/брокер", "28": "банковские реквизиты",
               "30": "место нахождения товара (досмотра)", "54": "декларант (Ф.И.О., ПИНФЛ)"}


def strip_closed(decl):
    """AIS rejim jadvalida yopiq grafalarni XML oldidan bo'shatadi (AIS qabul qilgan ИМ 74/ИМ 70 larda ular bo'sh).
    Masalan ИМ 74 da 20-grafa (yetkazish sharti) va 34-grafa (kelib chiqish) yopiq."""
    om, _ = open_map(decl.get("regime"), decl.get("procedure"))
    if not om:
        return decl
    closed = lambda g: g in om and not om[g]
    if closed("Gr20a"):
        decl["delivery"] = {}
    if closed("Gr11"):
        decl["trade_country"] = None
    if closed("Gr15"):
        decl["dispatch_country"] = None
    if closed("Gr24"):
        decl["P61T1"] = None
    if closed("Gr34"):
        for it in decl.get("items") or []:
            if isinstance(it, dict):
                it["origin"] = None
    if om.get("DTS") is False:            # rejimda DTS (bojxona qiymati deklaratsiyasi) yo'q: ИМ 74, ИМ 70 ...
        decl["no_dts"] = True
    return decl


# ================================================================ AIS ma'lumotnomalari (info.gs): ombor, tuman, post
_INFO = {"t": 0, "wh": {}, "dist": {}, "posts": []}
REGION = {"1703": "Андижанская область", "1706": "Бухарская область", "1708": "Джизакская область",
          "1710": "Кашкадарьинская область", "1712": "Навоийская область", "1714": "Наманганская область",
          "1718": "Самаркандская область", "1722": "Сурхандарьинская область", "1724": "Сырдарьинская область",
          "1726": "г. Ташкент", "1727": "Ташкентская область", "1730": "Ферганская область", "1733": "Хорезмская область",
          "1735": "Республика Каракалпакстан"}


def _info():
    p = os.path.join(AIS_DIR, "info.gs")
    try:
        mt = os.path.getmtime(p)
    except OSError:
        return _INFO
    if _INFO["t"] != mt:
        c = _open("info.gs")
        try:
            _INFO["wh"] = {_s(r[0]).replace(" ", ""): {"name": _s(r[1]), "address": _s(r[2]), "date": _s(r[3])[:10] or None,
                                                       "soato": _s(r[4])}
                           for r in c.execute("SELECT Code, Name, Address, Start, District FROM onlineWarehouse") if r[0]}
            _INFO["dist"] = {_s(r[0]): _s(r[1]) for r in c.execute("SELECT code, name FROM district") if r[0] and r[0] != "__"}
            _INFO["posts"] = [(_s(r[0]), _s(r[1]), int(r[2] or 0), int(r[3] or 0))
                              for r in c.execute("SELECT Code, Name, IsVed, IsBorder FROM onlinePost")]
        except sqlite3.Error:
            pass
        finally:
            c.close()
        _INFO["t"] = mt
    return _INFO


def warehouse_info(license_no):
    """30/49-grafa: ombor litsenziyasi → {name, address, date (litsenziya sanasi), soato} (AIS onlineWarehouse)."""
    k = re.sub(r"\s", "", str(license_no or ""))
    return _info()["wh"].get(k) if k else None


def district_name(soato):
    return _info()["dist"].get(re.sub(r"\D", "", str(soato or ""))) or None


def address_with_region(addr, soato):
    """8/9/14-grafa: yo'riqnoma namunasi «г. Ташкент, Юнусабадский район, ул. ...» — manzil viloyat va tumandan boshlanadi."""
    a = str(addr or "").strip()
    so = re.sub(r"\D", "", str(soato or ""))
    if not a or len(so) < 7:
        return a or None
    low = a.lower()
    if re.search(r"(^|[\s,.(])(г\.|город|обл|район|р-н|туман|tuman|viloyat|shahr|шахар|ташкент|toshkent|республика|respublika)", low):
        return a                                     # joy allaqachon ko'rsatilgan (filial manzili SOATO'dan farq qilishi mumkin)
    reg, dist = REGION.get(so[:4]), district_name(so)
    head = []
    if so[:4] == "1726":
        if "ташкент" not in low and "toshkent" not in low:
            head.append("г. Ташкент")
    elif reg and reg.split()[0][:5].lower() not in low:
        head.append(reg)
    if dist:
        w = dist.split()
        stem = (w[-1] if dist.lower().startswith("город") else w[0])[:5].lower()
        if stem not in low:
            head.append(dist)
    return ", ".join(head + [a]) if head else a


def post_for_soato(soato):
    """Ombor joylashgan tumanga mos yagona ВЭД posti (masalan Сергелийский район → 26010 «Сергели»)."""
    dist = district_name(soato)
    if not dist or dist.lower().startswith("город"):
        return None
    stem = dist.split()[0][:5].lower()
    hits = [code for code, name, ved, _b in _info()["posts"] if ved and stem in (name or "").lower()]
    return hits[0] if len(hits) == 1 else None


_LICPOST = {"t": None, "m": {}}


def post_for_license(license_no):
    """7-grafa: shu ombor litsenziyasi bilan AIS'da qabul qilingan deklaratsiyalardagi post (faqat bir xil bo'lsa)."""
    k = re.sub(r"\s", "", str(license_no or ""))
    if not k:
        return None
    p = os.path.join(AIS_DIR, "data.gs")
    try:
        mt = os.path.getmtime(p)
    except OSError:
        return None
    if _LICPOST["t"] != mt:
        m = {}
        c = _open("data.gs")
        if c:
            try:
                dele = _deleted(c)
                for i, post, lic in c.execute("SELECT ID_DECLARATION, GR7_A, Gr30_num FROM DECLARATION WHERE GR7_A IS NOT NULL"):
                    if i not in dele and lic and re.fullmatch(r"\d{5}", _s(post)):
                        m.setdefault(re.sub(r"\s", "", _s(lic)), set()).add(_s(post))
            except sqlite3.Error:
                pass
            finally:
                c.close()
        _LICPOST.update(t=mt, m=m)
    hits = _LICPOST["m"].get(k) or set()
    return next(iter(hits)) if len(hits) == 1 else None


def is_border_place(place):
    """20-grafa joyi chegara posti nomimi (masalan «Яллама», «Олот»)."""
    low = str(place or "").lower()
    if not low:
        return False
    for code, name, ved, border in _info()["posts"]:
        m = re.search(r"«([^»]+)»", name or "")
        if border and m and m.group(1).lower()[:5] in low:
            return True
    return False


# ================================================================ rejim qoidalari (mijozlar murojaati asosida)
_UNITS = {"t": 0, "d": {}}


def tnved_unit(hs):
    """41-grafa: TN VED kodi bo'yicha qo'shimcha o'lchov birligi (AIS info.gs → tnved_code.unit; 796 = dona).
    AIS bazasidagi 274 ta tovarning hammasida GR41 shu jadval bilan bir xil."""
    p = os.path.join(AIS_DIR, "info.gs")
    try:
        mt = os.path.getmtime(p)
    except OSError:
        return None
    if _UNITS["t"] != mt:
        c = _open("info.gs")
        try:
            _UNITS["d"] = {re.sub(r"\D", "", r[0] or ""): _s(r[1]) for r in c.execute("SELECT code, unit FROM tnved_code")}
        except sqlite3.Error:
            _UNITS["d"] = {}
        finally:
            c.close()
        _UNITS["t"] = mt
    return _UNITS["d"].get(re.sub(r"\D", "", str(hs or ""))) or None


UNIT_WORDS = {"796": ("шт", "штук", "pcs", "pc", "dona", "ед", "компл", "set", "unit"), "006": ("м", "метр", "m"),
              "6": ("м", "метр", "m"), "055": ("м2", "кв.м", "m2"), "55": ("м2", "кв.м", "m2"),
              "112": ("л", "литр", "l"), "113": ("м3", "куб", "m3"), "715": ("пар", "пара", "pair"),
              "163": ("г", "грамм", "g")}
UNIT_NAME = {"796": "шт", "6": "м", "006": "м", "55": "м2", "055": "м2", "112": "л", "113": "м3", "715": "пар", "163": "г",
             "831": "л 100% спирта"}
MODE_WORD = {"10": "МОРЕ", "20": "ЖД", "30": "АВТО", "40": "АВИА"}
CONT_RE = re.compile(r"\b[A-Z]{3}[UJZ]\s?\d{7}\b")     # ISO 6346: egasi (3 harf) + U/J/Z + 7 raqam


def _all_strings(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for k, v in o.items():
            if not str(k).startswith("_"):
                yield from _all_strings(v)
    elif isinstance(o, list):
        for v in o:
            yield from _all_strings(v)


def _plus3y(iso):
    try:
        y, m, d = (int(x) for x in str(iso)[:10].split("-"))
    except ValueError:
        return None
    if m == 2 and d == 29:
        d = 28
    return f"{d:02d}.{m:02d}.{y + 3}"


def regime_rules(decl, tmpl=None, fields=None):
    """Ilovada tuzilgan deklaratsiya uchun AIS'da qabul qilingan amaliyot (ИМ 74 namunalari 942/943/945 bo'yicha).
    Qaytaradi: [{"uz", "ru"}] — nima o'zgartirilgani."""
    notes = []
    if not isinstance(decl, dict) or not decl.get("_regime") or decl.get("decl_kind") == "ПНД":
        return notes                  # AIS bazasidan qayta qurilgan va ПНД (НД dan) deklaratsiyalarga tegilmaydi
    note = lambda uz, ru: notes.append({"uz": uz, "ru": ru})
    lst = lambda v: v if isinstance(v, list) else []
    items = [it for it in lst(decl.get("items")) if isinstance(it, dict)]
    t_items = [it for it in lst((tmpl or {}).get("items") if isinstance(tmpl, dict) else None) if isinstance(it, dict)]
    docs = [d for d in lst(decl.get("documents")) if isinstance(d, dict)]
    codes = {str(d.get("code") or "") for d in docs}
    # 31-grafa 11-band: 01 — davlat xaridi, 02 — davlat xaridi emas
    for it in items:                     # kompaniya rekvizitidagi odatiy belgi (davlat korxonasi — 01), bo'lmasa 02
        if not it.get("P30T2"):
            it["P30T2"] = decl.get("P30T2") or (t_items[0].get("P30T2") if t_items else None) or "02"
    # 41-grafa: qo'shimcha o'lchov birligi va miqdori (P6T2 / P20T2 / 31-grafada P7T7)
    for it in items:
        if it.get("dop_unit") or not it.get("hs"):
            continue
        u = tnved_unit(it["hs"])
        if not u:
            continue
        qu = str(it.get("qty_unit") or "").strip().lower().rstrip(".")
        if it.get("qty") and (not qu or qu in UNIT_WORDS.get(u, ())):
            it["dop_unit"] = u
        else:
            nm = UNIT_NAME.get(u, u)
            note(f"{it.get('no')}-tovar: TN VED {it['hs']} uchun 41-grafada qo'shimcha birlik ({nm}) talab qilinadi — "
                 f"miqdorni shu birlikda kiriting",
                 f"Товар {it.get('no')}: для ТН ВЭД {it['hs']} в графе 41 требуется доп. единица ({nm}) — укажите количество")
    # 18/21/25/26-grafalar: transport turi hujjatlarga mos bo'lsin (CMR → АВТО, СМГС → ЖД, авианакладная → АВИА)
    tr = decl.get("transport") if isinstance(decl.get("transport"), dict) else None
    if tr is not None:
        rail, road, air = "207" in codes, "202" in codes, "205" in codes
        want_b = "40" if air else "20" if rail else "30" if road else None
        # avia yukda 26-grafa AIS'da 40 ham, 30 ham uchraydi — hujjatlar bo'yicha qoladi; aralash bo'lsa ham o'zgartirilmaydi
        want_i = "20" if rail and not road and not air else "30" if road and not air and not rail else None
        changed = False
        if want_b and tr.get("border_mode") != want_b and not (tr.get("border_mode") == "40" and air):
            tr["border_mode"] = want_b
            changed = True
        if want_i and tr.get("inland_mode") != want_i:
            tr["inland_mode"] = want_i
            changed = True
        for side, mode in (("departure", tr.get("inland_mode")), ("border", tr.get("border_mode"))):
            v = tr.get(side)
            if isinstance(v, dict) and mode in MODE_WORD and v.get("type") != MODE_WORD[mode]:
                v["type"] = MODE_WORD[mode]
        if changed:
            note("Transport turi hujjatlar bo'yicha tuzatildi (25/26-grafa): " + MODE_WORD.get(tr.get("border_mode"), "?")
                 + " / " + MODE_WORD.get(tr.get("inland_mode"), "?"),
                 "Вид транспорта исправлен по документам (гр. 25/26): " + MODE_WORD.get(tr.get("border_mode"), "?")
                 + " / " + MODE_WORD.get(tr.get("inland_mode"), "?"))
    # 19-grafa: konteyner — faqat konteyner raqami bo'lsa
    texts = []
    for side in ("departure", "border"):
        v = (tr or {}).get(side)
        if isinstance(v, dict):
            texts.append(str(v.get("number") or ""))
    texts += [str(d.get("number") or "") + " " + str(d.get("note") or "") for d in docs]
    texts += [str((it.get("container") or {}).get("number") or "") for it in items if isinstance(it.get("container"), dict)]
    conts = []                                   # konteyner raqamlari: transport, hujjatlar, tovarlar, so'ng boshqa matnlar
    for t in texts:
        for m in CONT_RE.finditer(t.upper()):
            if m.group(0).replace(" ", "") not in conts:
                conts.append(m.group(0).replace(" ", ""))
    if not conts:
        conts = sorted({m.group(0).replace(" ", "") for t in _all_strings(decl) for m in CONT_RE.finditer(str(t).upper())})
    has_cont = bool(conts)
    if conts:
        # 31-grafa 3-band (yo'riqnoma) — raqami yo'q tovarlarga
        if len(conts) == 1:
            for it in items:
                if not isinstance(it.get("container"), dict) or not it["container"].get("number"):
                    it["container"] = {"number": conts[0], "part": None}
        # 18/21-grafa: transport raqamidan keyin «/» bilan (AIS'da qabul qilinganlar: «94349115/PKEU5001490»)
        mode_of = {"departure": (tr or {}).get("inland_mode"), "border": (tr or {}).get("border_mode")}
        added = False
        for side in ("departure", "border"):
            v = (tr or {}).get(side)
            if not isinstance(v, dict) or mode_of[side] not in ("20", "30"):
                continue
            num = str(v.get("number") or "").strip()
            miss = [c for c in conts if c not in num.upper().replace(" ", "")]
            if num and miss:
                v["number"] = "/".join([num] + miss)
                added = True
        if added:
            note(f"18/21-grafa: konteyner {', '.join(conts)} transport raqamidan keyin «/» bilan yozildi; 19-grafa — 1",
                 f"Графа 18/21: контейнер {', '.join(conts)} указан после номера транспорта через «/»; графа 19 — 1")
    rail_sea = (tr or {}).get("border_mode") in ("10", "20") or (tr or {}).get("inland_mode") in ("10", "20")
    if decl.get("container_manual"):
        pass
    elif str(decl.get("container") or "") == "1" and not has_cont and not rail_sea:
        decl["container"] = "0"
        note("19-grafa: konteyner raqami hujjatlarda yo'q — «konteyner» belgisi olib tashlandi",
             "Графа 19: номера контейнера в документах нет — отметка «контейнер» снята")
    elif str(decl.get("container") or "") == "1" and not has_cont:
        note("19-grafa: konteyner belgisi bor, lekin raqami topilmadi — 31-grafaga konteyner raqamini kiriting (temir yo'l / dengiz)",
             "Графа 19: отмечен контейнер, но номер не найден — укажите номер контейнера в графе 31 (ж/д / море)")
    elif has_cont and str(decl.get("container") or "") != "1":
        decl["container"] = "1"
    elif decl.get("container") in (None, ""):
        decl["container"] = "0"
    # rejimga xos qoidalar — 2773-son yo'riqnoma boblari bo'yicha (9/11/24/50-grafa, 44-grafa kodlari, 47 СП ...)
    from . import rules2773
    notes += rules2773.apply(decl, fields)
    return notes


def grafa_check(decl):
    """AIS Deklarantning rejim jadvali (modes.open) bo'yicha: yopiq grafa to'ldirilganmi, majburiy ochiq grafa bo'shmi."""
    om, m = open_map(decl.get("regime"), decl.get("procedure"))
    if not om:
        return []
    out = []
    title = f"{m['name']} {m['code']} — {m['title']}"
    for g, fn in GRAFA_VAL.items():
        if g in om and not om[g]:
            try:
                v = fn(decl)
            except Exception:
                v = None
            if _has(v):
                out.append(("DIQQAT", g[2:].rstrip("ab"),
                            f"{title}: AIS bo'yicha {g[2:]}-grafa bu rejimda yopiq — XML'da bo'sh qoldiriladi ‖ "
                            f"{title}: по АИС графа {g[2:]} в этом режиме закрыта — в XML она будет оставлена пустой"))
    person = len(re.sub(r"\D", "", str((decl.get("consignee") or {}).get("inn") or ""))) == 14
    for g, (box, name, fn) in REQUIRED.items():
        if g == "Gr28" and person:
            continue                    # jismoniy shaxs (JSHSHIR) — bank rekvizitlari bo'lmasligi mumkin
        if om.get(g, True):
            try:
                v = fn(decl)
            except Exception:
                v = None
            if not _has(v):
                out.append(("XATO", box, f"{title}: {box}-grafa ({name}) bu rejimda majburiy, lekin bo'sh ‖ "
                                         f"{title}: графа {box} ({REQUIRED_RU.get(box, name)}) в этом режиме обязательна, но пуста"))
    return out


def own_broker():
    """Brokerning o'z 14 va 54-grafa ma'lumoti — AIS bazasidagi eng so'nggi to'liq deklaratsiyadan."""
    c = _open("data.gs")
    if not c:
        return {}
    r = c.execute("""SELECT ID_DECLARATION FROM DECLARATION WHERE GR14_NAME IS NOT NULL AND GR54_FIO IS NOT NULL
                     ORDER BY ID_DECLARATION DESC LIMIT 1""").fetchone()
    c.close()
    if not r:
        return {}
    t = to_decl(r[0])
    out = {k: t[k] for k in ("broker", "declarant") if t.get(k)}
    return out
