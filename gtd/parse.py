"""AIS XML -> semantik JSON (faqat kiritiladigan faktlar, hisoblanadiganlarsiz).

Ikki maqsad: (1) generatorni haqiqiy deklaratsiyalarda sinash,
(2) eski deklaratsiyani shablon sifatida qayta ishlatish («Дублировать»).
"""
import re

from . import safexml
from decimal import Decimal as D


def _g(el, tag):
    c = el.find(tag)
    return c.text if c is not None and c.text is not None else None


def _n(v):
    if v is None:
        return None
    d = D(v)
    return int(d) if d == d.to_integral_value() else float(v)


def parse_xml(path: str) -> dict:
    root = safexml.parse(path).getroot()
    t1 = root.find("T1")
    g = lambda t: _g(t1, t)
    items_el = t1.findall("T2")
    first = items_el[0]

    decl = {
        "blank": g("P2T1"), "regime": g("P3T1"), "procedure": g("P4T1"),
        "decl_kind": g("P5T1"), "reg_number": g("P21T1"),
        "post": g("P19T1"), "date": g("P20T1"), "number": g("P210T1"),
        "exporter": {"name": g("P6T1"), "address": g("P7T1"), "address2": g("P8T1"), "on_behalf": g("P201T1"),
                     "okpo": g("P9T1"), "inn": g("P10T1"), "soato": g("P220T1"), "phone": g("P243T1")},
        "consignee": {"name": g("P22T1"), "address": g("P23T1"), "address2": g("P24T1"),
                      "okpo": g("P26T1"), "inn": g("P27T1"), "soato": g("P221T1"), "phone": g("P244T1")},
        "financial": {"name": g("P31T1"), "address": g("P32T1"), "okpo": g("P33T1"),
                      "inn": g("P34T1"), "soato": g("P222T1")},
        "trade_country": g("P36T1"), "P240T1": g("P240T1"),
        "broker": {"name": g("P39T1"), "address": g("P40T1"), "inn": g("P41T1")},
        "dispatch_country": g("P44T1"), "dest_country": g("P46T1"), "P47T1": g("P47T1"), "container": g("P49T1"),
        "delivery": {"code": g("P50T1"), "incoterm": g("P51T1"), "P53T1": g("P53T1"),
                     "place": g("P54T1"), "P241T1": g("P241T1")},
        "P55T1": g("P55T1"),
        "currency": g("P57T1"), "rate": _n(g("P59T1")), "rate_usd": _n(g("P38T1")),
        "rate_eur": _n(g("P108T1")),
        "P60T1": g("P60T1"), "P61T1": g("P61T1"), "P62T1": g("P62T1"),
        "bank": {"holder_inn": g("P67T1"), "bank_inn": g("P206T1"), "name": g("P68T1")},
        "border_post": g("P74T1"),
        "inspection": {"address": g("P111T1"), "license": g("P216T1"), "soato": g("P207T1"),
                       "license_date": g("P217T1")},
        "warehouse": {"license": g("P76T1"), "license_date": g("P77T1")},
        "responsible": {"text": g("P78T1"), "poa_text": g("P208T1"), "pinfl": g("P242T1")},
        "declarant": {"place": g("P84T1"), "name": g("P209T1"), "pinfl": g("P86T1"),
                      "phone": g("P87T1"), "contract": g("P212T1"), "email": g("P211T1")},
        "payment_doc": {"payer_inn": g("P96T1"), "P97T1": g("P97T1"), "P98T1": g("P98T1"),
                        "number": g("P99T1"), "date": g("P104T1"), "bank_inn": g("P116T1")},
        "P115T1": g("P115T1"),
    }
    t5, t6 = t1.find("T5"), t1.find("T6")
    decl["transport"] = {
        "departure": {"number": _g(t5, "P3T5"), "type": _g(t5, "P4T5"), "country": _g(t5, "P5T5")},
        "border": {"number": _g(t6, "P3T6"), "type": _g(t6, "P4T6"), "country": _g(t6, "P5T6")},
        "border_mode": g("P63T1"), "inland_mode": g("P64T1"),
    }
    if t1.find("T42") is not None or any(_g(p, "P10T4") == "ОП" for p in t1.iter("T4")):
        decl["vat_deferred"] = True
        decl["vat_until"] = _g(t1, "T42/P2T42") or g("P75T1")
        if g("P75T1") != decl["vat_until"]:
            decl["P75T1"] = g("P75T1")
        decl["_has_t42"] = t1.find("T42") is not None
    fee = first.find("T4")
    if fee is not None and _g(fee, "P3T4") == "10" and fee.find("P8T4") is None:
        decl["fee_P8T4"] = False
    if any(el.find("T8/P9T8") is None and el.find("P20T2") is not None and el.find("T8") is not None
           for el in items_el):
        decl["t8_qty"] = False
    t8 = first.find("T8")
    if t8 is not None:
        decl["previous_doc"] = {"post": _g(t8, "P6T8"), "date": _g(t8, "P7T8"),
                                "number": _g(t8, "P8T8"), "kind": _g(t8, "P200T8"),
                                "crossed": g("P104T1")}
    docs = []
    for d in first.findall("T9"):
        if _g(d, "P4T9") == "875":
            continue
        docs.append({"code": _g(d, "P4T9"), "abbr": _g(d, "P6T9"), "number": _g(d, "P7T9"),
                     "date": _g(d, "P8T9"), "sum": _n(_g(d, "P9T9")), "cur": _g(d, "P10T9"),
                     "note": _g(d, "P12T9")})
    decl["documents"] = docs

    t26 = t1.find("T26")
    invs = re.findall(r"ИНВ №(.+?) от (\d\d)\.(\d\d)\.(\d{4})г;", _g(t26, "P10T26") or "")
    decl["invoice"] = [{"number": n, "date": f"{y}-{m}-{d}"} for n, d, m, y in invs]
    decl["contract"] = {"number": _g(t26, "P11T26"), "date": _g(t26, "P12T26")}
    decl["cv_method"] = _g(t26, "P5T26")
    decl["P23T26"] = _g(t26, "P23T26")
    decl["dts_p10"] = t26.find("T27/P10T27") is not None

    costs = []
    items = []
    for el in items_el:
        it = {"no": int(_g(el, "P8T2"))}
        text = _g(el, "P4T2")
        line1 = text[3:].split("\n2. ")[0]
        t7 = el.find("T7")
        desc = _g(t7, "P5T7")
        m = re.search(r" - (\d+(?:[.,]\d+)?) (\S+)$", desc)
        if t7.find("P7T7") is not None:            # qo'shimcha o'lchov birligi bilan
            it["description"] = desc
            it["qty"] = _n(_g(t7, "P7T7"))
            it["qty_unit"] = "шт"
            it["dop_unit"] = _g(el, "P20T2")
        elif m and line1.startswith(desc[: m.start()]) and "кол." in line1:
            it["description"] = desc[: m.start()]
            it["qty"] = _n(m.group(1))
            it["qty_unit"] = m.group(2)
        else:
            it["description"] = desc
        it["show_weight"] = "вес:" in text[3 + len(it["description"]):].split("\n2. ")[0]
        if len(text) == 499 and "\n" in text:   # AIS ichida yig'ilib, LF bilan 499 da kesilgan
            it["box31_lf"] = True
        it.update({
            "brand": _g(el, "P200T2"), "places": int(_g(el, "P7T2") or 0),
            "pkg_count": _n(_g(el, "P206T2")), "pkg_type": _g(el, "P207T2"),
            "hs": _g(el, "P9T2"), "origin": _g(el, "P10T2"),
            "gross": _n(_g(el, "P11T2")), "net": _n(_g(el, "P18T2")),
            "invoice_value": _n(_g(el, "P21T2")), "customs_value": _n(_g(el, "P23T2")),
            "stat_value": _n(_g(el, "P24T2")),
            "P213T2": _g(el, "P213T2"), "P214T2": _g(el, "P214T2"),
            "year": _g(el, "P215T2"), "extra_desc": _g(el, "P216T2"),
            "P30T2": _g(el, "P30T2"), "P16T2": _g(el, "P16T2"), "P17T2": _g(el, "P17T2"),
            "P22T2": _g(el, "P22T2"), "P37T2": _g(el, "P37T2"),
        })
        it["duty_rate"] = 0
        for p in el.findall("T4"):
            if _g(p, "P3T4") == "20":
                it["duty_rate"] = _n(_g(p, "P6T4"))
            if _g(p, "P3T4") == "29":
                it["vat_rate"] = _n(_g(p, "P6T4"))
            if _g(p, "P10T4") == "ОО":
                it.setdefault("exempt", []).append(_g(p, "P3T4"))
        own = []
        for d in el.findall("T9"):
            if _g(d, "P4T9") == "875":
                it["mxik"] = _g(d, "P7T9")
                continue
            rec = {"code": _g(d, "P4T9"), "abbr": _g(d, "P6T9"), "number": _g(d, "P7T9"),
                   "date": _g(d, "P8T9"), "sum": _n(_g(d, "P9T9")), "cur": _g(d, "P10T9"),
                   "note": _g(d, "P12T9")}
            if rec not in docs:
                own.append({k: v for k, v in rec.items() if v is not None})
        if own:
            it["documents"] = own
        p4t8 = _g(el, "T8/P4T8")
        if p4t8 and int(p4t8) != it["no"]:
            it["prev_item"] = int(p4t8)
        t39 = el.find("T39")
        if t39 is not None or el.find("T7/P11T7") is not None:
            c = {"number": _g(t39, "P4T39") if t39 is not None else _g(t7, "P11T7"),
                 "part": _g(t39, "P5T39") if t39 is not None else None}
            if t7.find("P10T7") is None:
                c["no_p10"] = True
            it["container"] = {k: v for k, v in c.items() if v is not None}
        for ln in text.split("\n"):
            if ln.startswith("10. ") and ln[4:] != f"{it.get('year') or ''}/{it.get('extra_desc') or ''}":
                it["box31_line10"] = ln[4:]
        t41 = el.find("T41")
        gi = {"manufacturer": _g(t41, "P1T41"), "trademark": _g(t41, "P2T41"),
              "model": _g(t41, "P3T41"), "year": _g(t41, "P11T41"), "extra": _g(t41, "P22T41")}
        it["goods_info"] = {k: v for k, v in gi.items() if v}
        items.append({k: v for k, v in it.items() if v is not None})
    for t27 in t26.findall("T27"):
        if _g(t27, "P5T27") not in (None, "0"):
            items[int(_g(t27, "P6T27")) - 1]["P5T27"] = _g(t27, "P5T27")
        for t34 in t27.findall("T34"):
            costs.append({"item": int(_g(t27, "P6T27")), "code": _g(t34, "P5T34"),
                          "currency": _g(t34, "P6T34"), "amount": _n(_g(t34, "P7T34")),
                          "place": _g(t27, "P20T27"),
                          "sum_uzs": _n(_g(t27, "P19T27"))})
    decl["items"] = items
    decl["transport_costs"] = costs

    def clean(o):
        if isinstance(o, dict):
            return {k: clean(v) for k, v in o.items() if v is not None and v != {}}
        if isinstance(o, list):
            return [clean(v) for v in o]
        return o
    return clean(decl)
