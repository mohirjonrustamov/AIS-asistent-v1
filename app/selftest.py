"""Platformani AIS qabul qilgan deklaratsiyalar bilan avtomatik tekshirish (admin → AIS bazasi → Tekshirish).

1) To'lovlar: har bir deklaratsiya qayta hisoblanadi va AIS saqlagan 47-grafa summalari bilan solishtiriladi.
2) Tekshiruv qoidalari: AIS qabul qilgan deklaratsiyada «XATO» chiqmasligi kerak (chiqsa — qoida noto'g'ri yoki eski xato).
3) Shablon oqimi: bir filialning ketma-ket ikki deklaratsiyasi — birinchisi shablon, ikkinchisi «yangi yuk».
   AI mukammal ishlagan taqdirda ham shablondan qolib ketadigan grafalar sanaladi.
"""
import collections
import copy
import re

from gtd import safexml

from . import aisdb


def _flat(x):
    out = {}

    def walk(e, p):
        ch = list(e)
        if not ch:
            out[p] = (e.text or "").strip()
        cnt = {}
        for c in ch:
            cnt[c.tag] = cnt.get(c.tag, 0) + 1
            walk(c, f"{p}/{c.tag}[{cnt[c.tag]}]")
    walk(safexml.fromstring(x), "")
    return out


KNOWN_REAL = ("Ishonchnoma muddati",)          # eski deklaratsiyada haqiqatan muddati o'tgan ishonchnoma — tizim to'g'ri topgan


def run(limit_pairs=400):
    from gtd.build import build_xml, compute, box31
    from gtd.validate import validate
    from .ai import SHIP_KEYS, merge
    from .regimes import template_key
    c = aisdb._open("data.gs")
    if not c:
        return None
    dele = aisdb._deleted(c)
    ids = [r[0] for r in c.execute("SELECT ID_DECLARATION FROM DECLARATION WHERE GR1_A IS NOT NULL AND "
                                   "COALESCE(Gr54_number,'')!='' ORDER BY 1") if r[0] not in dele]
    res = {"n": 0, "regimes": collections.Counter(), "fail": [], "pay_ok": 0, "pay_bad": [], "val": collections.Counter(),
           "pairs": 0, "leak": collections.Counter(), "leak_ex": {}}
    decls = {}
    for i in ids:
        try:
            d = aisdb.to_decl(i)
            calc = compute(copy.deepcopy(d))
            build_xml(copy.deepcopy(d))
            for it in calc["items"]:
                box31(calc, it)
        except Exception as e:
            res["fail"].append((i, f"{type(e).__name__}: {e}"[:90]))
            continue
        decls[i] = d
        res["n"] += 1
        res["regimes"][template_key(d)] += 1
        ais = {}
        for r in c.execute("SELECT NAME, SUM FROM GR47_DETALIS WHERE DECLARATION_ID=?", (i,)):
            ais[str(r[0])] = ais.get(str(r[0]), 0) + float(r[1] or 0)
        mine = {}
        for it in calc["items"]:
            for p in it["_payments"]:
                mine[p["type"]] = mine.get(p["type"], 0) + float(p["sum"])
        bad = {t: (round(mine.get(t, 0), 2), round(v, 2)) for t, v in ais.items() if abs(mine.get(t, 0) - v) > 0.01}
        bad.update({t: (round(v, 2), 0) for t, v in mine.items() if t not in ais and v})
        if not ais and not any(mine.values()):
            bad = {}
        if bad:
            res["pay_bad"].append({"id": i, "number": d.get("number"), "date": d.get("date"), "regime": template_key(d),
                                   "diff": bad, "nopay": not ais})
        else:
            res["pay_ok"] += 1
            res.setdefault("ok_regimes", collections.Counter())[template_key(d)] += 1
        for lvl, box, txt in list(validate(calc)) + list(aisdb.grafa_check(calc)):
            txt = txt.split(" ‖ ")[0]
            if lvl == "XATO":
                res["val"][f"{box}: {re.sub(r'«.*?»', '«…»', txt)[:90]}"] += 1
    c.close()
    groups = collections.defaultdict(list)
    for i, d in decls.items():
        side = d.get("exporter") if (d.get("regime") or "") == "ЭК" else d.get("consignee")
        groups[(re.sub(r"\D", "", str((side or {}).get("inn") or "")), template_key(d),
                aisdb.branch_key((side or {}).get("name")))].append(d)
    for ds in groups.values():
        for a, b in zip(ds, ds[1:]):
            if res["pairs"] >= limit_pairs:
                break
            t = copy.deepcopy(a)
            if t.get("decl_kind") != "ПНД":
                t.pop("reg_number", None)
                t["blank"] = "ED"
            m = merge(t, {k: copy.deepcopy(b.get(k)) for k in SHIP_KEYS})
            for f in ("number", "date", "rate", "rate_usd", "rate_eur", "blank", "reg_number", "payment_doc"):
                if f in b:
                    m[f] = copy.deepcopy(b[f])
            try:
                fa, fb = _flat(build_xml(copy.deepcopy(m))), _flat(build_xml(copy.deepcopy(b)))
            except Exception:
                continue
            res["pairs"] += 1
            keys = set(fa) | set(fb)
            diff = [p for p in keys if fa.get(p) != fb.get(p)]
            res["pair_fields"] = res.get("pair_fields", 0) + len(keys)
            res["pair_diff"] = res.get("pair_diff", 0) + len(diff)
            res["pairs_clean"] = res.get("pairs_clean", 0) + (not diff)
            for p in diff:
                if True:
                    tag = re.sub(r"\[\d+\]", "", p).split("/")[-1]
                    res["leak"][tag] += 1
                    res["leak_ex"].setdefault(tag, (b.get("number"), fa.get(p), fb.get(p)))
    return res
