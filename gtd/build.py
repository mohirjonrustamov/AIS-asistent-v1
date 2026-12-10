"""Semantik JSON -> AIS «Декларант» formatidagi YBD XML (GTD_eCopy_DefEdFormat).

Hisoblanadigan maydonlar (kurs bo'yicha qiymatlar, to'lovlar, 31-grafa matni,
DTS) shu yerda kod bilan hisoblanadi; foydalanuvchi faqat hujjatdagi faktlarni beradi.
"""
from __future__ import annotations

from datetime import date
import json
import re
from decimal import Decimal as D, ROUND_HALF_UP
from xml.sax.saxutils import escape

from . import refs

TWO = D("0.01")
# O'zbekiston bilan erkin savdo rejimidagi mamlakatlar (2011 y. СНГ ЗСТ shartnomasi va ikki tomonlama bitimlar)
FTA_ORIGIN = {"643", "112", "398", "417", "051", "498", "762", "804", "031", "268", "795"}
# rejim bobida (2773) ro'yxatda yo'q grafalar → XML teglari (rules2773.apply «_closed» ro'yxatini beradi)
CLOSED_TAGS = {"9": ("P31T1", "P32T1", "P33T1", "P34T1", "P222T1"), "11": ("P36T1", "P240T1"), "12": ("P37T1",),
               "15": ("P44T1",), "17": ("P46T1",), "20": ("P50T1", "P51T1", "P53T1", "P54T1", "P241T1"), "21": ("P56T1", "P55T1"),
               "24": ("P61T1", "P62T1"), "25": ("P63T1",), "30": ("P111T1", "P216T1", "P207T1", "P217T1"),
               "48": ("P75T1",), "49": ("P76T1", "P77T1"), "50": ("P78T1", "P208T1", "P218T1", "P242T1"),
               "C": ("P96T1", "P97T1", "P98T1", "P99T1", "P116T1", "P104T1")}
THREE = D("0.001")


def r2(x: D) -> D:
    return x.quantize(TWO, rounding=ROUND_HALF_UP)


def num(x) -> str:
    """AIS uslubidagi son: ortiqcha nollarsiz (57750, 82598531.4, 2.5)."""
    if x is None:
        return None
    d = D(str(x))
    s = format(d.normalize(), "f")
    return s


def dmy(iso: str) -> str:
    if not isinstance(iso, str) or iso.count("-") != 2:
        return iso or ""
    y, m, d = iso.split("-")
    return f"{d}.{m}.{y}"


class X:
    """Tartibli XML yozuvchi; None qiymatli teglar tashlab ketiladi."""

    def __init__(self):
        self.lines = ['<?xml version="1.0" encoding="utf-8"?>']

    def open(self, tag, depth, attrs=""):
        self.lines.append("  " * depth + f"<{tag}{attrs}>")

    def close(self, tag, depth):
        self.lines.append("  " * depth + f"</{tag}>")

    def leaf(self, tag, value, depth):
        if value is None or value == "":
            return
        self.lines.append("  " * depth + f"<{tag}>{escape(str(value))}</{tag}>")

    def text(self):
        # AIS fayli: BOM yo'q, Windows qator tugashi (CRLF), oxirida yangi qator yo'q
        return "\n".join(self.lines).replace("\r\n", "\n").replace("\n", "\r\n")


# ---------------------------------------------------------------- hisob-kitob

def cost_rate(decl, c) -> D:
    """Qo'shimcha xarajat valyutasining kursi (T34 P8T34)."""
    cur = c.get("currency", decl["currency"])
    if cur == decl["currency"]:
        return D(str(decl["rate"]))
    if cur == "840" and decl.get("rate_usd"):
        return D(str(decl["rate_usd"]))
    if cur == "978" and decl.get("rate_eur"):
        return D(str(decl["rate_eur"]))
    if str(cur) == "860":                       # so'm
        return D(1)
    other = (decl.get("rates") or {}).get(str(cur))
    if other:
        return D(str(other))
    raise ValueError(f"Transport xarajati valyutasi {cur} kursi topilmadi — xarajatni deklaratsiya valyutasida, dollar yoki "
                     f"so'mda kiriting ‖ Не найден курс валюты {cur} транспортных расходов — укажите расходы в валюте "
                     f"декларации, долларах или сумах")


def _numval(v, uz, ru, required=True):
    """Son qiymatni tekshiradi: "1 234,5" ham qabul qilinadi. Noto'g'ri bo'lsa — ikki tilli ValueError."""
    if v in (None, "") or isinstance(v, (list, dict, bool)):
        if required:
            raise ValueError(f"{uz} ko'rsatilmagan / Не указано: {ru}")
        return None
    t = re.sub(r"\s", "", str(v)).replace(",", ".")
    try:
        d = D(t)
        if not d.is_finite():
            raise ValueError
    except Exception:
        raise ValueError(f"{uz}: «{v}» son emas / {ru}: «{v}» — не число")
    return float(d) if "." in t or "e" in t.lower() else int(d)


ITEM_STR = ("P213T2", "P214T2", "P30T2", "P16T2", "P17T2", "P22T2", "P37T2", "brand", "qty_unit", "pkg_type", "origin", "dop_unit",
            "year", "extra_desc", "box31_line10", "mxik")


def sanitize(decl: dict) -> dict:
    """XML yasashdan oldin ma'lumot shaklini tekshiradi va tozalaydi (bo'sh/None maydonlar — standart qiymatga)."""
    items = decl.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError("Tovarlar ro'yxati bo'sh / Список товаров пуст")
    clean = []
    for i, it in enumerate(items):
        n = i + 1
        if not isinstance(it, dict):
            raise ValueError(f"{n}-tovar ma'lumoti buzilgan / Данные товара {n} повреждены")
        it["no"] = n
        if not isinstance(it.get("description"), str) or not it["description"].strip():
            raise ValueError(f"{n}-tovar tavsifi (31-grafa) bo'sh / Пустое описание товара {n} (графа 31)")
        it["gross"] = _numval(it.get("gross"), f"{n}-tovar brutto", f"брутто товара {n}")
        it["net"] = _numval(it.get("net"), f"{n}-tovar netto", f"нетто товара {n}")
        it["invoice_value"] = _numval(it.get("invoice_value"), f"{n}-tovar fakturaviy qiymati", f"фактурная стоимость товара {n}")
        for k, uz, ru in (("customs_value", "bojxona qiymati", "таможенная стоимость"), ("stat_value", "statistik qiymat", "статистическая стоимость"),
                          ("duty_rate", "boj stavkasi", "ставка пошлины"), ("vat_rate", "QQS stavkasi", "ставка НДС"),
                          ("excise_rate", "aksiz", "акциз"), ("qty", "miqdori", "количество"), ("duty_rate_21", "qo'shimcha boj", "доп. пошлина")):
            if k in it:
                v = _numval(it.get(k), f"{n}-tovar {uz}", f"{ru} товара {n}", required=False)
                if v is None and k in ("customs_value", "stat_value", "vat_rate", "qty", "excise_rate", "duty_rate_21"):
                    it.pop(k)
                else:
                    it[k] = v
        for k in ("places", "pkg_count"):
            if k in it:
                v = _numval(it.get(k), k, k, required=False)
                if v is None:
                    it.pop(k)
                else:
                    it[k] = int(v)
        for k in ITEM_STR:
            if k in it and not isinstance(it[k], str):
                if it[k] is None or isinstance(it[k], (list, dict)):
                    it.pop(k)
                else:
                    it[k] = str(it[k])
        if not isinstance(it.get("hs"), str):
            it["hs"] = str(it["hs"]) if isinstance(it.get("hs"), int) else ""
        if not re.fullmatch(r"\d{10}", re.sub(r"\s", "", it["hs"])):
            raise ValueError(f"{n}-tovar TN VED kodi 10 raqam bo'lishi kerak («{it['hs']}») / "
                             f"Код ТН ВЭД товара {n} должен состоять из 10 цифр («{it['hs']}»)")
        it["hs"] = re.sub(r"\s", "", it["hs"])
        if it.get("dop_unit") and not it.get("qty"):
            raise ValueError(f"{n}-tovar miqdori (41-grafa, qo'shimcha o'lchov birligi bo'yicha) ko'rsatilmagan / "
                             f"Не указано количество товара {n} (графа 41, доп. единица измерения)")
        if not isinstance(it.get("goods_info"), dict):
            it.pop("goods_info", None)
        if it.get("container") is not None and not (isinstance(it["container"], dict) and it["container"].get("number")):
            it.pop("container")
        clean.append(it)
    decl["items"] = clean
    def _abbr(code):
        try:
            import os as _os
            if not hasattr(sanitize, "_ab"):
                pth = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "app", "kb2773", "docs44.json")
                sanitize._ab = {str(x.get("n")): (x.get("code_ru") or "") for x in json.load(open(pth, encoding="utf-8"))}
            return sanitize._ab.get(code, "")
        except Exception:
            return ""

    def _docs(lst):
        out = []
        for d in lst if isinstance(lst, list) else []:
            if isinstance(d, dict) and d.get("code") not in (None, "") and not isinstance(d.get("code"), (list, dict)):
                d["code"] = str(d["code"]).strip()
                if not d.get("abbr") and d["code"] not in refs.DOC_ABBR:
                    d["abbr"] = _abbr(d["code"]) or None
                for k in ("number", "abbr", "date", "note"):
                    if k in d and d[k] is not None and not isinstance(d[k], str):
                        d[k] = str(d[k]) if not isinstance(d[k], (list, dict)) else None
                out.append(d)
        return out
    decl["documents"] = _docs(decl.get("documents"))
    for it in clean:
        if "documents" in it:
            it["documents"] = _docs(it.get("documents"))
    inv = decl.get("invoice")
    inv = inv if isinstance(inv, list) else ([inv] if isinstance(inv, dict) else [])
    decl["invoice"] = [{"number": str(i.get("number")), "date": i.get("date") if isinstance(i.get("date"), str) and i.get("date") else None}
                       for i in inv if isinstance(i, dict) and i.get("number") not in (None, "", [], {})]
    if decl.get("contract") is not None and not isinstance(decl["contract"], dict):
        decl["contract"] = {}
    tr = decl.get("transport") if isinstance(decl.get("transport"), dict) else {}
    for k in ("departure", "border"):
        if not isinstance(tr.get(k), dict):
            tr[k] = {}
    decl["transport"] = tr
    STR_AS = {"inspection": "address", "exporter": "name", "consignee": "name", "financial": "name", "responsible": "text"}
    for k in ("previous_doc", "warehouse"):
        if decl.get(k) is not None and not isinstance(decl[k], dict):
            decl[k] = None
    pv = decl.get("previous_doc")
    if isinstance(pv, dict):                     # 40-grafa: raqamsiz — yo'q deb olinadi; raqam bor, post/sana yo'q — xato
        if not pv.get("number"):
            decl["previous_doc"] = None
        elif not pv.get("post") or not pv.get("date"):
            raise ValueError("40-grafa: oldingi hujjatning posti va sanasi kerak (POST/KK.OO.YYYY/RAQAM) / "
                             "Графа 40: нужны пост и дата предшествующего документа (ПОСТ/ДД.ММ.ГГГГ/НОМЕР)")
    for k in ("regime", "procedure", "date", "number", "post", "decl_kind"):
        if decl.get(k) is not None and not isinstance(decl[k], str):
            decl[k] = None if isinstance(decl[k], (list, dict)) else str(decl[k])
    if decl.get("date") and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", decl["date"]):
        raise ValueError(f"Sana noto'g'ri: «{decl['date']}» (YYYY-MM-DD) / Неверная дата: «{decl['date']}»")
    for k in ("delivery", "exporter", "consignee", "financial", "broker", "declarant", "bank", "payment_doc", "contract",
              "inspection", "responsible", "previous_doc", "warehouse"):
        if decl.get(k) is not None and not isinstance(decl[k], dict):
            v = decl[k]                      # AI ba'zan blok o'rniga oddiy matn qaytaradi: «Таможенный пост Арк Булак…»
            decl[k] = {STR_AS[k]: v.strip()} if isinstance(v, str) and v.strip() and k in STR_AS else {}
        for kk, vv in list((decl.get(k) or {}).items()):     # oddiy maydonlarda ro'yxat/obyekt bo'lmasligi kerak
            if isinstance(vv, (list, dict)):
                decl[k][kk] = None
            elif isinstance(vv, (int, float)) and not isinstance(vv, bool):
                decl[k][kk] = str(vv)
    for kk, vv in list(tr.items()):
        if kk not in ("departure", "border") and isinstance(vv, (list, dict)):
            tr[kk] = None
    for side in ("departure", "border"):
        for kk, vv in list(tr[side].items()):
            if isinstance(vv, (list, dict)):
                tr[side][kk] = None
    for k in ("currency", "trade_country", "dispatch_country", "dest_country", "border_post", "post", "regime", "procedure"):
        if isinstance(decl.get(k), (list, dict)):
            decl[k] = None
    tc = decl.get("transport_costs")
    decl["transport_costs"] = [c for c in tc if isinstance(c, dict)] if isinstance(tc, list) else []
    for k in ("rate", "rate_usd", "rate_eur"):
        if decl.get(k) in ("", [], {}):
            decl[k] = None
        elif decl.get(k) is not None:
            decl[k] = _numval(decl[k], "kurs", "курс")
    # majburiy umumiy maydonlar: KeyError o'rniga tushunarli xabar
    if not re.fullmatch(r"\d{3}", str(decl.get("currency") or "")):      # 22-grafa: tovarlar valyutasi bitta bo'lsa — o'sha
        _ic = {str(it.get("currency")) for it in decl.get("items") or [] if isinstance(it, dict) and it.get("currency")}
        if len(_ic) == 1 and re.fullmatch(r"\d{3}", next(iter(_ic))):
            decl["currency"] = next(iter(_ic))
    if not re.fullmatch(r"\d{3}", str(decl.get("currency") or "")):
        raise ValueError("22-grafa: invoys valyutasi ko'rsatilmagan (masalan 840, 643) — «Qiymatlar manbasi»da kiriting / "
                         "Графа 22: не указана валюта счёта (например 840, 643) — укажите в «Источник значений»")
    if not re.fullmatch(r"\d{5}", str(decl.get("post") or "").strip()):
        raise ValueError("7-grafa: bojxona posti kodi (5 raqam) ko'rsatilmagan — «Qiymatlar manbasi»da kiriting / "
                         "Графа 7: не указан код таможенного поста (5 цифр) — укажите в «Источник значений»")
    decl["post"] = str(decl["post"]).strip()
    if not decl.get("number"):
        raise ValueError("BYD raqami ko'rsatilmagan / Не указан номер ГТД")
    if not decl.get("rate_usd"):
        if str(decl.get("currency")) == "840" and decl.get("rate"):
            decl["rate_usd"] = decl["rate"]
        else:
            raise ValueError("Dollar kursi ko'rsatilmagan / Не указан курс доллара")
    return decl


def compute(decl: dict) -> dict:
    """To'lovlar, qiymatlar va jamilarni hisoblaydi. Natija: decl ning hisoblangan nusxasi."""
    sanitize(decl)
    decl["rate"] = decl.get("rate") or decl.get("rate_usd")
    if not decl["rate"] or not str(decl["rate"]).replace(".", "", 1).replace(",", "", 1).strip().isdigit():
        raise ValueError("Valyuta kursi (23-grafa) ko'rsatilmagan / Не указан курс валюты (графа 23)")
    if not decl.get("date"):
        raise ValueError("Deklaratsiya sanasi ko'rsatilmagan / Не указана дата декларации")
    decl["rate"] = str(decl["rate"]).replace(",", ".").strip()
    rate = D(str(decl["rate"]))
    usd_rate = D(str(decl.get("rate_usd", decl["rate"])))
    dt = date.fromisoformat(decl["date"])
    items = decl["items"]
    costs = decl.get("transport_costs") or []

    # so'mda to'langan xarajat (masalan mahalliy transport) -> valyutaga o'giriladi
    for c in costs:
        if c.get("amount") is None:
            c["amount"] = float(r2(D(str(c["sum_uzs"])) / cost_rate(decl, c)))

    for it in items:
        inv = D(str(it["invoice_value"]))
        mine = [c for c in costs if c.get("item") == it["no"]]
        if all(c.get("currency", decl["currency"]) == decl["currency"] for c in mine):
            add = sum((D(str(c["amount"])) for c in mine), D(0))
            calc_cv = r2(inv + add)
        else:   # xarajat boshqa valyutada (masalan invoys EUR, transport USD) — so'm orqali
            add_sum = sum((D(str(c["sum_uzs"])) if c.get("sum_uzs") is not None
                           else r2(D(str(c["amount"])) * cost_rate(decl, c)) for c in mine), D(0))
            calc_cv = r2((r2(inv * rate) + add_sum) / rate)
        cv_cur = D(str(it["customs_value"])) if it.get("customs_value") is not None else calc_cv
        it["_cv_cur"] = cv_cur
        it["_cv_sum"] = r2(cv_cur * rate)
        it["_inv_sum"] = r2(inv * rate)

    # 46-grafa: statistik qiymat (ming USD). D-shartlarda (DAP, DDP...) chegara postidan
    # rasmiylashtirish postigacha bo'lgan ichki yo'lkira ayiriladi; tovarlarga qiymatga mutanosib bo'linadi.
    total_cv_cur = sum((it["_cv_cur"] for it in items), D(0))
    inland = D(0)
    _inc = str((decl.get("delivery") or {}).get("incoterm") or "").upper()
    # 46-grafa «CIP (CIF) — O'zbekiston chegarasi» narxida: D-shartlar va O'zbekiston ichidagi joygacha CPT/CIP — ichki yo'lkira ayiriladi
    if _inc.startswith("D") or (_inc in ("CPT", "CIP") and not decl.get("_place_is_border")):
        if decl.get("inland_transport_usd") is None:
            decl["_inland_default_used"] = True
        inland = D(str(decl.get("inland_transport_usd", refs.INLAND_DEFAULT_USD)))
    decl["_inland"] = inland
    for it in items:
        if it.get("stat_value") is not None:
            it["_stat"] = D(str(it["stat_value"]))
        else:
            cv_usd = it["_cv_cur"] * rate / usd_rate
            share = inland * it["_cv_cur"] / total_cv_cur if total_cv_cur else D(0)
            it["_stat"] = ((cv_usd - share) / 1000).quantize(THREE, rounding=ROUND_HALF_UP)

    # boj stavkasi: kiritilgan bo'lsa o'sha, aks holda tarif.json (o'z tarixingizdan) jadvalidan
    tarif = refs.load_tarif()
    _rg, _pr = (decl.get("regime") or "").upper(), str(decl.get("procedure") or "")
    # boj/QQS hisoblanmaydi: vaqtincha saqlash, bojxona ombori, erkin zona/ombor, boj olinmaydigan savdo, voz kechish,
    # yo'q qilish (Kodeks 83–131-moddalar), barcha eksport va tranzit
    duty_free_regime = (_rg in ("ИМ", "IM") and _pr in ("70", "71", "72", "73", "74", "75", "76")) \
        or _rg in ("ЭК", "EK", "ТР", "TR") or bool(decl.get("no_payments"))
    _has701 = any(str((d or {}).get("code") or "") == "701" for d in (decl.get("documents") or []) if isinstance(d, dict)) \
        or any(str((d or {}).get("code") or "") == "701" for it in items for d in (it.get("documents") or []) if isinstance(d, dict))
    for it in items:
        if it.get("duty_rate") is None and not duty_free_regime:
            if it["hs"] in tarif:
                it["duty_rate"] = tarif[it["hs"]]["rate"]
                it["_duty_src"] = f"tarif.json ({tarif[it['hs']].get('source', '')})"
            elif str(it.get("origin") or "") in FTA_ORIGIN and _has701:
                it["duty_rate"] = 0                     # erkin savdo hududi (СНГ ЗСТ / ikki tomonlama), 701 СТ-1 bilan
                it["_duty_src"] = "erkin savdo (ЗСТ), kelib chiqish sertifikati 701"
            else:
                it["_duty_missing"] = True

    # yig'im asosi = jami bojxona qiymati (valyutada) × kurs (tovarlar so'mlari yig'indisi emas)
    total_cv_sum = r2(sum((it["_cv_cur"] for it in items), D(0)) * rate)
    total_cv_usd = sum((it["_cv_cur"] for it in items), D(0)) * rate / usd_rate
    brv = D(str(decl["brv"])) if decl.get("brv") else refs.brv_on(dt)
    mult = refs.fee_multiplier(total_cv_usd)

    # rejim bo'yicha to'lovlar (AIS bazasidagi qabul qilingan deklaratsiyalar bo'yicha tekshirilgan):
    #   ИМ 70 (vaqtincha saqlash) — to'lov yo'q; ИМ 74 (bojxona ombori), ЭК — faqat yig'im; qolganlari — to'liq
    rg, proc = (decl.get("regime") or "").upper(), str(decl.get("procedure") or "")
    no_pay = (rg in ("ИМ", "IM") and proc == "70") or bool(decl.get("no_payments"))   # 47-grafa yo'q (ИМ 75 ...)
    fee_only = (rg in ("ИМ", "IM") and proc in ("71", "72", "73", "74", "76")) or rg in ("ЭК", "EK", "ТР", "TR")
    for idx, it in enumerate(items):
        pays = []
        if no_pay:
            it["_payments"] = pays
            continue
        if idx == 0:
            pays.append({"type": "10", "base": total_cv_sum, "brv": brv, "pct": D(0),
                         "mult": mult, "cur": "860", "sum": r2(brv * mult), "sp": "2"})
        for f in it.get("extra_fees") or []:           # 79 utilizatsiya yig'imi, 12 va h.k. — BHM × koeffitsiyent
            m = D(str(f.get("mult", 0)))
            pays.append({"type": str(f["type"]), "base": brv, "brv": brv, "pct": D(0), "mult": m, "cur": "860",
                         "sum": r2(brv * m), "sp": "2"})
        if fee_only:
            it["_payments"] = pays
            continue
        duty = D(0)
        rate_pct = D(str(it.get("duty_rate", 0) or 0))
        duty_type = "20"
        dmin = it.get("duty_min")                       # «20%, но не менее 0,7 долл.США за кг»
        if rate_pct > 0 or dmin:
            duty = r2(it["_cv_sum"] * rate_pct / 100)
            p = {"type": duty_type, "base": it["_cv_sum"], "brv": D(0), "pct": rate_pct,
                 "mult": D(0), "sum": duty, "sp": "1"}
            if dmin:
                per = D(str(it.get("net") if dmin.get("per", "kg") == "kg" else it.get("qty") or 0))
                cur = str(dmin.get("cur", "840"))
                crate = usd_rate if cur == "840" else D(str(decl.get("rate_eur") or rate)) if cur == "978" else rate
                spec = r2(D(str(dmin["amount"])) * per * crate)
                p["mult"], p["cur"] = D(str(dmin["amount"])), cur
                if spec > duty:
                    duty, p["sum"], p["sp"] = spec, spec, "2"
            pays.append(p)
        # 21 — kelib chiqishi tasdiqlanmagan (34-grafa «000») tovarga qo'shimcha boj; stavkasi alohida
        # (AIS bazasida: 15%+10%, 0%+5%, 10%+10% ...), shuning uchun «duty_rate_21» kiritiladi
        r21 = D(str(it.get("duty_rate_21", 0) or 0))
        if r21 > 0:
            d21 = r2(it["_cv_sum"] * r21 / 100)
            pays.append({"type": "21", "base": it["_cv_sum"], "brv": D(0), "pct": r21, "mult": D(0),
                         "sum": d21, "sp": "1"})
            duty += d21
        excise = D(str(it.get("excise_sum", 0) or 0))
        ex_pct = D(str(it.get("excise_rate", 0) or 0))
        if ex_pct > 0:
            excise = r2(it["_cv_sum"] * ex_pct / 100)
            pays.append({"type": "27", "base": it["_cv_sum"], "brv": D(0), "pct": ex_pct, "mult": D(0),
                         "cur": "860", "sum": excise, "sp": "1"})
        vat_pct = D(str(it.get("vat_rate", 12)))
        if vat_pct > 0:
            base = it["_cv_sum"] + duty + excise
            pays.append({"type": "29", "base": base, "brv": D(0), "pct": vat_pct,
                         "mult": D(0), "sum": r2(base * vat_pct / 100), "sp": "1"})
        it["_payments"] = pays

    decl["_total_inv"] = sum((D(str(it["invoice_value"])) for it in items), D(0))
    decl["_total_cv"] = sum((it["_cv_cur"] for it in items), D(0))
    decl["_fee_mult"] = mult
    # QQS kechiktirilgan (ОП): muddat — YBD sanasi + 59 kun (UzAuto namunalarida shunday), yoki qo'lda
    if decl.get("vat_deferred"):
        from datetime import timedelta
        decl["_vat_until"] = decl.get("vat_until") or (dt + timedelta(days=59)).isoformat()
    decl["_brv"] = brv
    return decl


BOX31_LIMIT = 499  # AIS P4T2: qator ko'chishi (CRLF) 2 belgi hisoblanadi, matn 499 belgida kesiladi


def _is_import(decl):
    return str((decl or {}).get("regime") or "ИМ").upper() not in ("ЭК", "EK", "ТР", "TR")


def box31(decl, it) -> str:
    """31-grafa matni (P4T2), AIS qanday yig'sa shunday.

    AIS to'liq matnni yig'adi, so'ng uni CRLF bilan 499 belgida kesadi (qator o'rtasida ham).
    Kesilgan bo'lsa, it["_warnings"] ga nima yo'qolgani yoziladi.
    """
    warns = it.setdefault("_warnings", [])
    text = "1. " + it["description"]
    tail = []
    _kg = str(it.get("qty_unit") or "").strip().lower() in ("кг", "kg", "166")
    if it.get("qty") and not (_kg and it.get("net") and abs(float(it["qty"]) - float(it["net"])) < 0.001
                              and it.get("show_weight", True)):
        tail.append(f"кол. {num(it['qty'])} {it.get('qty_unit', 'шт')}")   # кг'dagi soni nettoga teng bo'lsa — takror, yozilmaydi
    if it.get("show_weight", True):
        tail.append(f"вес: {num(it['net']).replace('.', ',')} кг")   # AIS 31-grafada vergul bilan
    if tail:
        text += " - " + ", ".join(tail)
    lines = [text]
    places = int(it.get("places", 0))
    if places > 0:
        pk = f"мест {places}"
        if it.get("pkg_type"):
            pk += ", " + (f"{it['pkg_count']} " if it.get("pkg_count") else "") + it["pkg_type"]
        lines.append("2. " + pk)
    elif it.get("pkg_type"):
        lines.append("2. " + it["pkg_type"])
    if it.get("container"):
        c = it["container"]
        lines.append("3. " + c["number"] + (f"/{c['part']}" if c.get("part") else ""))
    if _is_import(decl):          # 8–11-bandlar faqat olib kirishda (5-bob 25-band; AIS eksport/tranzitda ularni tozalaydi)
        lines.append("8. " + it.get("P213T2", "000"))
        if it.get("P214T2"):
            lines.append("9. " + it["P214T2"])
        if it.get("box31_line10") is not None:
            lines.append("10. " + it["box31_line10"])
        elif it.get("year") or it.get("extra_desc"):
            lines.append(f"10. {it.get('year', '')}/{it.get('extra_desc', '')}")
        lines.append("11. " + it.get("P30T2", "01"))
    if places > 0:
        lines.append(f"Общее кол. мест: {places}")
    # AIS'ga IMPORT qilinganda qator ko'chishi 2 belgi sanaladi (CRLF), AIS ichida yig'ilganda esa 1 belgi.
    # Biz import qilamiz — shuning uchun qat'iyroq CRLF qoidasi; AIS'ning o'zi yasagan namunalar uchun box31_lf.
    sep = "\n" if it.get("box31_lf") else "\r\n"
    full = sep.join(lines)
    over = len(full) - BOX31_LIMIT
    if over > 0 and len(lines) > 1:
        # Oxiri (joylar soni, 8–11-bandlar) kesilmasin: ortiqchani 1-qatordagi tavsifdan so'z chegarasida olib tashlaymiz
        head, sfx = lines[0], ""
        if tail:
            sfx = " - " + ", ".join(tail)
            head = head[:len(head) - len(sfx)]
        keep = len(head) - over - 1
        if keep > 40:
            cut_at = head.rfind(" ", 0, keep)
            cut_at = cut_at if cut_at > 40 else keep
            lost = head[cut_at:].strip()
            lines[0] = head[:cut_at].rstrip(" ,;") + sfx
            warns.append(f"31-grafa {len(full)} belgi (AIS chegarasi {BOX31_LIMIT}) — oxirgi qatorlar saqlanishi uchun "
                         f"tavsif qisqartirildi, olib tashlangan qism: «{lost}». Tavsifni o'zingiz qisqartirib tekshiring")
            full = sep.join(lines)
    if len(full) > BOX31_LIMIT:
        cut = full[:BOX31_LIMIT]
        lost = full[BOX31_LIMIT:].replace(sep, " | ")
        warns.append(f"31-grafa {len(full)} belgi (AIS hisobida, chegara {BOX31_LIMIT}) — "
                     f"oxiri kesiladi: «{lost}». Tavsifni {len(full) - BOX31_LIMIT} belgiga qisqartiring")
        full = cut
    return full.replace(sep, "\n")


def t7_text(it) -> str:
    s = it["description"]
    if it.get("qty") and not it.get("dop_unit"):   # qo'shimcha o'lchov birligi bo'lsa son P7T7 ga yoziladi
        s += f" - {num(it['qty'])} {it.get('qty_unit', 'шт')}"
    return s


# ---------------------------------------------------------------- XML

def build_xml(decl: dict) -> str:
    decl = compute(decl)
    x = X()
    x.open("GTD_eCopy_DefEdFormat", 0, ' xmlns="" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"')
    x.open("T1", 1)
    # AIS Deklarant (Library.dll, CreateGr2/Gr8/Gr9/Gr50) XML'ga yozishda shu uzunlikda kesadi; qolganlari cheklanmagan
    LIMIT = {"P6T1": 100, "P7T1": 100, "P8T1": 100, "P201T1": 100, "P213T1": 100, "P22T1": 100, "P23T1": 100,
             "P24T1": 100, "P31T1": 100, "P32T1": 100, "P33T1": 100, "P78T1": 254, "P79T1": 254, "P208T1": 100,
             "P243T1": 13, "P244T1": 13,
             "P84T1": 40, "P209T1": 60, "P210T1": 60, "P87T1": 20, "P211T1": 20, "P212T1": 60}   # 54-grafa (CreateGr54)

    _closed_tags = {t for g in (decl.get("_closed") or []) for t in CLOSED_TAGS.get(str(g), ())}

    def L(t, v):
        if t in _closed_tags:                      # rejim bobi bo'yicha to'ldirilmaydigan grafa
            v = None
        n = LIMIT.get(t)
        if n and isinstance(v, str) and len(v) > n:
            decl.setdefault("_warnings", []).append(f"{t}: {len(v)} belgi, {n} da kesildi: «…{v[n:]}»")
            v = v[:n]
        x.leaf(t, v, 2)
    n_items = len(decl["items"])
    G = lambda k: decl.get(k) or {}
    exp, cons, fin = G("exporter"), G("consignee"), G("financial")
    br, tr, dl = G("broker"), G("transport"), G("delivery")
    tr.setdefault("departure", {})
    tr.setdefault("border", {})
    bank, insp = G("bank"), G("inspection")
    resp, dec, pdoc = G("responsible"), G("declarant"), G("payment_doc")
    _idn = re.sub(r"\D", "", str(pdoc.get("idn") or "")) if isinstance(pdoc, dict) else ""
    if len(_idn) == 27:                         # to'liq IDN berilgan — C-grafa qismlariga bo'lamiz (9+9+2+2+5)
        pdoc = dict(pdoc)
        for k, v in (("bank_inn", _idn[:9]), ("payer_inn", _idn[9:18]), ("P97T1", _idn[18:20]),
                     ("P98T1", _idn[20:22]), ("number", _idn[22:])):
            pdoc[k] = v

    L("P2T1", decl.get("blank", "ED"))
    L("P3T1", decl.get("regime", "ИМ"))
    L("P4T1", decl.get("procedure", "40"))
    L("P5T1", decl.get("decl_kind"))
    L("P201T1", exp.get("on_behalf"))
    L("P6T1", exp.get("name"))
    L("P7T1", exp.get("address"))
    L("P8T1", exp.get("address2"))
    L("P9T1", exp.get("okpo"))                       # 2-grafa rekvizitlari (eksportda — bizning kompaniya)
    L("P10T1", exp.get("inn"))
    L("P220T1", exp.get("soato"))
    L("P243T1", exp.get("phone"))
    L("P15T1", 1 + -(-(n_items - 1) // 3))          # 3-grafa: varaqlar soni
    L("P17T1", n_items)                              # 5-grafa
    L("P19T1", decl["post"])
    L("P20T1", decl["date"])
    L("P21T1", decl.get("reg_number"))
    L("P22T1", cons.get("name"))
    L("P23T1", cons.get("address"))
    L("P24T1", cons.get("address2"))
    L("P26T1", cons.get("okpo"))
    L("P27T1", cons.get("inn"))
    L("P221T1", cons.get("soato"))
    L("P244T1", cons.get("phone"))
    L("P31T1", fin.get("name"))
    L("P32T1", fin.get("address"))
    L("P33T1", fin.get("okpo"))
    L("P34T1", fin.get("inn"))
    L("P222T1", fin.get("soato"))
    L("P36T1", decl.get("trade_country"))
    L("P240T1", decl.get("P240T1", "2"))
    L("P37T1", num(decl["_total_cv"]))
    L("P38T1", num(decl.get("rate_usd") or decl["rate"]))   # 12-grafa yonida doim USD kursi
    L("P39T1", br.get("name"))
    L("P40T1", br.get("address"))
    L("P41T1", br.get("inn"))
    L("P44T1", decl.get("dispatch_country"))
    L("P46T1", decl.get("dest_country"))            # 17-grafa: borish mamlakati (eksport, tranzit)
    L("P47T1", decl.get("P47T1", "1"))
    L("P48T1", tr["departure"].get("country"))
    L("P49T1", decl.get("container", "0"))
    _dc = str(dl.get("code") or "")                # 20-grafa 1-qism — RAQAMLI kod (CPT → 07), 2-qism — harfli
    L("P50T1", _dc if re.fullmatch(r"\d{2}", _dc) else refs.INCOTERM_CODE.get(str(dl.get("incoterm") or "").upper()) or (_dc or None))
    L("P51T1", dl.get("incoterm"))
    L("P53T1", dl.get("P53T1"))
    L("P54T1", dl.get("place"))
    L("P241T1", dl.get("P241T1"))
    L("P55T1", decl.get("P55T1", "1"))
    L("P56T1", tr["border"].get("country"))
    L("P57T1", decl.get("currency"))
    L("P58T1", num(decl["_total_inv"]))
    L("P59T1", num(decl["rate"]))
    L("P60T1", decl.get("P60T1", "1"))
    L("P61T1", decl.get("P61T1", "01"))
    _p62 = decl.get("P62T1", decl.get("currency"))   # 24-grafa o'ng qismi — hisob-kitob VALYUTASI kodi
    L("P62T1", _p62 if _p62 is None or re.fullmatch(r"\d{3}", str(_p62)) else decl.get("currency"))
    L("P63T1", tr.get("border_mode"))
    L("P64T1", tr.get("inland_mode"))
    L("P67T1", bank.get("holder_inn") or (cons.get("inn") if bank.get("name") else None))
    L("P206T1", bank.get("bank_inn"))
    L("P68T1", bank.get("name"))
    L("P74T1", decl.get("border_post"))
    # 30-grafa (5-bob 25-band): litsenziya bo'lsa — faqat raqam va sana; manzil faqat litsenziyasiz joy uchun
    L("P111T1", None if insp.get("license") else insp.get("address"))
    L("P216T1", insp.get("license"))
    L("P207T1", insp.get("soato"))
    L("P217T1", insp.get("license_date"))
    L("P75T1", decl.get("P75T1") or decl.get("_vat_until"))
    wh = decl.get("warehouse") or {}               # 49-grafa: ombor (ИМ-74 dan chiqarilganda)
    L("P76T1", wh.get("license"))
    L("P77T1", wh.get("license_date"))
    L("P78T1", resp.get("text"))
    L("P208T1", resp.get("poa_text"))
    L("P218T1", resp.get("until"))                 # 50-grafa majburiyat sanasi (НД: to'liq BYD muddati)
    L("P242T1", resp.get("pinfl"))
    L("P84T1", dec.get("place"))
    L("P209T1", dec.get("name"))
    L("P85T1", decl["date"])
    L("P86T1", dec.get("pinfl"))
    L("P210T1", decl["number"])
    L("P87T1", dec.get("phone"))
    L("P211T1", dec.get("email"))
    L("P212T1", dec.get("contract"))
    L("P96T1", pdoc.get("payer_inn"))
    L("P97T1", pdoc.get("P97T1"))
    L("P98T1", pdoc.get("P98T1"))
    L("P99T1", pdoc.get("number"))
    # C-grafa sanasi = yuk chegarani kesib o'tgan sana (tranzit ro'yxatidan)
    L("P104T1", (decl.get("previous_doc") or {}).get("crossed") or pdoc.get("date"))
    L("P116T1", pdoc.get("bank_inn"))
    L("P108T1", num(decl["rate_eur"]) if decl.get("rate_eur") else None)
    L("P115T1", decl.get("P115T1", "0"))

    docs = sorted(decl["documents"], key=lambda d: str(d.get("code")))
    for it in decl["items"]:
        x.open("T2", 2)
        I = lambda t, v: x.leaf(t, v, 3)
        # P3T2 — varaq raqami: 1-tovar asosiy varaqda, qolganlari qo'shimcha varaqlarda 3 tadan
        I("P3T2", 1 if it["no"] == 1 else 2 + (it["no"] - 2) // 3)
        I("P4T2", box31(decl, it))
        I("P200T2", it.get("brand", "БЕЗ БРЕНДА"))
        I("P5T2", it.get("owner_inn") or cons.get("inn") or exp.get("inn"))
        if it.get("dop_unit"):                      # 41-grafa: qo'shimcha o'lchov birligi (796 = dona)
            I("P6T2", num(it.get("qty")))
        I("P7T2", it.get("places", 0))
        I("P8T2", it["no"])
        I("P9T2", it["hs"])
        I("P204T2", it.get("owner_soato") or cons.get("soato") or exp.get("soato"))
        I("P206T2", it.get("pkg_count"))
        I("P207T2", it.get("pkg_type"))
        _imp = _is_import(decl)
        I("P213T2", it.get("P213T2", "000") if _imp else None)
        I("P214T2", it.get("P214T2") if _imp else None)
        I("P215T2", it.get("year") if _imp else None)
        I("P216T2", it.get("extra_desc") if _imp else None)
        I("P10T2", it.get("origin"))
        I("P11T2", num(it["gross"]))
        # 37-grafa 2-qism: oldingi rejim (tranzitdan — 00, ombordan ИМ-74 — 74)
        I("P16T2", it.get("P16T2") or (decl.get("previous_doc") or {}).get("regime") or "00")
        I("P17T2", it.get("P17T2", "000"))
        I("P18T2", num(it["net"]))
        I("P20T2", it.get("dop_unit"))
        I("P21T2", num(it["invoice_value"]))
        I("P22T2", it.get("P22T2", "1"))
        I("P23T2", None if "45" in (decl.get("_closed") or []) else num(it["_cv_cur"]))
        I("P24T2", num(it["_stat"]))
        I("P30T2", it.get("P30T2", "01") if _imp else None)
        I("P37T2", it.get("P37T2", "0"))
        for p in it["_payments"]:
            x.open("T4", 3)
            P = lambda t, v: x.leaf(t, v, 4)
            P("P3T4", p["type"])
            P("P4T4", num(p["base"]))
            P("P5T4", num(p["brv"]))
            P("P6T4", num(p["pct"]))
            P("P7T4", num(p["mult"]))
            P("P8T4", p.get("cur") if decl.get("fee_P8T4", True) else None)
            P("P9T4", num(p["sum"]))
            # imtiyoz bilan ozod qilingan to'lov: «ОО» (VMQ-352 kabi; boj qatori umuman yozilmaydi)
            P("P10T4", "ОО" if p["type"] in (it.get("exempt") or [])
              else "ОП" if p["type"] == "29" and decl.get("vat_deferred")
              else decl["pay_method"] if decl.get("pay_method") == "УН" and p["type"] in ("20", "21", "27", "29")
              else "БН" if decl.get("pay_method") == "УН" else decl.get("pay_method", "БН"))
            P("P11T4", p["sp"])
            x.close("T4", 3)
        x.open("T7", 3)
        x.leaf("P4T7", 1, 4)
        x.leaf("P5T7", t7_text(it), 4)
        x.leaf("P6T7", num(it["net"]), 4)
        x.leaf("P7T7", num(it["qty"]) if it.get("dop_unit") else None, 4)
        x.leaf("P8T7", it.get("pkg_count"), 4)
        x.leaf("P9T7", it.get("pkg_type"), 4)
        cont = it.get("container")
        if cont:
            x.leaf("P10T7", None if cont.get("no_p10") else "1", 4)
            x.leaf("P11T7", cont["number"], 4)
        x.close("T7", 3)
        prev = decl.get("previous_doc")
        if prev:
            x.open("T8", 3)
            x.leaf("P4T8", it.get("prev_item", it["no"]), 4)   # oldingi hujjatdagi tovar raqami
            x.leaf("P5T8", it["hs"], 4)
            x.leaf("P6T8", prev["post"], 4)
            x.leaf("P7T8", prev["date"], 4)
            x.leaf("P8T8", prev["number"], 4)
            if it.get("dop_unit") and decl.get("t8_qty", True):
                x.leaf("P9T8", num(it["qty"]), 4)
                x.leaf("P10T8", it["dop_unit"], 4)
            x.leaf("P11T8", num(it["gross"]), 4)
            x.leaf("P12T8", num(it["net"]), 4)
            x.leaf("P200T8", prev.get("kind", "ТД"), 4)
            x.close("T8", 3)
        # tovarga xos hujjatlar (masalan har bir tovarning o'z 417-sertifikati) umumiy ro'yxatdagi
        # shu kodli hujjat o'rniga qo'yiladi
        item_docs = list(docs)
        if it.get("documents"):
            own = {d["code"] for d in it["documents"]}
            item_docs = sorted([d for d in docs if d["code"] not in own] + list(it["documents"]),
                               key=lambda d: str(d["code"]))
        if it.get("mxik"):
            item_docs = sorted(
                [d for d in item_docs if d["code"] != "875"] + [{"code": "875", "number": it["mxik"]}],
                key=lambda d: d["code"])
        for d in item_docs:
            x.open("T9", 3)
            x.leaf("P4T9", d["code"], 4)
            x.leaf("P6T9", d.get("abbr") or refs.DOC_ABBR.get(d["code"], ""), 4)
            x.leaf("P7T9", d.get("number"), 4)
            x.leaf("P8T9", d.get("date"), 4)
            x.leaf("P9T9", num(d.get("sum")), 4)
            x.leaf("P10T9", d.get("cur"), 4)
            x.leaf("P12T9", d.get("note"), 4)
            x.leaf("P200T9", d["code"], 4)
            x.close("T9", 3)
        if cont:
            x.open("T39", 3)
            x.leaf("P4T39", cont["number"], 4)
            x.leaf("P5T39", cont.get("part"), 4)
            x.close("T39", 3)
        g = it.get("goods_info") or {}
        x.open("T41", 3)
        cut = lambda v, n: (str(v)[:n] if v not in (None, "") else None)     # AIS CreateGoodSpecs cheklovlari
        x.leaf("P1T41", cut(g.get("manufacturer"), 150), 4)
        x.leaf("P2T41", cut(g.get("trademark"), 50), 4)
        x.leaf("P3T41", cut(g.get("model"), 50), 4)
        x.leaf("P11T41", cut(g.get("year"), 4), 4)
        x.leaf("P22T41", cut(g.get("extra"), 100), 4)
        x.leaf("P24T41", it.get("origin"), 4)
        x.close("T41", 3)
        x.close("T2", 2)

    for tag, key in (("T5", "departure"), ("T6", "border")):
        v = tr[key]
        x.open(tag, 2)
        x.leaf(f"P3{tag}", v.get("number"), 3)
        x.leaf(f"P4{tag}", v.get("type") or refs.TRANSPORT_WORD.get(tr.get("border_mode")), 3)
        x.leaf(f"P5{tag}", v.get("country"), 3)
        x.close(tag, 2)

    if decl.get("vat_deferred"):                    # QQS to'lovini kechiktirish (ОП)
        x.open("T42", 2)
        x.leaf("P1T42", "29", 3)
        x.leaf("P2T42", decl["_vat_until"], 3)
        x.leaf("P4T42", "1", 3)
        x.close("T42", 2)

    if decl.get("no_dts"):                          # ИМ 74 / ИМ 70: AIS rejim jadvalida DTS yo'q
        x.close("T1", 1)
        x.close("GTD_eCopy_DefEdFormat", 0)
        return x.text()
    # DTS-1
    rate = D(str(decl["rate"]))
    inv, ctr = decl.get("invoice") or [], decl.get("contract") or {}
    x.open("T26", 2)
    T = lambda t, v: x.leaf(t, v, 3)
    T("P3T26", "1")
    T("P5T26", decl.get("cv_method", "1"))
    T("P6T26", "DT")
    T("P7T26", decl["currency"])
    T("P8T26", num(rate))
    T("P10T26", " ".join(f"ИНВ №{i['number']} от {dmy(i['date'])}г;" for i in (inv if isinstance(inv, list) else [inv])))
    T("P11T26", ctr.get("number"))
    T("P12T26", ctr.get("date"))
    for t in ("P15T26", "P16T26", "P17T26", "P18T26", "P20T26", "P21T26"):
        T(t, "0")
    T("P23T26", decl.get("P23T26", "0"))
    T("P24T26", decl["date"])
    t34_no = 0                                      # T34 raqami butun DTS bo'yicha ketma-ket
    for it in decl["items"]:
        costs = [c for c in (decl.get("transport_costs") or []) if c.get("item") == it["no"]]
        # qo'shimcha xarajat so'mda: hujjatda so'mdagi summa berilgan bo'lsa o'sha, aks holda kurs bo'yicha
        add_sum = sum((D(str(c["sum_uzs"])) if c.get("sum_uzs") is not None
                       else r2(D(str(c["amount"])) * cost_rate(decl, c)) for c in costs), D(0))
        x.open("T27", 3)
        Q = lambda t, v: x.leaf(t, v, 4)
        Q("P4T27", it["hs"])
        Q("P5T27", it.get("P5T27", "0"))
        Q("P6T27", it["no"])
        Q("P7T27", it["no"])
        Q("P8T27", num(it["invoice_value"]))
        Q("P9T27", num(it["_inv_sum"]))
        if decl.get("dts_p10", True):
            Q("P10T27", "0")
        Q("P12T27", num(it["_inv_sum"]))
        for t in ("P13T27", "P14T27", "P15T27", "P17T27"):
            Q(t, "0")
        Q("P19T27", num(add_sum))
        Q("P20T27", costs[0].get("place") if costs else None)
        for t in ("P21T27", "P22T27"):
            Q(t, "0")
        Q("P23T27", num(add_sum))
        for t in ("P24T27", "P25T27", "P26T27", "P27T27"):
            Q(t, "0")
        Q("P28T27", num(it["_inv_sum"] + add_sum))
        Q("P29T27", num(it["_cv_cur"]))
        Q("P30T27", "0")
        for c in costs:
            t34_no += 1
            x.open("T34", 4)
            x.leaf("P4T34", t34_no, 5)
            x.leaf("P5T34", c.get("code", "17"), 5)
            x.leaf("P6T34", c.get("currency", decl["currency"]), 5)
            x.leaf("P7T34", num(c["amount"]), 5)
            x.leaf("P8T34", num(cost_rate(decl, c)), 5)
            x.close("T34", 4)
        x.close("T27", 3)
    x.close("T26", 2)
    x.close("T1", 1)
    x.close("GTD_eCopy_DefEdFormat", 0)
    return x.text()
