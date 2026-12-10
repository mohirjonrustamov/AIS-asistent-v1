"""Buyruqlar:

  python -m gtd build  yuk.json  -o natija.xml   # JSON -> XML + tekshiruv + to'lovlar
  python -m gtd shablon eski.xml -o yuk.json     # eski XML dan shablon (Дублировать)
  python -m gtd profiles samples/*.xml           # XML lardan profillar bazasini yig'ish
"""
import argparse
import copy
import json
import os
import sys
from decimal import Decimal as D

from .build import build_xml, compute
from .parse import parse_xml
from .validate import validate

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROFILES = os.path.join(HERE, "profiles.json")
SECTIONS = ("consignee", "financial", "broker", "bank", "responsible", "declarant", "inspection", "payment_doc")


def resolve(decl: dict) -> dict:
    """«consignee»: "firma_filial" kabi nomlarni profillar bazasidan almashtiradi."""
    if not os.path.exists(PROFILES):
        return decl
    prof = json.load(open(PROFILES, encoding="utf-8"))
    for s in SECTIONS:
        v = decl.get(s)
        if isinstance(v, str):
            if v not in prof.get(s, {}):
                sys.exit(f"Profil topilmadi: {s} = {v}. Mavjud: {', '.join(prof.get(s, {}))}")
            decl[s] = copy.deepcopy(prof[s][v])
        elif isinstance(v, dict) and "profile" in v:
            base = copy.deepcopy(prof[s][v.pop("profile")])
            base.update(v)
            decl[s] = base
    return decl


def fmt(x):
    return f"{D(str(x)):,.2f}".replace(",", " ")


def cmd_build(a):
    decl = resolve(json.load(open(a.input, encoding="utf-8")))
    xml = build_xml(copy.deepcopy(decl))
    calc = compute(copy.deepcopy(decl))
    # box31 ogohlantirishlarini olish uchun
    from .build import box31
    for it in calc["items"]:
        box31(calc, it)
    msgs = validate(calc)
    open(a.output, "w", encoding="utf-8", newline="").write(xml)

    print(f"XML yozildi: {a.output}")
    print(f"\nKurs: {decl['rate']}  BHM: {fmt(calc['_brv'])}  Yig'im: {calc['_fee_mult']} BHM")
    total = deferred = D(0)
    for it in calc["items"]:
        print(f"\nTovar {it['no']}: {it['hs']}  qiymat {fmt(it['_cv_cur'])} → {fmt(it['_cv_sum'])} so'm")
        for p in it["_payments"]:
            name = {"10": "Yig'im", "20": "Boj", "29": "QQS"}.get(p["type"], p["type"])
            later = p["type"] == "29" and calc.get("vat_deferred")
            print(f"   {p['type']} {name:7} asos {fmt(p['base']):>20}  →  {fmt(p['sum']):>16}"
                  + ("  (ОП — kechiktirilgan)" if later else ""))
            if later:
                deferred += p["sum"]
            else:
                total += p["sum"]
    print(f"\nHOZIR TO'LANADI: {fmt(total)} so'm")
    if deferred:
        print(f"QQS kechiktirilgan (ОП): {fmt(deferred)} so'm — muddat {calc['_vat_until']}")
    xato = [m for m in msgs if m[0] == "XATO"]
    print(f"\nTekshiruv: {len(xato)} xato, {len(msgs) - len(xato)} diqqat")
    for lvl, box, text in msgs:
        print(f"  [{lvl}] {box}-grafa: {text}")
    print("\nAIS'ga import qilgandan keyin QO'LDA (XML orqali o'tmaydi):")
    print("  1. 18 va 21-grafa: «Вид транспорта» → 30 АВТО (aks holda 124/586-xato)")
    print("  2. 31-grafa detalizatsiyasi: «Фактурная стоимость» har bir tovarga")
    if decl.get("previous_doc"):
        print("  3. 40-grafa: «Транзитная декларация» belgisini qo'ying")
    return 1 if xato else 0


def cmd_template(a):
    decl = parse_xml(a.input)
    decl.pop("dts_p10", None)   # yangi YBD — AIS'ning hozirgi formati (P10T27 bilan)
    if decl.get("decl_kind") != "ПНД":     # ПНДda НД raqami va blankasi saqlanadi
        decl.pop("reg_number", None)
        decl["blank"] = "ED"
    json.dump(decl, open(a.output, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"Shablon: {a.output}")


def cmd_profiles(a):
    prof = json.load(open(PROFILES, encoding="utf-8")) if os.path.exists(PROFILES) else {}
    for path in a.inputs:
        d = parse_xml(path)
        for s in SECTIONS:
            v = d.get(s)
            if not v:
                continue
            key = (v.get("inn") or v.get("holder_inn") or v.get("pinfl") or v.get("license")
                   or v.get("address") or v.get("payer_inn") or "x")
            if s == "consignee":
                key = f"{v['inn']}_{v['soato']}"
            if s == "payment_doc" or v in prof.get(s, {}).values():
                continue    # to'lov hujjati har safar yangi; bir xil profil qayta qo'shilmaydi
            prof.setdefault(s, {})[key] = v
            print(f"  + yangi profil: {s} / {key}")
        # boj stavkalari tarixi: TIF TN -> stavka (eng so'nggi deklaratsiyadagi)
        from .refs import TARIF_PATH, load_tarif
        tarif = load_tarif()
        for it in d["items"]:
            old = tarif.get(it["hs"])
            if old is None or old.get("date", "") <= d["date"]:
                if old and old["rate"] != it["duty_rate"]:
                    print(f"  ! {it['hs']}: stavka {old['rate']}% → {it['duty_rate']}% ({d['date']})")
                tarif[it["hs"]] = {"rate": it["duty_rate"], "date": d["date"],
                                   "source": f"YBD {d['number']} {d['date']}"}
        json.dump(dict(sorted(tarif.items())), open(TARIF_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(prof, open(PROFILES, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print({s: len(v) for s, v in prof.items()}, "| tarif:", len(load_tarif()))


def main():
    ap = argparse.ArgumentParser(prog="gtd")
    sp = ap.add_subparsers(dest="cmd", required=True)
    b = sp.add_parser("build"); b.add_argument("input"); b.add_argument("-o", "--output", required=True)
    t = sp.add_parser("shablon"); t.add_argument("input"); t.add_argument("-o", "--output", required=True)
    p = sp.add_parser("profiles"); p.add_argument("inputs", nargs="+")
    a = ap.parse_args()
    sys.exit({"build": cmd_build, "shablon": cmd_template, "profiles": cmd_profiles}[a.cmd](a) or 0)


if __name__ == "__main__":
    main()
