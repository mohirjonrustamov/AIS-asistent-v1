"""Deklaratsiyani AIS ga yuklashdan oldin tekshirish.

Har bir xabar: (daraja, grafa, matn). Daraja: XATO — yuklash mumkin emas yoki noto'g'ri;
DIQQAT — tekshirib ko'ring.
"""
import re
from datetime import date
from decimal import Decimal as D

from . import refs

XATO, DIQQAT = "XATO", "DIQQAT"
def _docs44():
    """AIS 44-grafa hujjat kodlari ro'yxati (app/kb2773/docs44.json)."""
    global _D44
    try:
        return _D44
    except NameError:
        pass
    import json, os
    try:
        p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "kb2773", "docs44.json")
        _D44 = {str(x.get("n")) for x in json.load(open(p, encoding="utf-8"))}
    except (OSError, ValueError):
        _D44 = set()
    return _D44


PND_PERMITS = {"417", "418", "419", "404", "405", "406", "407", "408", "410", "413", "420", "431", "441", "442", "867"}


def validate(decl: dict) -> list:
    msgs = []
    SEP = " ‖ "    # o'zbekcha ‖ ruscha
    add = lambda lvl, box, text, ru=None: msgs.append((lvl, box, text + (SEP + ru if ru else "")))
    dt = date.fromisoformat(decl["date"])

    def need(val, box, name, ru=None):
        if val in (None, ""):
            add(XATO, box, f"{name} to'ldirilmagan", f"{ru or name}: не заполнено")
            return False
        return True

    def digits(val, n, box, name, ru=None):
        if val and not re.fullmatch(rf"\d{{{n}}}", str(val)):
            add(XATO, box, f"{name}: {n} ta raqam bo'lishi kerak, hozir «{val}»", f"{ru or name}: должно быть {n} цифр, сейчас «{val}»")

    # --- 23-grafa: kurs 22-grafa valyutasiga mos bo'lishi kerak (rubl/yevro deklaratsiyasida dollar kursi qolib ketmasin)
    try:
        _r, _ru = float(decl.get("rate") or 0), float(decl.get("rate_usd") or 0)
        if str(decl.get("currency") or "") not in ("840", "") and _r and _ru and abs(_r - _ru) < 0.005:
            add(XATO, "23", f"kurs {decl['rate']} — bu AQSH dollari kursi, valyuta esa {decl['currency']}; shu valyutaning "
                            "Markaziy bank kursini kiriting",
                f"курс {decl['rate']} — это курс доллара США, а валюта {decl['currency']}; укажите курс ЦБ этой валюты")
    except (TypeError, ValueError):
        pass
    # --- tomonlar
    need((decl.get("exporter") or {}).get("name"), "2", "Jo'natuvchi nomi", "Наименование отправителя")
    export = (decl.get("regime") or "").upper() in ("ЭК", "EK")
    transit = (decl.get("regime") or "").upper() in ("ТР", "TR")
    if export:                                   # eksportda 2-grafa — bizning kompaniya: STIR majburiy
        ex = decl.get("exporter") or {}
        if need(ex.get("inn"), "2", "Eksportyor STIR", "ИНН экспортёра") and not re.fullmatch(r"\d{9}|\d{14}", str(ex["inn"])):
            add(XATO, "2", f"STIR 9 raqam bo'lishi kerak, hozir «{ex['inn']}»", f"ИНН — 9 цифр, сейчас «{ex['inn']}»")
    for k, box in (("consignee", "8"), ("financial", "9")):
        p = decl.get(k) or {}
        if k == "consignee" and (export or transit):
            need(p.get("name"), box, "Qabul qiluvchi nomi", "Наименование получателя")   # eksportda 8-grafa — chet ellik xaridor, STIR yo'q
            continue
        if k == "financial" and not p:
            continue                       # ayrim rejimlarda (ИМ 70) 9-grafa yopiq
        need(p.get("name"), box, "Nomi", "Наименование")
        if need(p.get("inn"), box, "STIR", "ИНН"):
            if not re.fullmatch(r"\d{9}|\d{14}", str(p["inn"])):     # yuridik shaxs — 9, jismoniy (JSHSHIR) — 14
                add(XATO, box, f"STIR 9 raqam (yoki jismoniy shaxs JSHSHIRi 14 raqam) bo'lishi kerak, hozir «{p['inn']}»",
                    f"ИНН — 9 цифр (или ПИНФЛ физлица — 14 цифр), сейчас «{p['inn']}»")
        digits(p.get("soato"), 7, box, "Hudud kodi (SOATO)", "Код территории (СОАТО)")
    digits((decl.get("broker") or {}).get("inn"), 9, "14", "Broker STIR", "ИНН брокера")
    digits((decl.get("declarant") or {}).get("pinfl"), 14, "54", "Deklarant JSHSHIR", "ПИНФЛ декларанта")
    digits((decl.get("responsible") or {}).get("pinfl"), 14, "50", "Mas'ul shaxs JSHSHIR", "ПИНФЛ ответственного лица")

    # ishonchnoma muddati
    m = re.search(r"до (\d\d)\.(\d\d)\.(\d{4})", (decl.get("responsible") or {}).get("poa_text") or "")
    if m:
        till = date(int(m[3]), int(m[2]), int(m[1]))
        if till < dt:
            add(XATO, "50", f"Ishonchnoma muddati {till:%d.%m.%Y} da tugagan", f"Срок доверенности истёк {till:%d.%m.%Y}")

    # --- kurs va BHM
    if decl.get("currency") == "840" and decl.get("rate_usd") and D(str(decl["rate_usd"])) != D(str(decl["rate"])):
        add(XATO, "23", "Dollar kursi P38T1 va P59T1 da har xil", "Курс доллара в P38T1 и P59T1 различается")
    brv = refs.brv_on(dt)
    if decl.get("brv") and D(str(decl["brv"])) != brv:
        add(DIQQAT, "47", f"BHM {decl['brv']} kiritilgan, {dt:%d.%m.%Y} sanasida {brv}", f"Указана БРВ {decl['brv']}, на {dt:%d.%m.%Y} — {brv}")

    # --- hujjatlar sanasi
    pnd = decl.get("decl_kind") == "ПНД"
    if pnd:
        if not decl.get("reg_number"):
            add(XATO, "7/A", "ПНД: НД'ning ro'yxat raqami (P21T1, masalan 0015519) ko'rsatilmagan",
                "ПНД: не указан регистрационный номер НД (P21T1, например 0015519)")
        if decl.get("blank", "ED") == "ED":
            add(DIQQAT, "A", "ПНД: blanka raqami (P2T1) НД'niki bo'lishi kerak (masalan EDD488268), «ED» emas",
                "ПНД: номер бланка (P2T1) должен быть как в НД (например EDD488268), а не «ED»")
        if str(decl.get("P115T1", "0")) != "3":
            add(DIQQAT, "-", "ПНД: deklaratsiya turi (P115T1) odatda 3 bo'ladi — tekshiring", "ПНД: тип декларации (P115T1) обычно 3 — проверьте")
        if any(d["code"] == "851" for d in (decl.get("documents") or [])) and \
                any(d["code"] in PND_PERMITS for d in (decl.get("documents") or [])):
            add(DIQQAT, "44", "ПНД: 851 (БССТ) НД bosqichi hujjati — o'rniga 417 ССТ yoki 418 УЗСТ qo'yiladi",
                "ПНД: 851 (БССТ) — документ этапа НД; вместо него ставится 417 ССТ или 418 УЗСТ")
        if not any(d["code"] in PND_PERMITS for d in (decl.get("documents") or [])):
            add(DIQQAT, "44", "ПНД: НД dan keyin olingan ruxsat hujjati (417 ССТ, 418 УЗСТ, 406 СЭЗ, 419 ФТСС ...) yo'q — "
                              "ПНД aynan shu hujjat uchun topshiriladi",
                "ПНД: нет разрешительного документа, полученного после НД (417 ССТ, 418 УЗСТ, 406 СЭЗ, 419 ФТСС ...) — "
                "ПНД подаётся именно ради него")
    for d in (decl.get("documents") or []):
        if pnd and d["code"] in PND_PERMITS:
            continue    # ПНДda sertifikat НД sanasidan keyin olinadi — bu normal
        if d.get("date") and date.fromisoformat(d["date"]) > dt:
            add(DIQQAT, "44", f"{d['code']} {d.get('abbr') or refs.DOC_ABBR.get(d['code'], '')} № {d['number']}: "
                              f"sanasi {d['date']} deklaratsiya sanasidan keyin — xato yozilmaganmi?",
                f"{d['code']} {d.get('abbr') or refs.DOC_ABBR.get(d['code'], '')} № {d['number']}: дата {d['date']} позже даты декларации — нет ли ошибки?")
        if d["code"] not in refs.DOC_ABBR and not d.get("abbr") and d["code"] not in _docs44():
            add(XATO, "44", f"Hujjat kodi {d['code']} ma'lumotnomada yo'q", f"Кода документа {d['code']} нет в справочнике")
    codes = {d["code"] for d in (decl.get("documents") or [])}
    for c, name, name_ru in (("220", "invoys", "инвойс"), ("301", "kontrakt", "контракт")):
        if c == "301" and (str(decl.get("procedure") or "") in ("70", "74", "75", "76", "80") or transit):
            continue                                # ombor / vaqtincha saqlash / voz kechish / yo'q qilish / tranzit: kontrakt shart emas
        if c not in codes:
            add(DIQQAT, "44", f"{c} ({name}) hujjatlar ro'yxatida yo'q", f"{c} ({name_ru}) нет в списке документов")
    if not codes & {"202", "203", "205", "206", "207", "208"}:
        add(DIQQAT, "44", "Transport hujjati (CMR 202 / AWB 205 / SMGS 207 / TTN 208) yo'q",
            "Нет транспортного документа (CMR 202 / AWB 205 / СМГС 207 / ТТН 208)")

    # --- C-grafa: chegara kesib o'tgan sana
    prev = decl.get("previous_doc")
    if prev and not prev.get("crossed"):
        add(XATO, "C", "Chegarani kesib o'tgan sana («previous_doc.crossed») ko'rsatilmagan — tranzit ro'yxatidan oling",
            "Не указана дата пересечения границы — возьмите из транзитной декларации")

    # --- tovarlar
    tot_gross = D(0)
    for it in decl["items"]:
        box = f"tovar {it['no']}"
        rbox = f"товар {it['no']}"
        if not re.fullmatch(r"\d{10}", str(it.get("hs", ""))):
            add(XATO, "33", f"{box}: TIF TN kodi 10 raqam bo'lishi kerak", f"{rbox}: код ТН ВЭД должен быть из 10 цифр")
        g, n = D(str(it.get("gross") or 0)), D(str(it.get("net") or 0))
        tot_gross += g
        if n > g:
            add(XATO, "35/38", f"{box}: netto ({n}) bruttodan ({g}) katta", f"{rbox}: нетто ({n}) больше брутто ({g})")
        if it.get("_duty_missing"):
            add(XATO, "47", f"{box}: {it['hs']} uchun boj stavkasi noma'lum — kiriting yoki tarif.json ga qo'shing "
                            "(hozir boj hisoblanmadi)", f"{rbox}: ставка пошлины для {it['hs']} неизвестна — укажите её (пошлина пока не рассчитана)")
        elif it.get("_duty_src"):
            add(DIQQAT, "47", f"{box}: boj {it['duty_rate']}% — {it['_duty_src']}; amaldagi stavka ekanini tasdiqlang",
                f"{rbox}: пошлина {it['duty_rate']}% — {it['_duty_src']}; подтвердите, что ставка действующая")
        if str(it.get("origin") or "") == "000" and not it.get("duty_rate_21"):
            add(DIQQAT, "47", f"{box}: kelib chiqishi tasdiqlanmagan (34-grafa 000) — qo'shimcha boj (21-to'lov) "
                              "stavkasini kiriting yoki kelib chiqish sertifikatini (701) qo'shing",
                f"{rbox}: происхождение не подтверждено (графа 34 — 000) — укажите ставку доп. пошлины (платёж 21) или добавьте сертификат происхождения (701)")
        if not it.get("qty"):
            add(DIQQAT, "31", f"{box}: tovar soni (кол-во, шт/м/...) ko'rsatilmagan — AIS detalizatsiyasida bo'sh qoladi",
                f"{rbox}: не указано количество (шт/м/...) — в детализации АИС останется пустым")
        if not it.get("mxik"):
            add(DIQQAT, "44", f"{box}: MXIK kodi yo'q", f"{rbox}: нет кода ИКПУ")
        for w in it.get("_warnings", []):
            add(DIQQAT, "31", f"{box}: {w}")

    # --- 20-grafa
    dl = decl.get("delivery") or {}
    if not dl.get("incoterm"):
        pass                               # 20-grafa bu rejimda yopiq (ИМ 70, ИМ 74 ...)
    elif dl["incoterm"] not in refs.INCOTERM_CODE and not dl.get("code"):
        add(XATO, "20", f"{dl['incoterm']} sharti uchun kod ma'lumotnomada yo'q — kodni kiriting", f"Для условия {dl['incoterm']} нет кода в справочнике — укажите код")
    if dl.get("incoterm") and dl.get("P53T1") not in refs.PAYMENT_FORM:
        add(XATO, "20", f"Hisob-kitob shakli «{dl.get('P53T1')}» noto'g'ri (10–80)", f"Неверная форма расчётов «{dl.get('P53T1')}» (10–80)")
    if not dl.get("incoterm"):
        pass
    elif dl.get("P241T1") not in refs.SHIPMENT_FORM:
        add(XATO, "20", f"Jo'natish shakli «{dl.get('P241T1')}» noto'g'ri (01 yoki 02)", f"Неверная форма отправки «{dl.get('P241T1')}» (01 или 02)")
    elif (decl.get("exporter") or {}).get("on_behalf") and dl["P241T1"] == "01":
        add(DIQQAT, "20", "2-grafada «п/п» (boshqa shaxs nomidan) bor, lekin jo'natish shakli 01 — 02 emasmi?",
            "В графе 2 есть «п/п» (от имени другого лица), но форма отправки 01 — не 02 ли?")
    elif not (decl.get("exporter") or {}).get("on_behalf") and dl["P241T1"] == "02":
        add(DIQQAT, "20", "Jo'natish shakli 02, lekin 2-grafada «п/п» (kontrakt tomoni) ko'rsatilmagan",
            "Форма отправки 02, но в графе 2 не указано «п/п» (сторона контракта)")

    # --- 46-grafa
    if decl.get("_inland_default_used") and any(it.get("stat_value") is None for it in decl["items"]):
        add(DIQQAT, "46", f"Shart {dl['incoterm']}: statistik qiymatdan ichki yo'lkira sifatida odatiy "
                          f"{refs.INLAND_DEFAULT_USD} $ ayirildi — kerak bo'lsa «inland_transport_usd» ni kiriting",
            f"Условие {dl['incoterm']}: из статистической стоимости вычтено {refs.INLAND_DEFAULT_USD} $ как внутренняя перевозка по умолчанию — при необходимости укажите сумму")

    # --- yig'im chegarasi
    tot_usd = decl.get("_total_cv")
    if tot_usd is not None:
        for limit, _ in refs.FEE_SCALE:
            if limit and abs(D(str(tot_usd)) - limit) < 50:
                add(DIQQAT, "47", f"Bojxona qiymati {tot_usd} yig'im shkalasi chegarasiga ({limit}) juda yaqin",
                    f"Таможенная стоимость {tot_usd} очень близка к границе шкалы сбора ({limit})")
    if export:
        add(DIQQAT, "-", "Eksport (ЭК) XML'i hali AIS qabul qilgan namuna bilan solishtirilmagan — birinchi deklaratsiyani AIS'da diqqat bilan tekshiring",
            "XML экспорта (ЭК) ещё не сверен с принятым в АИС образцом — первую декларацию внимательно проверьте в АИС")
    extra_checks(decl, add, dt, export, transit, pnd)
    return msgs


def _dig(v):
    return re.sub(r"\D", "", str(v or ""))


def _d(v):
    try:
        return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


def split_idn(idn):
    """E-Contract IDN (27 raqam): bank STIR 9 + egasi STIR 9 + yil 2 + tur 2 + raqam 5 → C-grafa qismlari."""
    d = _dig(idn)
    if len(d) != 27:
        return None
    return {"bank_inn": d[:9], "payer_inn": d[9:18], "P97T1": d[18:20], "P98T1": d[20:22], "number": d[22:]}


def extra_checks(decl, add, dt, export, transit, pnd):
    """Qo'shimcha tekshiruvlar (AIS qaytargan va raqobatchi dasturlarda uchragan xatolar asosida)."""
    imp = not export and not transit
    docs = decl.get("documents") or []
    codes = {str(d.get("code")) for d in docs}

    # --- C-grafa (IDN) qismlari
    pd = decl.get("payment_doc") or {}
    if pd:
        for k, n, nm, ru in (("payer_inn", 9, "C-grafa: kontrakt egasi STIR", "Графа C: ИНН держателя контракта"),
                             ("bank_inn", 9, "C-grafa: bank STIR", "Графа C: ИНН банка"),
                             ("P97T1", 2, "C-grafa: ro'yxat yili", "Графа C: год регистрации"),
                             ("P98T1", 2, "C-grafa: kontrakt turi", "Графа C: тип контракта"),
                             ("number", 5, "C-grafa: IDN raqami", "Графа C: номер ИДН")):
            v = str(pd.get(k) or "")
            if v and not re.fullmatch(rf"\d{{{n}}}", v):
                add(XATO, "C", f"{nm}: {n} ta raqam bo'lishi kerak, hozir «{v}» (IDN 27 raqam: 9+9+2+2+5)",
                    f"{ru}: должно быть {n} цифр, сейчас «{v}» (ИДН 27 цифр: 9+9+2+2+5)")
        cd = _d((decl.get("contract") or {}).get("date"))
        if cd and re.fullmatch(r"\d{2}", str(pd.get("P97T1") or "")) and str(pd["P97T1"]) != f"{cd.year % 100:02d}":
            add(DIQQAT, "C", f"IDN yili «{pd['P97T1']}», kontrakt sanasi esa {cd:%d.%m.%Y} — IDN to'g'ri bo'linganmi?",
                f"Год ИДН «{pd['P97T1']}», а дата контракта {cd:%d.%m.%Y} — правильно ли разделён ИДН?")
        holder = _dig((decl.get("financial") or {}).get("inn") or (decl.get("consignee") or {}).get("inn"))
        if imp and pd.get("payer_inn") and holder and _dig(pd["payer_inn"]) != holder:
            add(DIQQAT, "C", f"IDN egasi STIR {pd['payer_inn']} 9-grafa STIR {holder} bilan bir xil emas",
                f"ИНН держателя ИДН {pd['payer_inn']} не совпадает с ИНН графы 9 ({holder})")
    elif imp and "301" in codes:
        add(DIQQAT, "C", "C-grafa (kontrakt IDN) bo'sh — E-Contract'dagi 27 raqamli IDN'ni kiriting",
            "Графа C (ИДН контракта) пуста — укажите 27-значный ИДН из E-Contract")

    # --- telefonlar
    for path, box, nm in ((("declarant", "phone"), "54", "Deklarant telefoni"), (("consignee", "phone"), "8", "Qabul qiluvchi telefoni")):
        v = (decl.get(path[0]) or {}).get(path[1])
        d = _dig(v)
        if v and not (len(d) == 9 or (len(d) == 12 and d.startswith("998"))):
            add(XATO, box, f"{nm} «{v}» noto'g'ri: 9 raqam (90 123 45 67) yoki +998 bilan 12 raqam bo'lishi kerak",
                f"Телефон «{v}» неверный: 9 цифр или 12 цифр с +998")

    # --- majburiy grafalar (import)
    if imp:
        if not decl.get("border_post"):
            add(DIQQAT, "29", "29-grafa (chegaradagi bojxona posti) bo'sh", "Графа 29 (таможня на границе) пуста")
        ins = decl.get("inspection") or {}
        if not (ins.get("soato") or ins.get("license") or ins.get("address")):
            add(DIQQAT, "30", "30-grafa (tovar joylashgan joy) bo'sh", "Графа 30 (местонахождение товаров) пуста")
        if not (decl.get("bank") or {}).get("name"):
            add(DIQQAT, "28", "28-grafa (bank rekvizitlari) bo'sh", "Графа 28 (банковские реквизиты) пуста")
        if not (decl.get("declarant") or {}).get("name"):
            add(XATO, "54", "54-grafa: deklarant F.I.Sh. yo'q", "Графа 54: нет ФИО декларанта")
        if not (decl.get("declarant") or {}).get("pinfl"):
            add(XATO, "54", "54-grafa: deklarant JSHSHIR yo'q", "Графа 54: нет ПИНФЛ декларанта")
        if decl.get("broker") and not (decl.get("responsible") or {}).get("text") \
                and not (decl.get("responsible") or {}).get("name"):
            add(DIQQAT, "50", "50-grafa (ishonch bildiruvchi va ishonchnoma) bo'sh", "Графа 50 (доверитель и доверенность) пуста")
        if decl.get("broker") and "899" not in codes:
            add(DIQQAT, "44", "899 (ishonchnoma) 44-grafada yo'q", "899 (доверенность) нет в графе 44")

    # --- joylar soni
    if any(it.get("pkg_type") and not (it.get("places") or it.get("pkg_count")) for it in decl.get("items") or []):
        add(DIQQAT, "6/31", "Qadoq turi bor, lekin yuk joylari soni (6-grafa, 31-grafa «мест») ko'rsatilmagan", "Указан вид упаковки, но нет количества грузовых мест")

    # --- tovar bo'yicha
    for it in decl.get("items") or []:
        box, rbox = f"tovar {it.get('no')}", f"товар {it.get('no')}"
        alt = [c for c in (it.get("hs_alt") or []) if _dig(c) and _dig(c) != _dig(it.get("hs"))]
        if alt:
            add(DIQQAT, "33", f"{box}: hujjatlarda boshqa kod ham bor ({', '.join(alt)}), tanlangan {it.get('hs')}. "
                              "Bu tovar ilgari qaysi kod bilan o'tganini tekshiring — boj va ruxsat hujjatlari farq qilishi mumkin",
                f"{rbox}: в документах указан и другой код ({', '.join(alt)}), выбран {it.get('hs')}. Проверьте, по какому "
                "коду этот товар оформлялся ранее — пошлина и разрешительные документы могут отличаться")
        if it.get("hs") and it.get("hs") == it.get("_hs_ai") and it.get("_hs_conf") is not None and float(it["_hs_conf"]) < 0.8:
            add(DIQQAT, "33", f"{box}: TN VED kodi past ishonch bilan tanlangan ({int(float(it['_hs_conf']) * 100)}%)",
                f"{rbox}: код ТН ВЭД выбран с низкой уверенностью ({int(float(it['_hs_conf']) * 100)}%)")
        try:
            if it.get("gross") and it.get("net") and float(it["gross"]) > 0 and float(it["net"]) / float(it["gross"]) < 0.5:
                add(DIQQAT, "35/38", f"{box}: netto bruttoning yarmidan kam ({it['net']} / {it['gross']}) — og'irliklarni tekshiring",
                    f"{rbox}: нетто меньше половины брутто ({it['net']} / {it['gross']}) — проверьте веса")
        except (TypeError, ValueError, ZeroDivisionError):
            pass
        if imp and str(it.get("origin") or "") in ("", "None"):
            add(DIQQAT, "34", f"{box}: kelib chiqish mamlakati yo'q", f"{rbox}: нет страны происхождения")

    # --- sanalar ketma-ketligi: kontrakt ≤ invoys ≤ transport ≤ deklaratsiya
    cd = _d((decl.get("contract") or {}).get("date"))
    inv = [x for x in ([_d(i.get("date")) for i in (decl.get("invoice") or []) if isinstance(i, dict)] +
                       [_d(d.get("date")) for d in docs if str(d.get("code")) == "220"]) if x]
    tr = [x for x in (_d(d.get("date")) for d in docs if str(d.get("code")) in ("202", "205", "207", "208")) if x]
    if cd and inv and min(inv) < cd:
        add(DIQQAT, "44", f"Invoys sanasi ({min(inv):%d.%m.%Y}) kontraktdan ({cd:%d.%m.%Y}) oldin",
            f"Дата инвойса ({min(inv):%d.%m.%Y}) раньше даты контракта ({cd:%d.%m.%Y})")
    if inv and tr and min(tr) < min(inv):
        add(DIQQAT, "44", f"Transport hujjati sanasi ({min(tr):%d.%m.%Y}) invoysdan ({min(inv):%d.%m.%Y}) oldin — tekshiring",
            f"Дата транспортного документа ({min(tr):%d.%m.%Y}) раньше инвойса ({min(inv):%d.%m.%Y}) — проверьте")
    for d in docs:
        dd = _d(d.get("date"))
        if dd and dd.year < 2000:
            add(XATO, "44", f"{d.get('code')} № {d.get('number')}: sana {d['date']} noto'g'ri", f"{d.get('code')} № {d.get('number')}: неверная дата {d['date']}")
        if str(d.get("code")) not in ("875",) and not str(d.get("number") or "").strip():
            add(DIQQAT, "44", f"{d.get('code')} {d.get('abbr') or ''}: hujjat raqami yo'q", f"{d.get('code')}: нет номера документа")
    seen = {}
    for d in docs:
        k = (str(d.get("code")), str(d.get("number") or "").strip().upper())
        if k[1] and k in seen:
            add(DIQQAT, "44", f"{k[0]} № {k[1]} ikki marta yozilgan", f"{k[0]} № {k[1]} указан дважды")
        seen[k] = 1

    # --- 22-grafa: tovarlar yig'indisi = faktura summasi
    try:
        tot = sum(float(it.get("invoice_value") or 0) for it in decl.get("items") or [])
        ft = float((decl.get("invoice_total") or 0) or 0)
        if ft and abs(tot - ft) > 0.01:
            add(XATO, "22/42", f"Tovarlar summasi ({tot:.2f}) faktura summasidan ({ft:.2f}) farq qiladi",
                f"Сумма по товарам ({tot:.2f}) отличается от фактурной ({ft:.2f})")
    except (TypeError, ValueError):
        pass
