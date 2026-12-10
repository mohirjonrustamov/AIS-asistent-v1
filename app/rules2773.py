"""BYD grafalarini rejim bo'yicha to'ldirish qoidalari — 2773-son yo'riqnoma (boblar) + Bojxona kodeksi + AIS rejim jadvali.

Deklaratsiyaning asosiy manbai — shu qoidalar. Oldingi deklaratsiya (namuna) faqat kompaniyaning doimiy ma'lumotlari
(rekvizitlar, tovar tavsifi uslubi) uchun ishlatiladi.

apply(decl)  — deklaratsiyani qoidalarga keltiradi (yo'riqnomaga ko'ra to'ldirilmaydigan grafalarni bo'shatadi,
               50-grafa majburiyati, 44-grafa kodlari, 47-grafa to'lov usuli ...). Qaytaradi: [{"uz","ru"}] izohlar.
check(decl)  — tekshiruv: yo'riqnoma bo'yicha majburiy grafa/hujjat yo'q bo'lsa — bob va band havolasi bilan xabar.
"""
import re
from datetime import date, timedelta

from . import regimes as R

DIR_RG = {"IM": "ИМ", "EK": "ЭК", "TR": "ТР", "ND": "НД"}
RG_DIR = {"ИМ": "IM", "ЭК": "EK", "ТР": "TR", "НД": "ND", "IM": "IM", "EK": "EK", "TR": "TR", "ND": "ND"}

# 50-grafa majburiyat matnlari (yo'riqnoma so'zma-so'z)
OB_STORE = "Обязуюсь обратиться в таможенные органы для помещения товаров в иной таможенный режим до {d}"
OB_TEMP_IN = "Обязуюсь вывезти товары обратно либо перевести в иной таможенный режим до {d}"
OB_TEMP_OUT = "Обязуюсь ввезти товары обратно либо перевести в иной таможенный режим до {d}"
OB_PROC_OUT = "Обязуюсь после истечения сроков переработки товара заявить таможенному органу о его помещении в иной таможенный режим до {d}"
OB_PROC_IN = "Обязуюсь после истечения сроков переработки товара заявить таможенному органу о его помещении в иной таможенный режим"
OB_ND = "Обязуюсь представить полную ГТД до {d}"
OB_FREE_WH = "Товары должны быть вывезены со склада до {d}"
RESP = "Ответственность за представленные документы и сведения несет "
OB_ANY = re.compile(r"\s*(?:Обязуюсь|Товары должны быть вывезены)[^\n]*?(?:до\s*\d{2}\.\d{2}\.\d{4}|режим(?!\s*до))\.?", re.I)

# Rejimga xos qoidalar. Har biri: bob/band havolasi bilan.
#  role      — kompaniya (rekvizitlar) qaysi grafaga: 8 (import), 2 (eksport), 9 (tranzit: tashuvchi)
#  ob        — 50-grafa majburiyati: (matn, muddat manbai, band). Muddat: ("years", 3) / ("days", 60) / ("field", kalit) / None
#  resale    — 9, 11, 24-grafalar faqat tovar keyinchalik tashqi savdo kontrakti bo'yicha sotilsa to'ldiriladi
#  docs_add  — 44-grafa qo'shimcha kodlari (maydon kaliti → kod), docs_drop — 44-grafaga yozilmaydigan kodlar
#  pay       — 47-grafa «СП» ustuni; dest/disp — 17/15-grafa majburiy qiymati; note — o'ziga xos eslatmalar
SPEC = {
    "IM40": {"role": "8"},
    "ND40": {"role": "8", "feat": "036"},   # 50-grafa: faqat shaxs; to'liq BYD muddatini mijoz AIS'da «?» tugmasi bilan qo'yadi
    "IM40PND": {"role": "8"},
    "IM41": {"role": "8", "need40": "7-bob, 31-band"},
    "IM42": {"role": "8", "ob": (OB_TEMP_IN, ("field", "deadline", None), "8-bob, 34-band"), "pay": ("УН", "8-bob, 34-band")},
    "IM51": {"role": "8", "ob": (OB_PROC_IN, None, "16-bob, 78-band"),
             "note": [("42-grafa: qayta ishlash xizmati qiymati (bepul bo'lsa 0) yoki import kontrakti bo'yicha tovar qiymati — 16-bob, 78-band",
                       "Графа 42: стоимость услуг по переработке (безвозмездно — 0) или стоимость товара по импортному контракту — гл. 16, п. 78")]},
    "IM70": {"role": "8", "ob": (OB_STORE, ("field", "deadline", 60), "10-bob, 42-band"), "docs_add": {"store_reason": "905"},
             "docs_drop": {"301"}, "wh": "10-bob, 42-band"},
    "IM74": {"role": "8", "ob": (OB_STORE, ("years", 3), "11-bob, 45-band"), "resale": "11-bob, 45-band",
             "docs_add": {"store_reason": "905"}, "docs_drop": {"301"}, "wh": "11-bob, 45-band"},
    "IM71": {"role": "8", "note": [("43-grafa: 1 — tovar 8-grafadagi shaxsning o'z ehtiyojlari uchun, 0 — aks holda (12-bob, 51-band)",
                                    "Графа 43: 1 — товар для собственных нужд лица из графы 8, 0 — иначе (гл. 12, п. 51)")]},
    "EK71": {"role": "2", "dest": ("860", "12-bob, 48-band"),
             "note": [("43-grafa: 1 — tovar 8-grafadagi shaxsning o'z ehtiyojlari uchun, 0 — aks holda (12-bob, 48-band)",
                       "Графа 43: 1 — товар для собственных нужд лица из графы 8, 0 — иначе (гл. 12, п. 48)")]},
    "IM73": {"role": "8", "wh": "13-bob, 62-band"},
    "EK73": {"role": "2", "dest": ("860", "13-bob, 59-band"), "ob": (OB_FREE_WH, ("field", "deadline", None), "13-bob, 59-band"),
             "ob_optional": True},
    "IM72": {"role": "8", "wh": "14-bob, 68-band"},
    "EK72": {"role": "2", "wh": "14-bob, 68-band"},
    "EK10": {"role": "2"},
    "EK11": {"role": "2", "need40": "6-bob, 28-band"},
    "EK12": {"role": "2", "ob": (OB_TEMP_OUT, ("field", "deadline", None), "9-bob, 38-band"), "pay": ("УН", "9-bob, 38-band")},
    "EK61": {"role": "2", "ob": (OB_PROC_OUT, ("field", "deadline", None), "15-bob, 71-band"),
             "note": [("42-grafa: qayta ishlash xizmati qiymati, bepul bo'lsa 0 (15-bob, 71-band)",
                       "Графа 42: стоимость услуг по переработке, безвозмездно — 0 (гл. 15, п. 71)")]},
    "TR80": {"role": "9"},
    "IM75": {"role": "8"},
    "IM76": {"role": "8"},
}
# Rejim bo'yicha majburiy 44-grafa hujjatlari (regimes.py dagi «m» darajali, raqamli kodlilar) — tekshiruv uchun


# ---------------------------------------------------------------- barcha rejimlar uchun umumiy qoidalar (5-bob, 25-band)
IDN_RE = re.compile(r"^\s*(\d{9})\s+(\d{9}|\d{14})\s+(\d{2})\s+(\d{2})\s+(\d{5})\s*$")
APOS = str.maketrans({"ʻ": "'", "ʼ": "'", "‘": "'", "’": "'", "`": "'", "´": "'"})
# 31-grafa 9/10-band: texnologik uskunalar (5-bob 25-band, 31-grafa) — 4 xonali pozitsiyalar oralig'i va istisnolar
TECH_RANGES = [(8401, 8414), (8415, 8415), (8416, 8418), (8419, 8422), (8423, 8423), (8424, 8450), (8451, 8451),
               (8452, 8452), (8453, 8466), (8474, 8480), (8486, 8486), (8501, 8504), (8514, 8515), (8526, 8526),
               (8530, 8531), (8537, 8538), (8543, 8543), (9006, 9008), (9010, 9016), (9018, 9020), (9022, 9024),
               (9027, 9027), (9030, 9033)]
TECH_EXCL = ("8414202000", "8414208000", "8414510000", "8415101000", "8415109000", "841810", "841820", "841830",
             "841840", "841850", "8422110000", "8423101000", "845011", "845012", "845013", "845014", "845015", "845016",
             "845017", "845018", "845019", "845210", "9018311001", "9018311009", "9018319001", "9018319009",
             "9018321000", "9018329000", "9018390000", "9018491000", "9018499000", "9018905001")
NO_BRAND = {"", "ОТСУТСТВУЕТ", "НЕТ", "-", "—", "N/A", "NONE", "БЕЗ БРЕНДА", "БЕЗ МАРКИ", "NO BRAND", "YO'Q"}


def is_tech(hs):
    h = re.sub(r"\D", "", str(hs or ""))
    if len(h) < 4 or any(h.startswith(x) for x in TECH_EXCL):
        return False
    p = int(h[:4])
    return any(a <= p <= b for a, b in TECH_RANGES)


def norm_phone(p):
    if re.fullmatch(r"\+?\d{7,13}", str(p or "").strip()):
        return str(p).strip()                        # allaqachon toza (AIS 20 belgi; «901234567» ham qabul qilinadi)
    d = re.sub(r"\D", "", str(p or ""))
    if len(d) == 12 and d.startswith("998"):
        return "+" + d
    if len(d) == 9:
        return "+998" + d
    return ("+" + d) if d and str(p).strip().startswith("+") else (d or None)


def _dmy_iso(v):
    d = _parse_date(v)
    return _dmy(d) if d else None


def common(decl, note, role_="8"):
    """Har bir rejimda: C grafa (IDN, kirish sanasi), 44-grafa, 30-grafa, manzil/telefon, 20/24-grafa, 31-grafa 9/10."""
    from .aisdb import warehouse_info, address_with_region, post_for_soato, post_for_license
    from gtd.refs import INCOTERM_CODE, DOC_ABBR
    docs = [d for d in decl.get("documents") or [] if isinstance(d, dict)] if isinstance(decl.get("documents"), list) else []
    # C grafa 1: tashqi savdo kontraktining IDN'i (YEIAT) — 44-grafaga emas
    pd = decl.get("payment_doc") if isinstance(decl.get("payment_doc"), dict) else {}
    if not pd.get("number"):
        for d in list(docs):
            m = IDN_RE.match(str(d.get("number") or ""))
            if m and str(d.get("code") or "") in ("306", "300", "301", "") :
                decl["payment_doc"] = dict(pd, bank_inn=m.group(1), payer_inn=m.group(2), P97T1=m.group(3), P98T1=m.group(4),
                                           number=m.group(5))
                docs.remove(d)
                note(f"IDN {d['number']} C grafaga ko'chirildi (44-grafaga emas) — 5-bob, 25-band, «C» grafa",
                     f"IDN {d['number']} перенесён в графу «C» (не в графу 44) — гл. 5, п. 25, графа «C»")
                break
    # C grafa 2: kirish sanasi — chegara postida rasmiylashtirilgan tranzit deklaratsiyasi sanasi (taxmin emas)
    pv = decl.get("previous_doc") if isinstance(decl.get("previous_doc"), dict) else None
    if pv and pv.get("date") and pv.get("post") and str(pv.get("post")) == str(decl.get("border_post") or "") \
            and not pv.get("crossed_manual"):
        a, b = _iso(pv.get("crossed")), _iso(pv.get("date"))
        if not a:                                   # hujjatda kirish sanasi yo'q — chegara postidagi tranzit sanasi
            pv["crossed"] = pv["date"]
            note(f"C grafa: kirish sanasi tranzit deklaratsiyasining chegara postidagi sanasi — {_dmy_iso(pv['date'])}",
                 f"Графа «C»: дата ввоза — дата оформления транзитной декларации на приграничном посту — {_dmy_iso(pv['date'])}")
        elif b and abs((a - b).days) > 1:           # AIS amaliyoti: 0 yoki +1 kun; boshqasi — tekshirilsin
            note(f"C grafa: kirish sanasi {_dmy_iso(pv['crossed'])}, chegara postidagi tranzit sanasi {_dmy_iso(pv['date'])} — tekshiring",
                 f"Графа «C»: дата ввоза {_dmy_iso(pv['crossed'])}, дата транзитной декларации на границе {_dmy_iso(pv['date'])} — проверьте")
    # 44-grafa: qisqartma klassifikatordan; qadoq varag'i (222) yozilmaydi; sertifikat — faqat raqami
    out = []
    for d in docs:
        code = str(d.get("code") or "")
        if code == "222":
            continue
        ab = DOC_ABBR.get(code) or _abbr44(code)
        if ab:
            d["abbr"] = ab
        if code in ("701", "702", "417") and isinstance(d.get("number"), str) and " " in d["number"].strip():
            d["number"] = d["number"].split()[0]
        out.append(d)
    if len(out) != len(docs) or decl.get("documents") is not None:
        decl["documents"] = out
    # 30-grafa: ombor litsenziyasi → sana va tuman kodi AIS ma'lumotnomasidan
    insp = decl.get("inspection") if isinstance(decl.get("inspection"), dict) else None
    if insp and insp.get("license"):
        wi = warehouse_info(insp["license"])
        if wi:
            insp["license_date"] = insp.get("license_date") or wi["date"]
            insp["soato"] = insp.get("soato") or wi["soato"]
    ps = post_for_soato(insp["soato"]) if insp and insp.get("soato") else None
    pl = post_for_license(insp.get("license")) if insp and insp.get("license") else None
    if pl:
        ps = None                                   # ombor bo'yicha AIS tarixi tumandan ishonchliroq
    if not decl.get("post") and pl:
        decl["post"] = pl
        note(f"7-grafa: post {pl} — shu ombor ({insp.get('license')}) bo'yicha AIS'da qabul qilingan deklaratsiyalardan",
             f"Графа 7: пост {pl} — по принятым в АИС декларациям с этим складом ({insp.get('license')})")
    elif pl and str(decl.get("post")) != pl:
        note(f"7-grafa: post {decl['post']}, lekin shu ombor ({insp.get('license')}) bilan AIS'da {pl}-post — tekshiring",
             f"Графа 7: пост {decl['post']}, а с этим складом ({insp.get('license')}) в АИС оформлялись на посту {pl} — проверьте")
    if ps and not decl.get("post"):
        decl["post"] = ps
        note(f"7-grafa: post {ps} — tovar joylashgan ombor tumani bo'yicha", f"Графа 7: пост {ps} — по району склада")
    elif ps and str(decl.get("post")) != ps:
        note(f"7-grafa: post {decl['post']}, lekin ombor ({insp.get('license')}) {ps}-post hududida — tekshiring",
             f"Графа 7: пост {decl['post']}, а склад ({insp.get('license')}) в зоне поста {ps} — проверьте")
    # 8/9/2-grafa: manzil viloyat va tumandan; apostroflar; telefon
    for blk in ("consignee", "financial") + (("exporter",) if role_ == "2" else ()):
        b = decl.get(blk)
        if not isinstance(b, dict):
            continue
        for k in ("name", "address"):
            if isinstance(b.get(k), str):
                b[k] = b[k].translate(APOS)
        if b.get("address") and b.get("soato"):
            b["address"] = address_with_region(b["address"], b["soato"])
        if b.get("phone"):
            b["phone"] = norm_phone(b["phone"])
    dec = decl.get("declarant") if isinstance(decl.get("declarant"), dict) else None
    if dec:
        if dec.get("phone"):
            dec["phone"] = norm_phone(dec["phone"])
        if dec.get("email") and len(str(dec["email"])) > 20:      # AIS 20 belgi: kesilgan e-pochta noto'g'ri — yozilmaydi
            dec["email"] = None
    # 20-grafa: 1-qism raqamli kod
    dl = decl.get("delivery") if isinstance(decl.get("delivery"), dict) else None
    if dl and dl.get("incoterm") and not re.fullmatch(r"\d{2}", str(dl.get("code") or "")):
        c2 = INCOTERM_CODE.get(str(dl["incoterm"]).upper())
        if c2:
            dl["code"] = c2
    if dl and dl.get("place"):
        from .aisdb import is_border_place
        decl["_place_is_border"] = is_border_place(dl["place"])
    # 24-grafa o'ng qismi: hisob-kitob valyutasi kodi
    if decl.get("P62T1") is not None and not re.fullmatch(r"\d{3}", str(decl["P62T1"])):
        decl["P62T1"] = decl.get("currency")
        note("24-grafa o'ng qismi — hisob-kitob valyutasi kodi (5-bob, 25-band, 24-grafa)",
             "Графа 24, правый подраздел — код валюты расчёта (гл. 5, п. 25, графа 24)")
    # 31-grafa: marka; texnologik uskuna — 9 (soha kodi) va 10 (yil/texnik parametrlar)
    for it in decl.get("items") if isinstance(decl.get("items"), list) else []:
        if not isinstance(it, dict):
            continue
        gi = it.get("goods_info") if isinstance(it.get("goods_info"), dict) else {}
        ok_none = ("БЕЗ МАРКИ", "БЕЗ БРЕНДА")          # yo'riqnoma: «без марки», «без бренда» — ikkalasi ham to'g'ri
        if str(it.get("brand") or "").strip().upper() in NO_BRAND and str(it.get("brand") or "").strip().upper() not in ok_none:
            it["brand"] = "БЕЗ МАРКИ"
        if gi:
            if str(gi.get("trademark") or "").strip().upper() in NO_BRAND:
                gi["trademark"] = it.get("brand") or "БЕЗ МАРКИ"
            params = gi.get("tech_params") or gi.get("extra")
            if params and not gi.get("extra"):
                gi["extra"] = str(params)[:100]
        if is_tech(it.get("hs")):
            it["P214T2"] = it.get("P214T2") or "000"
            if gi.get("year") and not it.get("year"):
                it["year"] = str(gi["year"])[:4]
            params = gi.get("tech_params") or gi.get("extra")
            if params and not it.get("extra_desc"):
                it["extra_desc"] = str(params)
            if not it.get("year"):
                note(f"{it.get('no')}-tovar: texnologik uskuna (TN VED {it.get('hs')}) — 31-grafa 10-bandiga ishlab chiqarilgan yil "
                     f"va texnik parametrlar kerak (5-bob, 25-band)",
                     f"Товар {it.get('no')}: технологическое оборудование (ТН ВЭД {it.get('hs')}) — в графе 31 п. 10 нужен год "
                     f"изготовления и технические параметры (гл. 5, п. 25)")


def _abbr44(code):
    if not hasattr(_abbr44, "m"):
        import json, os
        try:
            p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kb2773", "docs44.json")
            _abbr44.m = {str(x.get("n")): x.get("code_ru") for x in json.load(open(p, encoding="utf-8"))}
        except (OSError, ValueError):
            _abbr44.m = {}
    return _abbr44.m.get(str(code))


def ru_band(t):
    """«11-bob, 45-band(lar)» → «гл. 11, п. 45» (ruscha matn ichida)."""
    return re.sub(r"(\d+)-bob, ([\d–, ]+?)-band(?:lar)?", r"гл. \1, п. \2", t)


def key_of(decl):
    k = decl.get("_regime")
    if isinstance(k, str) and k in SPEC:
        return k
    d = RG_DIR.get(str(decl.get("regime") or "").upper())
    k = f"{d}{decl.get('procedure') or ''}" if d else None
    if k and str(decl.get("decl_kind") or "").upper() in ("ПНД", "PND"):
        k += "PND"
    return k if k in SPEC else None


def role(key):
    return (SPEC.get(key) or {}).get("role", "8")


def _num_list(s):
    s = s.replace("«", " ").replace("»", " ").replace("“", " ").replace("”", " ").replace("С", "C").replace("S", "C")
    out = set()
    s = re.sub(r"\([^)]*\)", ",", s)                  # «7 (post kodi) 8» → «7 , 8»
    for p in re.split(r"[,;]|\s(?:va|и)\s", s):
        p = p.strip()
        m = re.match(r"(\d+)\s*([аa])?", p)
        if m:
            out.add(m.group(1) + ("a" if m.group(2) else ""))
        elif p.upper().startswith(("C", "B", "В")):
            out.add({"В": "B"}.get(p[0].upper(), p[0].upper()))
    return out


def fill_set(key):
    """Yo'riqnoma bo'yicha deklarant to'ldiradigan grafalar to'plami (bobdan o'qiladi)."""
    r = R.BY_KEY.get(key)
    if not r:
        return set()
    return _num_list(R.grafas(r) or "")


def band_of(key):
    r = R.BY_KEY.get(key) or {}
    return f"{r.get('bob', '?')}-bob, {r.get('bands', '?')}-bandlar", f"гл. {r.get('bob', '?')}, п. {r.get('bands', '?')}"


def _iso(d):
    try:
        return date.fromisoformat(str(d)[:10])
    except ValueError:
        return None


def _dmy(d):
    return d.strftime("%d.%m.%Y")


def _parse_date(s):
    s = str(s or "").strip()
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return _iso(m.group(0))
    m = re.search(r"(\d{1,2})[./](\d{1,2})[./](\d{4})", s)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    return None


def _plus_years(d, n):
    try:
        return d.replace(year=d.year + n)
    except ValueError:                       # 29-fevral
        return d.replace(year=d.year + n, day=28)


def _person(decl, override=None):
    """50-grafadagi shaxs (AIS amaliyoti: «F.I.Sh., lavozim, тел.+998...»): rejim formasi → AI/rekvizit (name, position,
    phone) → rekvizitdagi tayyor matn → deklarant. JSHSHIR faqat shu shaxsniki bo'lishi kerak."""
    resp = dict(decl["responsible"]) if isinstance(decl.get("responsible"), dict) else {}
    dec = decl.get("declarant") if isinstance(decl.get("declarant"), dict) else {}
    name = (override or resp.get("name") or "").strip()
    if name:
        cons = decl.get("consignee") if isinstance(decl.get("consignee"), dict) else {}
        phone = norm_phone(resp.get("phone") or cons.get("phone"))
        base = f"{name}, {resp.get('position') or 'Сотрудник'}" + (f", тел.{phone}" if phone else "")
        if resp.get("pinfl") and dec.get("pinfl") and str(resp["pinfl"]) == str(dec["pinfl"]) \
                and name.upper() != str(dec.get("name") or "").strip().upper():
            resp["pinfl"] = None                           # boshqa odamning (deklarantning) JSHSHIRi — yozilmaydi
        if override:
            resp["name"] = name
        return base, resp
    raw = OB_ANY.sub("", str(resp.get("text") or "")).replace(RESP, "").strip(" .")
    if raw:
        return raw, resp
    if dec.get("name"):
        base = dec["name"] + (f", тел.{norm_phone(dec['phone'])}" if dec.get("phone") else "")
        resp["pinfl"] = resp.get("pinfl") or dec.get("pinfl")
        return base, resp
    return "", resp


def _has(v):
    if isinstance(v, dict):
        return any(_has(x) for x in v.values())
    if isinstance(v, list):
        return any(_has(x) for x in v)
    return v not in (None, "", 0, "0")


def apply(decl, fields=None):
    """Deklaratsiyani yo'riqnoma qoidalariga keltiradi. fields — rejim formasidagi qo'shimcha maydonlar."""
    notes = []
    key = key_of(decl)
    if not key or decl.get("decl_kind") == "ПНД":
        return notes
    note = lambda uz, ru: notes.append({"uz": uz, "ru": ru_band(ru)})
    sp = SPEC[key]
    fields = dict(decl["_fields"] if isinstance(decl.get("_fields"), dict) else {}, **(fields if isinstance(fields, dict) else {}))
    if fields:
        decl["_fields"] = {k: v for k, v in fields.items() if v}
    fill = fill_set(key)
    b_uz, b_ru = band_of(key)
    try:
        common(decl, note, sp.get("role", "8"))
    except Exception as e:                                     # umumiy qoidalar xatosi deklaratsiyani to'xtatmasin
        note(f"Umumiy qoidalarda xato: {type(e).__name__}", f"Ошибка общих правил: {type(e).__name__}")
    try:
        from .aisdb import open_map
        om, _ = open_map(decl.get("regime"), decl.get("procedure"))
    except Exception:
        om = None
    om = om or {}
    off = lambda g: (fill and g not in fill and not any(x.startswith(g) for x in fill)) or om.get("Gr" + g) is False \
        or (om.get("Gr" + g + "a") is False and om.get("Gr" + g + "b") is False)
    cleared = []

    def clear(g, cond, fn):
        if cond:
            fn()
            cleared.append(g)
    tr = decl.get("transport") if isinstance(decl.get("transport"), dict) else None
    items = [it for it in decl.get("items") or [] if isinstance(it, dict)] if isinstance(decl.get("items"), list) else []
    # --- yo'riqnomaga ko'ra to'ldirilmaydigan grafalar
    resale = bool(fields.get("resale"))
    if _has(decl.get("financial")) and (off("9") or (sp.get("resale") and not resale)):
        clear("9", True, lambda: decl.__setitem__("financial", {}))
    if decl.get("trade_country") and (off("11") or (sp.get("resale") and not resale)):
        clear("11", True, lambda: (decl.__setitem__("trade_country", None), decl.__setitem__("P240T1", None)))
    if decl.get("dispatch_country") and off("15"):
        clear("15", True, lambda: decl.__setitem__("dispatch_country", None))
    if decl.get("dest_country") and off("17"):
        clear("17", True, lambda: decl.__setitem__("dest_country", None))
    if _has(decl.get("delivery")) and off("20"):
        clear("20", True, lambda: decl.__setitem__("delivery", {}))
    if tr is not None and _has(tr.get("border")) and off("21"):
        clear("21", True, lambda: (tr.__setitem__("border", {}), decl.__setitem__("P55T1", None)))
    if (decl.get("P61T1") or decl.get("P62T1")) and (off("24") or (sp.get("resale") and not resale)):
        clear("24", True, lambda: (decl.__setitem__("P61T1", None), decl.__setitem__("P62T1", None)))
    if off("34") and any(it.get("origin") for it in items):
        clear("34", True, lambda: [it.__setitem__("origin", None) for it in items])
    if decl.get("vat_deferred") and off("48"):
        clear("48", True, lambda: decl.__setitem__("vat_deferred", False))
    if _has(decl.get("warehouse")) and off("49") and not sp.get("wh"):
        clear("49", True, lambda: decl.__setitem__("warehouse", None))
    # XML'da ham bo'sh qoladigan grafalar (rejim bobida sanab o'tilmagan; 9/11/24 — qayta sotilmasa)
    closed = {g for g in ("9", "11", "12", "15", "17", "20", "21", "24", "25", "30", "45", "48", "49", "50", "C") if off(g)}
    if sp.get("resale") and not resale:
        closed |= {"9", "11", "24"}
    if sp.get("wh"):
        closed.discard("49")
    decl["_closed"] = sorted(closed)
    if om.get("Gr47") is False or (fill and "47" not in fill):
        decl["no_payments"] = True                 # 47-grafa (to'lovlar) bu rejimda yo'q: ИМ 75 va b.
    if cleared:
        note(f"Yo'riqnoma ({b_uz}) va AIS rejim jadvali bo'yicha to'ldirilmaydigan grafalar bo'shatildi: " + ", ".join(cleared),
             f"По Инструкции ({b_ru}) и таблице режимов АИС очищены графы, которые не заполняются: " + ", ".join(cleared))
    # --- 17-grafa (borish mamlakati)
    if sp.get("dest") and decl.get("dest_country") != sp["dest"][0]:
        decl["dest_country"] = sp["dest"][0]
        note(f"17-grafa: O'zbekiston ({sp['dest'][0]}) — {sp['dest'][1]}", f"Графа 17: Узбекистан ({sp['dest'][0]}) — {sp['dest'][1]}")
    # --- 47-grafa to'lov usuli
    if sp.get("pay") and decl.get("pay_method") != sp["pay"][0]:
        decl["pay_method"] = sp["pay"][0]
        note(f"47-grafa: to'lov usuli «{sp['pay'][0]}» — shartli hisoblash ({sp['pay'][1]})",
             f"Графа 47: способ платежа «{sp['pay'][0]}» — условное начисление ({sp['pay'][1]})")
    # --- 44-grafa
    docs = [d for d in decl.get("documents") or [] if isinstance(d, dict)] if isinstance(decl.get("documents"), list) else []
    codes = {str(d.get("code") or "") for d in docs}
    drop = set(sp.get("docs_drop") or ())
    if sp.get("resale") and resale:
        drop.discard("301")
    if drop & codes:
        decl["documents"] = docs = [d for d in docs if str(d.get("code") or "") not in drop]
        note(f"44-grafa: {', '.join(sorted(drop & codes))} bu rejimda yozilmaydi ({b_uz})",
             f"Графа 44: {', '.join(sorted(drop & codes))} в этом режиме не указывается ({b_ru})")
        for it in items:
            if isinstance(it.get("documents"), list):
                it["documents"] = [d for d in it["documents"] if not (isinstance(d, dict) and str(d.get("code") or "") in drop)]
    for fk, code in (sp.get("docs_add") or {}).items():
        v = str(fields.get(fk) or "").strip()
        if v and code not in codes:
            docs.append({"code": code, "number": v})
            decl["documents"] = docs
            codes.add(code)
    # --- 49-grafa: ombor litsenziyasi (rejim formasidagi maydondan)
    if sp.get("wh") and fields.get("wh_license") and not _has(decl.get("warehouse")):
        s = str(fields["wh_license"])
        d = _parse_date(s)
        num = re.sub(r"\s*(от|dan|sana)?\s*\d{1,4}[./-]\d{1,2}[./-]\d{2,4}.*$", "", s).strip(" ,;") or s.strip()
        decl["warehouse"] = {"license": num, "license_date": d.isoformat() if d else None}
    # --- 50-grafa (5-bob 25-band 50-grafa; rejim boblari): shaxs, ishonchnoma, majburiyat, JSHSHIR
    ob = sp.get("ob")
    text, term, band = ob if ob else (None, None, "")
    base, resp = _person(decl, str(fields.get("resp_person") or "").strip()[:150] or None)
    until = None
    if text and "{d}" in text:
        dd = _iso(decl.get("date"))
        if term and term[0] == "years" and dd:
            until = _plus_years(dd, term[1])
        elif term and term[0] == "days" and dd:
            until = dd + timedelta(days=term[1])
        elif term and term[0] == "field":
            until = _parse_date(fields.get(term[1])) or _parse_date(resp.get("full_decl_deadline"))
            if not until and term[2] and dd:
                until = dd + timedelta(days=term[2])
            elif until and term[2] and dd and until > dd + timedelta(days=term[2]):
                lim = _dmy(dd + timedelta(days=term[2]))
                note(f"50-grafa: muddat {_dmy(until)} Kodeks bo'yicha ruxsat etilgan {term[2]} kundan oshadi "
                     f"({lim} gacha) — tekshiring", f"Графа 50: срок {_dmy(until)} превышает {term[2]} дней по Кодексу "
                     f"(до {lim}) — проверьте")
    parts = [base] if base else []
    if text and "{d}" not in text:
        parts.append(text)
    elif text and until:
        parts.append(text.format(d=_dmy(until)))
    elif text and not sp.get("ob_optional"):
        note(f"50-grafa: majburiyat muddatini kiriting (rejim formasidagi «muddat» maydoni) — {band}",
             f"Графа 50: укажите срок обязательства (поле «срок» в форме режима) — {band}")
    txt = ". ".join(p.rstrip(". ") for p in parts if p)[:254]
    # ishonchnoma (P208T1): «Доверенность № … от … до …»
    if not resp.get("poa_text") and resp.get("poa_number"):
        pt = f"Доверенность № {resp['poa_number']}"
        if _dmy_iso(resp.get("poa_date")):
            pt += f" от {_dmy_iso(resp['poa_date'])}"
        if _dmy_iso(resp.get("poa_valid_until") or resp.get("poa_until")):
            pt += f" до {_dmy_iso(resp.get('poa_valid_until') or resp.get('poa_until'))}"
        resp["poa_text"] = pt[:100]
    if key == "ND40":
        resp.pop("until", None)                         # P218T1 bo'sh: to'liq BYD muddatini mijoz AIS'da «?» bilan qo'yadi
        resp.pop("full_decl_deadline", None)
    changed = bool(txt) and txt != resp.get("text")
    if txt:
        resp["text"] = txt
    if txt or resp:
        decl["responsible"] = resp
    if changed and (ob or fields.get("resp_person")):
        note(f"50-grafa yo'riqnoma bo'yicha yozildi ({band or b_uz})" + (f": muddat {_dmy(until)}" if until else ""),
             f"Графа 50 заполнена по Инструкции ({band or b_ru})" + (f": срок {_dmy(until)}" if until else ""))
    if txt and not resp.get("pinfl"):
        note("50-grafa: javobgar shaxsning JSHSHIRi yo'q — ishonchnoma yoki rekvizitlardan kiriting (5-bob, 25-band, 50-grafa)",
             "Графа 50: нет ПИНФЛ ответственного лица — укажите из доверенности или реквизитов (гл. 5, п. 25, графа 50)")
    # 37-grafa 3-qism: harakatlanish xususiyati kodi (НД — 036, AIS'dagi barcha НД)
    if sp.get("feat") and isinstance(decl.get("items"), list):
        for it in decl["items"]:
            if isinstance(it, dict):
                it["P17T2"] = sp["feat"]
    for uz, ru in sp.get("note") or ():
        note(uz, ru)
    return notes


# ---------------------------------------------------------------- tekshiruv (validator)
GET = {
    "2": lambda d: (d.get("exporter") or {}).get("name"),
    "8": lambda d: (d.get("consignee") or {}).get("name"),
    "9": lambda d: (d.get("financial") or {}).get("name"),
    "15": lambda d: d.get("dispatch_country"),
    "17": lambda d: d.get("dest_country"),
    "20": lambda d: (d.get("delivery") or {}).get("incoterm") or (d.get("delivery") or {}).get("code"),
    "29": lambda d: d.get("border_post"),
    "30": lambda d: d.get("inspection"),
    "40": lambda d: (d.get("previous_doc") or {}).get("number"),
    "49": lambda d: (d.get("warehouse") or {}).get("license"),
    "50": lambda d: (d.get("responsible") or {}).get("text"),
}
NAME = {"2": ("jo'natuvchi/eksportyor", "экспортёр/отправитель"), "8": ("qabul qiluvchi", "получатель"),
        "9": ("moliyaviy javobgar shaxs", "лицо, ответственное за фин. урегулирование"),
        "15": ("jo'natish mamlakati", "страна отправления"), "17": ("borish mamlakati", "страна назначения"),
        "20": ("yetkazib berish sharti", "условия поставки"), "29": ("chegara posti", "таможня на границе"),
        "30": ("tovar joylashgan joy", "местонахождение товаров"), "40": ("oldingi hujjat", "предшествующий документ"),
        "49": ("ombor (litsenziya)", "склад (лицензия)"), "50": ("ishonch bildiruvchi / majburiyat", "доверитель / обязательство")}


def check(decl):
    """[(daraja, grafa, "uz ‖ ru")] — yo'riqnoma bo'yicha majburiy grafa va hujjatlar."""
    out = []
    key = key_of(decl)
    if not key or decl.get("decl_kind") == "ПНД":
        return out
    sp = SPEC[key]
    fill = fill_set(key)
    b_uz, b_ru = band_of(key)
    try:
        from .aisdb import open_map
        om, _ = open_map(decl.get("regime"), decl.get("procedure"))
    except Exception:
        om = None
    om = om or {}
    must = {"2", "8", "17", "15", "20", "29", "30", "50"} & fill
    if sp.get("wh"):
        must.add("49")
    if sp.get("need40"):
        must.add("40")
    if key in ("IM40", "EK10") or (sp.get("resale") and (decl.get("_fields") or {}).get("resale")):
        must.add("9")
    if sp.get("ob_optional"):
        must.discard("50")
    for g in sorted(must, key=lambda x: int(re.sub(r"\D", "", x) or 0)):
        if om.get("Gr" + g) is False or (om.get("Gr" + g + "a") is False and om.get("Gr" + g + "b") is False):
            continue
        try:
            v = GET[g](decl)
        except Exception:
            v = None
        if not _has(v):
            lvl = "XATO" if g in ("2", "8", "17", "40", "49") and g in fill else "DIQQAT"
            out.append((lvl, g, f"{NAME[g][0]} to'ldirilmagan — 2773-son yo'riqnoma, {b_uz} ‖ "
                                f"{NAME[g][1]} не заполнено — Инструкция № 2773, {b_ru}"))
    r = R.regime(key) or {}
    codes = {str(d.get("code") or "") for d in decl.get("documents") or [] if isinstance(d, dict)}
    for d in r.get("docs") or []:
        if d.get("lvl") != "m":
            continue
        need = re.findall(r"\b(\d{3})\b", d.get("code") or "")
        if not need or any(c in codes for c in need) or key in ("IM40", "EK10"):
            continue                      # IM40/EK10 hujjatlari validate.py da tekshiriladi
        if set(need) & set(sp.get("docs_drop") or ()):
            continue
        out.append(("DIQQAT", "44", f"{d['code']} — {d['uz']} yo'q ({b_uz}) ‖ нет {d['code']} — {d['ru']} ({b_ru})"))
    if sp.get("docs_add") and "905" not in codes and "905" in (sp.get("docs_add") or {}).values():
        out.append(("DIQQAT", "44", f"905 — saqlash sababi kodi (001–008) yo'q ({b_uz}) ‖ "
                                    f"нет кода 905 — причины хранения (001–008) ({b_ru})"))
    return out
