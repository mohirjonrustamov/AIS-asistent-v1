"""ПНД (НД bo'yicha to'liq BYD, 2773-son yo'riqnoma 191-bob, 883–884-bandlar).

Asosiy qoida: ПНД — bojxona qabul qilgan НД ning to'liq nusxasi. Shuning uchun hamma narsa НД dan olinadi
(shablondan emas). Faqat quyidagilar o'zgaradi:
  * 1-grafa uchinchi bo'limi — «ПНД»; blanka raqami va ro'yxat raqami — НД niki (P2T1 / P21T1);
  * 44-grafa: НД dagi garov hujjati (851 БССТ va h.k.) o'rniga muvofiqlik sertifikati (417/418...) qo'yiladi;
    НД ni boshqa broker topshirgan bo'lsa, uning ishonchnomasi (899) o'rniga — bizning mas'ul shaxsning ishonchnomasi;
  * 14 va 54-grafalar — bizning broker va deklarant (profil);
  * kurs — НД sanasidagi AIS kursi;
  * 37-grafa 3-qismi: НД dagi 036 (hujjatlarsiz shartli chiqarish) → 000.
Model faqat НД ni o'qiydi (matnlar so'zma-so'z), qolganini bu modul qoidalar bilan yig'adi.
"""
import json
import re

from . import ai, db

PLEDGE_CODES = {"851", "852", "853", "854", "855", "856", "857", "858"}   # НД da vaqtinchalik (garov/majburiyat) hujjatlar
CERT_CODES = {"417", "418", "419", "404", "406", "407", "408", "410", "413", "420", "431", "441", "442", "405", "867"}

ND_RULES = """You read an accepted Uzbekistan customs declaration of type НД (incomplete declaration, regime ИМ 40)
and the documents that arrived later (conformity certificate etc.). A ПНД (full declaration) will be built from it.
Copy every field EXACTLY as printed in the НД — the same words, spelling, punctuation and line breaks, even if they look wrong.
Never translate, never "improve", never take anything from the invoice if the НД has it.
- header: the number in the top right after «А» (e.g. "EDD543500") is blank. The «Справочный номер» POST / DD.MM.YYYY / NUMBER
  in grafa 7 gives post, date (ISO), reg_number.
- g2: the full text of grafa 2 (sender) as one string, lines joined with a single space.
  g2_lines: the same text as printed, one array element per printed line (keep the line breaks of the НД).
- g8 / g9: first printed line(s) of the grafa = name, then the address line(s); okpo (№ after name), inn, region (СОАТО code).
- g14: broker name and inn as printed.  g18 / g21: vehicle number(s) ONLY (without the word «АВТО») and the numeric country code.
- g11, g15: NUMERIC country codes (the small code boxes, e.g. 156), never the country name.  g20: code (e.g. 14), incoterm, place, last box (e.g. 20).
- g22: currency code and total.  g23: exchange rate.  g24: two codes.  g25, g26: transport mode codes.  g29: post code.
- g28: inn of account holder, bank inn, bank name.  g30: SOATO code at the start and the rest of the text; licence number if any.
- g40: previous document POST / DD.MM.YYYY / NUMBER.  g50: full text (responsible persons, commitment).  g54: as printed.
- C (grafa «C»): payer inn, bank inn, the 2-digit, 2-digit and 5-digit codes, and the date printed under them.
- items: for each goods item: text31 = the text after «1:» up to «2:» (starting with "1) ..."), exactly;
  pkg_type and pkg_count from «2: X/N»; line8 «8:», line9 «9:», line10 «10:» as printed (may be empty);
  brand as printed (e.g. «БЕЗ МАРКИ»); hs (g33); origin (g34); gross (g35); net (g38); g37 two parts (e.g. "40 00": procedure, previous);
  g37 third code if printed; invoice value (g42); customs value (g45); statistical value (g46); payments g47: list of {type, base, rate, sum}.
  qty and unit from the text («- 2 шт»).
- g44: every document line: code (3 digits; «6. 20» is code 620), abbreviation, number, date (ISO), note (e.g. «часть», «Ген.доверенность»). Include 875 MXIK.
- new_docs: EVERY document that is uploaded as a separate file (conformity certificate 417 «ССТ», 418 «УЗСТ», sanitary
  conclusion 406 «СЭЗ», phytosanitary 419 «ФТСС», certificate of origin 701, export declaration 804, invoice 220, CMR 202 ...):
  the 3-digit AIS code (always fill it), abbreviation, number and date (ISO) exactly as printed
  in that document itself (Latin letters stay Latin) — also when the same document is already in the НД 44 list.
- checks: discrepancies between the НД and the other documents (numbers, weights, quantities, invoice/CMR numbers in the certificate),
  each as {"uz": "...", "ru": "..."}.
"""

S = {"type": "string"}
N = {"type": "number"}
ND_TOOL = {
    "name": "nd_oqish",
    "description": "НД ma'lumotlari (so'zma-so'z) va keyin kelgan hujjatlar",
    "input_schema": {"type": "object", "properties": {
        "blank": S, "post": S, "date": S, "reg_number": S,
        "g2": S, "g2_lines": {"type": "array", "items": S},
        "g8": {"type": "object", "properties": {"name": S, "address": S, "okpo": S, "inn": S, "region": S}},
        "g9": {"type": "object", "properties": {"name": S, "address": S, "okpo": S, "inn": S, "region": S}},
        "g11": S, "g14": {"type": "object", "properties": {"name": S, "inn": S}},
        "g15": S,
        "g18": {"type": "object", "properties": {"number": S, "country": S}},
        "g21": {"type": "object", "properties": {"number": S, "country": S}},
        "g20": {"type": "object", "properties": {"code": S, "incoterm": S, "place": S, "box": S}},
        "g22": {"type": "object", "properties": {"currency": S, "total": N}},
        "g23": N, "g24": {"type": "array", "items": S}, "g25": S, "g26": S, "g29": S,
        "g28": {"type": "object", "properties": {"holder_inn": S, "bank_inn": S, "name": S}},
        "g30": {"type": "object", "properties": {"soato": S, "text": S, "license": S}},
        "g40": {"type": "object", "properties": {"post": S, "date": S, "number": S}},
        "g50": S, "g54": S,
        "C": {"type": "object", "properties": {"payer_inn": S, "bank_inn": S, "c1": S, "c2": S, "number": S, "date": S}},
        "items": {"type": "array", "items": {"type": "object", "properties": {
            "no": {"type": "integer"}, "text31": S, "qty": N, "qty_unit": S, "pkg_type": S, "pkg_count": N,
            "line8": S, "line9": S, "line10": S, "brand": S, "hs": S, "origin": S, "gross": N, "net": N,
            "g37_proc": S, "g37_prev": S, "g37_3": S, "invoice_value": N, "customs_value": N, "stat_value": N,
            "payments": {"type": "array", "items": {"type": "object", "properties": {
                "type": S, "base": N, "rate": N, "sum": N}}}}}},
        "g44": {"type": "array", "items": {"type": "object", "properties": {
            "code": S, "abbr": S, "number": S, "date": S, "note": S}}},
        "new_docs": {"type": "array", "items": {"type": "object", "properties": {
            "code": S, "abbr": S, "number": S, "date": S, "note": S}}},
        "checks": {"type": "array", "items": ai.BI},
        "confidence": N},
        "required": ["blank", "post", "date", "reg_number", "g8", "items", "g44"]},
}


def read_nd(files, user_id, job_id, note=""):
    content = [{"type": "text", "text": "=== НД va keyin kelgan hujjatlar ==="}]
    for f in files:
        content += ai._file_block(f["path"], f["name"])
    if note:
        content.append({"type": "text", "text": "Deklarant izohi: " + note})
    main, strong, _ = ai.models()
    out = ai._call(strong, ND_RULES, content, ND_TOOL, user_id, job_id)   # НД — eng muhim manba: kuchli model
    out["_model"] = strong
    if not (_s(out.get("reg_number")) or _s(out.get("blank"))) or not (out.get("items") or []):
        raise ValueError("Yuklangan fayllar orasida НД (to'liq bo'lmagan deklaratsiya) topilmadi — НД ning PDF/rasmini ham "
                         "qo'shib qayta yuboring / Среди загруженных файлов не найдена НД (неполная декларация) — добавьте "
                         "PDF или фото НД и отправьте снова")
    return out


def _abbr_codes():
    """AIS hujjat qisqartmasi → 44-grafa kodi (masalan СЭЗ → 406, ССТ → 417)."""
    try:
        import os
        d = json.load(open(os.path.join(os.path.dirname(__file__), "kb2773", "docs44.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    m = {}
    for x in d:
        for k in (x.get("code_ru"), x.get("code")):
            k = _s(k).upper()
            if k and k not in m and _s(x.get("n")).isdigit():
                m[k] = _s(x.get("n"))
    return m


def _code(x):
    """Hujjat kodi: «6. 20» → «620»; kod yo'q bo'lsa — qisqartmadan (СЭЗ → 406)."""
    c = re.sub(r"\D", "", _s(x.get("code")))
    if len(c) == 3:
        return c
    return _abbr_codes().get(_s(x.get("abbr")).upper(), _s(x.get("code")))


def _s(v):
    return ("" if v is None else str(v)).strip()


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(f) if f == int(f) else f


LOOK = str.maketrans("АВСЕНКМОРТХаеорсухі", "ABCEHKMOPTXaeopcyxi")


def _same(a, b):
    """Raqamlar bir xilmi (kirill/lotin o'xshash harflar farqi hisobga olinmaydi)."""
    f = lambda x: re.sub(r"[\s.\-/№]", "", _s(x)).translate(LOOK).upper()
    return f(a) == f(b) and f(a) != ""


def _country(v):
    """«КИТАЙ» → 156. Model kod o'rniga nom bersa ham raqamli kod qaytadi."""
    v = _s(v)
    if not v or v.isdigit():
        return v
    try:
        from . import aisdb
        for code, name in (aisdb.refs().get("countries") or {}).items():
            if name.strip().upper() == v.upper():
                return code
    except Exception:
        pass
    return {"КИТАЙ": "156", "КАЗАХСТАН": "398", "РОССИЯ": "643", "ТУРЦИЯ": "792", "ИРАН": "364", "ГЕРМАНИЯ": "276",
            "ИТАЛИЯ": "380", "УЗБЕКИСТАН": "860", "ЭСТОНИЯ": "233", "КЫРГЫЗСТАН": "417"}.get(v.upper(), v)


def _vehicle(v):
    return re.sub(r"^(АВТО|АВИА|Ж/Д|AUTO)\s+", "", _s(v), flags=re.I)


def _surname(text):
    m = re.search(r"([А-ЯЁA-Z][а-яёa-z]{2,})", text or "")
    return m.group(1).lower() if m else ""


def _people(c, inn):
    """Kompaniyaning mas'ul shaxslari: shablonlar, rekvizitlar va (admin uchun) AIS bazasi tarixidan."""
    out = []
    for t in [db.jload(c["template_json"])] + [db.jload(r["template_json"]) for r in
                                              db.q("SELECT template_json FROM company_templates WHERE company_id=?", (c["id"],))]:
        if t and t.get("responsible"):
            out.append(t["responsible"])
    req = db.jload(c["req_json"]) if c["req_json"] else {}
    if req.get("responsible"):
        out.append(req["responsible"])
    try:
        from . import aisdb
        e = aisdb.company(inn) if aisdb.available() else None
        for x in (e or {}).get("decls", [])[:80]:
            try:
                r = aisdb.to_decl(x["id"]).get("responsible")
            except Exception:
                continue
            if r and r.get("text"):
                out.append(r)
    except Exception:
        pass
    return out


def _consignee_phone(c, inn, name):
    """8-grafa telefoni (НД da bosilmaydi): shu filial nomi bilan mos keladigan oldingi deklaratsiyadan."""
    key = next((w for w in re.findall(r"[А-ЯЁа-яё]{5,}", name or "") if w.lower() not in ("узтрансгаз", "бухарское", "бухарская")), "")
    key = key[:6].lower()
    cands = []
    t = db.jload(c["template_json"]) if c["template_json"] else None
    if t:
        cands.append(t.get("consignee") or {})
    try:
        from . import aisdb
        e = aisdb.company(inn) if aisdb.available() else None
        for x in (e or {}).get("decls", [])[:80]:
            try:
                cands.append(aisdb.to_decl(x["id"]).get("consignee") or {})
            except Exception:
                continue
    except Exception:
        pass
    for k in cands:
        if key and key in (k.get("name") or "").lower() and k.get("phone"):
            return k["phone"]
    return None


def _poa(resp):
    m = re.search(r"№\s*([^\s]+)\s+от\s+(\d\d)\.(\d\d)\.(\d{4})", (resp or {}).get("poa_text") or "")
    return {"number": m.group(1), "date": f"{m.group(4)}-{m.group(3)}-{m.group(2)}"} if m else None


def split_g2(lines, flat, limit=100):
    """2-grafa → P6T1 / P7T1 / P8T1 (har biri ≤100 belgi). НД dagi qatorlar saqlanadi, kompaniya nomi bo'linmaydi."""
    lines = [" ".join(_s(x).split()) for x in lines if _s(x).strip()]
    if not lines:
        lines = [flat]
    parts = []
    for ln in lines:
        while len(ln) > limit:                       # bitta qator juda uzun — yangi kompaniya boshlanishidan yoki so'zdan
            q = [m.start() for m in re.finditer(r'\s["«]', ln[:limit + 1]) if m.start() >= 30]
            cut = q[-1] if q else ln.rfind(" ", 0, limit + 1)
            cut = cut if cut > 30 else limit
            parts.append(ln[:cut].strip())
            ln = ln[cut:].strip()
        parts.append(ln)
    if len(parts) <= 3:
        slots = parts
    else:                                            # 3 tadan ko'p — sig'gancha qo'shni qatorlarni birlashtiramiz
        slots = []
        for ptxt in parts:
            if slots and (len(slots[-1]) + 1 + len(ptxt) <= limit or len(slots) == 3):
                slots[-1] = slots[-1] + " " + ptxt
            else:
                slots.append(ptxt)
    slots += ["", "", ""]
    return slots[0][:limit], slots[1][:limit], slots[2][:limit]


def _pkg_from_text(text):
    """Joylar soni 31-grafa matnidan («18 паллет», «мест 18»), model qaytarmagan bo'lsa."""
    m = re.search(r"мест\s*:?\s*(\d+)", text or "", re.I) or \
        re.search(r"(\d+)\s*(?:паллет|поддон|короб|ящик|мешк|кип|рулон|бочк|место|мест)", text or "", re.I)
    return int(m.group(1)) if m else 0


def keep_pledge(note):
    """Deklarant izohida 851 / БССТ / xat (письмо) qoldirilsin deyilgan bo'lsa — НД dagi 851 o'chirilmaydi."""
    return bool(re.search(r"851|бсст|bsst|б\.?с\.?с\.?т|\bxat(i|ni|ga|lar)?\b|\bхат(и|ни|га)?\b|письм", note or "", re.I))


def build(nd, c, u, tmpl, note=""):
    """НД → ПНД deklaratsiyasi (semantik JSON). Qaytaradi (decl, ogohlantirishlar)."""
    from . import aisdb
    warns = []
    W = lambda uz, ru: warns.append({"uz": uz, "ru": ru})
    g8, g9 = nd.get("g8") or {}, nd.get("g9") or {}
    inn = re.sub(r"\D", "", _s(g8.get("inn")) or _s(c["inn"]))
    t = tmpl or {}
    date = _s(nd.get("date"))
    d = {"blank": _s(nd.get("blank")), "regime": "ИМ", "procedure": "40", "decl_kind": "ПНД",
         "reg_number": _s(nd.get("reg_number")), "post": _s(nd.get("post")), "date": date}
    g2 = " ".join(_s(nd.get("g2")).split())
    s6, s7, s8 = split_g2(nd.get("g2_lines") or [], g2)
    d["exporter"] = {"name": s6, "address": s7 or None, "address2": s8 or None}
    d["consignee"] = {"name": _s(g8.get("name")), "address": _s(g8.get("address")), "okpo": _s(g8.get("okpo")) or None,
                      "inn": inn, "soato": _s(g8.get("region")),
                      "phone": _consignee_phone(c, inn, g8.get("name")) or (t.get("consignee") or {}).get("phone")}
    if not d["consignee"]["phone"]:
        W("8-grafa telefoni НД da yo'q va oldingi deklaratsiyalarda topilmadi — kiriting",
          "Телефона графы 8 нет в НД и в прошлых декларациях — введите")
    fin = t.get("financial") or {}
    if fin.get("inn") and fin["inn"] == re.sub(r"\D", "", _s(g9.get("inn"))):
        d["financial"] = fin                    # AIS qabul qilgan yozuv shakli
    else:
        d["financial"] = {"name": _s(g9.get("name")), "address": _s(g9.get("address")), "okpo": _s(g9.get("okpo")) or None,
                          "inn": re.sub(r"\D", "", _s(g9.get("inn"))), "soato": _s(g9.get("region"))}
    if not d["financial"].get("okpo"):
        ok9 = _s(g9.get("okpo"))
        if not ok9 and d["financial"].get("inn") and d["financial"]["inn"] == inn:
            ok9 = d["consignee"].get("okpo")        # 9 = 8 (bir xil STIR) — OKPO ham bir xil
        if ok9:
            d["financial"]["okpo"] = ok9
    d["trade_country"] = _country(nd.get("g11")) or "156"
    d["P240T1"] = t.get("P240T1", "2")
    d["dispatch_country"] = _country(nd.get("g15"))
    d["P47T1"], d["container"], d["P55T1"] = "1", "0", "1"
    g20 = nd.get("g20") or {}
    d["delivery"] = {"code": _s(g20.get("code")), "incoterm": _s(g20.get("incoterm")), "place": _s(g20.get("place")),
                     "P53T1": _s(g20.get("box")) or None, "P241T1": "02" if "п/п" in g2.lower() else "01"}
    g22 = nd.get("g22") or {}
    d["currency"] = _s(g22.get("currency")) or "840"
    usd = aisdb.kurs(date, "840") if aisdb.available() else None
    eur = aisdb.kurs(date, "978") if aisdb.available() else None
    cur_rate = aisdb.kurs(date, d["currency"]) if aisdb.available() else None
    nd_rate = _num(nd.get("g23"))
    d["rate"] = cur_rate or nd_rate
    d["rate_usd"] = usd or (nd_rate if d["currency"] == "840" else None)
    d["rate_eur"] = eur
    if nd_rate and d["rate"] and abs(nd_rate - d["rate"]) > 0.005:
        W(f"НД kursi {nd_rate}, AIS bazasida {date} uchun {d['rate']} — tekshiring",
          f"Курс в НД {nd_rate}, в базе АИС на {date} — {d['rate']}; проверьте")
    g24 = nd.get("g24") or []
    d["P60T1"] = "1"
    d["P61T1"] = _s(g24[0]) if g24 else "01"
    d["P62T1"] = _s(g24[1]) if len(g24) > 1 else d["currency"]
    g28 = nd.get("g28") or {}
    bank = t.get("bank") or {}
    if bank.get("bank_inn") and bank["bank_inn"] == re.sub(r"\D", "", _s(g28.get("bank_inn"))):
        d["bank"] = bank
    else:
        d["bank"] = {"holder_inn": re.sub(r"\D", "", _s(g28.get("holder_inn"))),
                     "bank_inn": re.sub(r"\D", "", _s(g28.get("bank_inn"))), "name": _s(g28.get("name"))}
    d["border_post"] = _s(nd.get("g29"))
    g30 = nd.get("g30") or {}
    soato = re.sub(r"\D", "", _s(g30.get("soato")))
    lic = _s(g30.get("license"))
    if lic:
        wh = next((w for w in (aisdb.refs().get("warehouses") or []) if w["code"] == lic), None)
        d["inspection"] = {"license": lic, "soato": soato or (wh or {}).get("district"),
                           "license_date": (wh or {}).get("start") or None}
    else:
        txt = re.sub(r"^\s*\d{5,}\s*", "", _s(g30.get("text"))).strip()   # SOATO P207T1 da alohida turadi
        dn = aisdb.district_name(soato) or aisdb._ref_district(soato) if soato and not txt else ""
        d["inspection"] = {"address": txt or (f"{soato} {dn}".strip() if dn else None), "soato": soato}
    # 50-grafa: НД dagi mas'ul shaxs → bizdagi to'liq yozuv (F.I.Sh., ishonchnoma, JSHSHIR)
    g50 = _s(nd.get("g50")).lower()
    resp = next((p for p in _people(c, inn) if _surname(p.get("text")) and _surname(p.get("text")) in g50), None)
    if resp:
        d["responsible"] = {k: resp.get(k) for k in ("text", "poa_text", "pinfl")}
    else:
        d["responsible"] = {"text": _s(nd.get("g50")).split(";")[0][:100], "poa_text": None, "pinfl": None}
        W("50-grafadagi mas'ul shaxs bazada topilmadi — ishonchnoma va JSHSHIRni kiriting",
          "Ответственное лицо графы 50 не найдено — введите доверенность и ПИНФЛ")
    d["declarant"] = t.get("declarant") or {}
    d["broker"] = t.get("broker") or {}
    C = nd.get("C") or {}
    d["payment_doc"] = {"payer_inn": re.sub(r"\D", "", _s(C.get("payer_inn"))), "P97T1": _s(C.get("c1")),
                        "P98T1": _s(C.get("c2")), "number": _s(C.get("number")), "date": _s(C.get("date")) or None,
                        "bank_inn": re.sub(r"\D", "", _s(C.get("bank_inn")))}
    d["P115T1"] = "3"
    tr = lambda g: {"number": _vehicle(g.get("number")), "type": "АВТО" if _s(nd.get("g25")) == "30" else None,
                    "country": _country(g.get("country"))}
    d["transport"] = {"departure": tr(nd.get("g18") or {}), "border": tr(nd.get("g21") or nd.get("g18") or {}),
                      "border_mode": _s(nd.get("g25")) or "30", "inland_mode": _s(nd.get("g26")) or "30"}
    g40 = nd.get("g40") or {}
    if g40.get("number"):
        d["previous_doc"] = {"post": _s(g40.get("post")), "date": _s(g40.get("date")), "number": _s(g40.get("number")),
                             "kind": "ТД", "crossed": _s(C.get("date")) or _s(g40.get("date"))}
    # 44-grafa
    docs, mx = [], None
    nd_broker = re.sub(r"\D", "", _s((nd.get("g14") or {}).get("inn")))
    own_broker = re.sub(r"\D", "", _s((d["broker"] or {}).get("inn")))
    for x in nd.get("g44") or []:
        code = _code(x)
        if code == "875":
            mx = _s(x.get("number"))
            continue
        if code in PLEDGE_CODES and not keep_pledge(note):
            continue                            # odatda: БССТ o'rniga sertifikat (izohda xat so'ralmagan bo'lsa)
        if code == "899" and nd_broker and own_broker and nd_broker != own_broker and "довер" in _s(x.get("note")).lower():
            continue                            # НД ni boshqa broker topshirgan — uning ishonchnomasi bizga tegishli emas
        num = _s(x.get("number"))
        if code != "301":               # sertifikat/CO/invoys raqami — hujjatning o'zidagi yozuv (lotin/kirill)
            src = next((y for y in nd.get("new_docs") or [] if _code(y) == code and _same(y.get("number"), num)), None)
            if src and _s(src.get("number")) != num:
                num = _s(src.get("number"))
            elif not src and code in ("701", "417", "418", "804") and re.search(r"\d", num) \
                    and all(ch in "АВСЕНКМОРТХ" or not ("А" <= ch <= "я" or ch in "Ёё") for ch in num.upper()):
                num = num.translate(LOOK)       # CO/sertifikat raqamlari lotincha (kirill o'xshash harflar — OCR/klaviatura)
        rec = {"code": code, "abbr": _s(x.get("abbr")), "number": num, "date": _s(x.get("date")) or None}
        nt = _s(x.get("note"))
        if nt and code in ("202", "899"):
            rec["note"] = "Доверенность" if code == "899" else nt
        docs.append({k: v for k, v in rec.items() if v})
    have = {x["code"] for x in docs}
    for x in nd.get("new_docs") or []:
        code = _code(x)
        if not code:
            W(f"Yangi hujjat «{_s(x.get('abbr'))} № {_s(x.get('number'))}» kodi aniqlanmadi — 44-grafaga qo'lda qo'shing",
              f"Код нового документа «{_s(x.get('abbr'))} № {_s(x.get('number'))}» не определён — добавьте в графу 44 вручную")
            continue
        if code and code not in have:
            docs.append({k: v for k, v in {"code": code, "abbr": _s(x.get("abbr")), "number": _s(x.get("number")),
                                           "date": _s(x.get("date")) or None}.items() if v})
            have.add(code)
    if not have & CERT_CODES:
        W("НД dan keyin olingan ruxsat hujjati (sertifikat 417/418, СЭЗ 406, fitosanitar 419 va h.k.) topilmadi — "
          "ПНД aynan shu hujjat bilan topshiriladi",
          "Не найден разрешительный документ, полученный после НД (сертификат 417/418, СЭЗ 406, фитосанитарный 419 и т.п.) — "
          "ПНД подаётся именно с ним")
    if "899" not in have:
        p = _poa(d["responsible"])
        if p:
            docs.append({"code": "899", "abbr": "ДРГДОК", **p, "note": "Доверенность"})
    if "904" not in have:
        docs.append({"code": "904", "abbr": "МЕТОД", "number": "1"})
    d["documents"] = sorted(docs, key=lambda x: x["code"])
    inv = [x for x in docs if x["code"] == "220"]
    d["invoice"] = [{"number": x.get("number"), "date": x.get("date")} for x in inv]
    k = next((x for x in docs if x["code"] == "301"), None)
    d["contract"] = {"number": k.get("number"), "date": k.get("date")} if k else {}
    d["cv_method"], d["P23T26"], d["dts_p10"] = "1", "0", False
    items = []
    for i, it in enumerate(nd.get("items") or [], 1):
        text = _s(it.get("text31"))
        text = re.sub(r"^1\)\s*", "", text)          # «1) ...» — AIS 31-grafani o'zi raqamlaydi
        x = {"no": it.get("no") or i, "description": text.rstrip(";").strip(), "brand": _s(it.get("brand")) or "БЕЗ МАРКИ",
             "places": int(_num(it.get("pkg_count")) or _pkg_from_text(text) or 0),
             "pkg_count": int(_num(it.get("pkg_count")) or _pkg_from_text(text) or 0) or None,
             "pkg_type": _s(it.get("pkg_type")) or None,
             "hs": _s(it.get("hs")), "origin": _s(it.get("origin")),
             "gross": _num(it.get("gross")), "net": _num(it.get("net")),
             "invoice_value": _num(it.get("invoice_value")), "customs_value": _num(it.get("customs_value")),
             "stat_value": _num(it.get("stat_value")),
             "P213T2": _s(it.get("line8")) or "000", "P214T2": _s(it.get("line9")) or None,
             "P30T2": t.get("items", [{}])[0].get("P30T2", "01") if t.get("items") else "01",
             "P16T2": _s(it.get("g37_prev")) or "00",
             # 37-grafa 3-qismi: НД da 036 («hujjatlar taqdim etilmagan holda shartli chiqarish»); ПНД da hujjatlar
             # taqdim etilgan — 000
             "P17T2": "000" if _s(it.get("g37_3")) in ("", "036") else _s(it.get("g37_3")), "P22T2": "1", "P37T2": "0",
             "qty": _num(it.get("qty")), "qty_unit": _s(it.get("qty_unit")) or "шт"}
        l10 = _s(it.get("line10"))
        if l10:
            yr, _, ex = l10.partition("/")
            ex = ex.strip()
            if ex and " ".join(ex.lower().split()) in " ".join(text.lower().split()):
                ex = ""                                 # 31-grafa tavsifida allaqachon bor — takrorlanmasin
            x["year"], x["extra_desc"] = yr.strip() or None, ex or None
        for p in it.get("payments") or []:
            if _s(p.get("type")) == "20":
                x["duty_rate"] = _num(p.get("rate"))
            if _s(p.get("type")) == "29":
                x["vat_rate"] = _num(p.get("rate"))
        x.setdefault("duty_rate", 0)
        if mx:
            x["mxik"] = mx
        items.append({k: v for k, v in x.items() if v not in (None, "")})
    d["items"] = items
    d["transport_costs"] = []
    d["_nd_payments"] = [p for it in nd.get("items") or [] for p in (it.get("payments") or [])]
    warns += nd.get("checks") or []
    for k, v in (("11", d.get("trade_country")), ("15", d.get("dispatch_country")), ("22", d.get("currency")),
                 ("7", d.get("post")), ("29", d.get("border_post"))):
        if v and not re.fullmatch(r"\d{3,5}", v):
            W(f"{k}-grafa kodi raqamli emas: «{v}» — tuzating", f"Код графы {k} не числовой: «{v}» — исправьте")
    for x in d["documents"]:
        n = x.get("number") or ""
        if re.search(r"[A-Za-z]", n) and re.search(r"[А-Яа-яЁё]", n):
            W(f"44-grafa {x['code']}: raqamda lotin va kirill harflari aralash — «{n}»",
              f"Графа 44 {x['code']}: в номере смешаны латиница и кириллица — «{n}»")

    def clean(o):
        if isinstance(o, dict):
            return {k: clean(v) for k, v in o.items() if v not in (None, "", {})}
        if isinstance(o, list):
            return [clean(v) for v in o]
        return o
    return clean(d), warns


def compare_payments(decl, calc):
    """Hisoblangan to'lovlar НД dagi bilan bir xilmi."""
    nd = decl.get("_nd_payments") or []
    if not nd:
        return []
    out = []
    mine = {}
    for it in calc["items"]:
        for p in it["_payments"]:
            mine[p["type"]] = mine.get(p["type"], 0) + float(p["sum"])
    theirs = {}
    for p in nd:
        theirs[_s(p.get("type"))] = theirs.get(_s(p.get("type")), 0) + float(p.get("sum") or 0)
    for k, v in theirs.items():
        if abs(mine.get(k, 0) - v) > 0.02:
            out.append(("DIQQAT", "47", f"To'lov {k}: НД da {v:,.2f}, hisoblangan {mine.get(k, 0):,.2f} — farqni tekshiring ‖ "
                                        f"Платёж {k}: в НД {v:,.2f}, рассчитано {mine.get(k, 0):,.2f} — проверьте разницу"))
    return out
