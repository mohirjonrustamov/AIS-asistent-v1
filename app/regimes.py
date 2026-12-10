"""Bojxona rejimlari katalogi — 2773-son yo'riqnoma (BYDni to'ldirish tartibi) asosida.

Manba: lex.uz/docs/-2924955 (joriy tahrir). Har bir rejim uchun: yo'nalish (1-grafa), rejim kodi,
yo'riqnoma bobi va bandlari, deklarant to'ldiradigan grafalar va 44-grafada ko'rsatiladigan hujjatlar
(12-ilova — hujjatlar tasniflagichi kodlari bilan).

Hujjat darajalari:
  "m" — majburiy (yo'riqnomaga ko'ra har doim kerak);
  "s" — shartli (shart bajarilganda kerak; shart matni ko'rsatiladi).
"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
KB = os.path.join(HERE, "kb2773")


def _load(name, default):
    try:
        return json.load(open(os.path.join(KB, name), encoding="utf-8"))
    except Exception:
        return default


BOBLAR = _load("boblar.json", {})
BOBLAR_RU = _load("boblar_ru.json", {})
KODEKS, KODEKS_RU = {}, {}
try:
    KODEKS = json.load(open(os.path.join(HERE, "kb_kodeks", "moddalar.json"), encoding="utf-8"))
except Exception:
    pass
try:
    KODEKS_RU = json.load(open(os.path.join(HERE, "kb_kodeks", "moddalar_ru.json"), encoding="utf-8"))
except Exception:
    pass

# Bojxona kodeksi (O'RQ-400, lex.uz/docs/-2876354): rejim boblari moddalari
KODEKS_REJIM = {
    "EK10": (29, 31), "EK11": (32, 35), "EK12": (36, 41), "EK61": (42, 54), "IM40": (55, 57), "ND40": (55, 57),
    "IM40PND": (55, 57), "IM41": (58, 60), "IM42": (61, 69), "IM51": (70, 82), "IM70": (83, 89), "IM74": (90, 99),
    "IM73": (100, 105), "EK73": (100, 105), "IM71": (106, 112), "EK71": (106, 112), "IM72": (113, 115),
    "EK72": (113, 115), "TR80": (116, 120), "IM76": (121, 127), "IM75": (128, 131),
}
# Har bir deklaratsiya uchun asosiy moddalar: BYD, hujjatlar, НД, bojxona qiymati, to'lovlar, kelib chiqish
KODEKS_CORE = [25, 26, 27, 28, 255, 258, 263, 269, 322, 323, 324, 326, 358, 359, 360]
KODEKS_IM = [301, 302, 303, 304, 305, 306]
KODEKS_EK = [315, 316, 317]
DOCS44 = {d["n"]: d for d in _load("docs44.json", [])}

# ---------------------------------------------------------------- hujjatlar (slotlar)
# key: (44-grafa kodi/kodlari, UZ nomi, RU nomi, kompaniya yacheykasidagi mos tur yoki None)
D = {
    "inv":    ("220 INV", "Invoys (hisob-faktura)", "Инвойс (счёт-фактура)", None),
    "trans":  ("202 SMR / 207 SMGS / 205 AVIA / 203 KNSM", "Transport hujjati: CMR, temir yo'l (SMGS), avia-yuk xati yoki konosament",
               "Транспортный документ: CMR, ж/д (СМГС), авианакладная или коносамент", None),
    "pl":     ("222 UPLIST", "O'rov varag'i (packing list)", "Упаковочный лист (packing list)", None),
    "knt":    ("301 KNT", "Tashqi savdo kontrakti (shartnoma)", "Внешнеторговый контракт", "contract"),
    "spec":   ("307 SPES_N / 302 DOP", "Kontrakt spetsifikatsiyasi yoki qo'shimcha kelishuv", "Спецификация или доп. соглашение к контракту", "spec"),
    "knt_tr": ("305 KNT_TR / 306 IDN_TR", "Norezident tashuvchi bilan transport shartnomasi (va uning yagona elektron tizimdagi ID raqami)",
               "Договор перевозки с перевозчиком-нерезидентом (и его ID в единой электронной системе)", None),
    "coo_im": ("701 SPTIM", "Kelib chiqish sertifikati (СТ-1, EAEU, Form A va h.k.)", "Сертификат происхождения (СТ-1, ЕАЭС, Form A и др.)", "cert"),
    "coo_ek": ("702 SPTEK", "Kelib chiqish sertifikati (eksport)", "Сертификат происхождения (экспорт)", "cert"),
    "sst":    ("417 SST / 441 MTD", "Muvofiqlik sertifikati yoki muvofiqlik deklaratsiyasi", "Сертификат или декларация соответствия", "cert"),
    "bsst":   ("851 BSST", "Sertifikatlash majburiy emasligini tasdiqlovchi hujjat", "Документ о неприменении обязательной сертификации", "cert"),
    "uzst":   ("418 UZST", "Uskuna yig'ilib sinovdan o'tgach sertifikatlash xati", "Письмо органа по сертификации (после сборки и испытаний оборудования)", "cert"),
    "fito":   ("419 FTSS / 410 KRNR", "Fitosanitar sertifikat / karantin ruxsatnomasi", "Фитосанитарный сертификат / карантинное разрешение", "cert"),
    "vet":    ("404 VTRS / 426 VTRR", "Veterinariya sertifikati / ruxsatnomasi", "Ветеринарный сертификат / разрешение", "cert"),
    "sez":    ("406 SEZ", "Sanitariya-epidemiologiya xulosasi", "Санитарно-эпидемиологическое заключение", "cert"),
    "lic":    ("101 LITSENZIYA", "Litsenziya", "Лицензия", "cert"),
    "perm":   ("4xx", "Vakolatli organ ruxsatnomasi (dori, kimyo, kriptografiya, YuCh va h.k.)",
               "Разрешение уполномоченного органа (лекарства, химия, криптография, ВЧ и др.)", "cert"),
    "lgt":    ("6XX / 729", "Bojxona to'lovlari imtiyozini tasdiqlovchi hujjat", "Документ, подтверждающий льготу по таможенным платежам", None),
    "ipreg":  ("502 SvIPBYUL", "YaTT guvohnomasi (deklarant yakka tadbirkor bo'lsa)", "Свидетельство ИП (если декларант — ИП)", "other"),
    "poa":    ("50-grafa / C-4", "Ishonchnoma yoki broker bilan shartnoma", "Доверенность или договор с брокером", "poa"),
    "prev":   ("40-grafa", "Avvalgi BYD (yoki tranzit deklaratsiyasi / MDP)", "Предшествующая ГТД (или транзитная декларация / МДП)", None),
    "td":     ("40-grafa: TD / MDP / KKDG", "Tranzit deklaratsiyasi (yoki MDP kitobchasi)", "Транзитная декларация (или книжка МДП)", None),
    "lease":  ("303 DGARND", "Ijara shartnomasi", "Договор аренды", None),
    "whs":    ("809 DXR", "Ombor egasi bilan shartnoma (bitim)", "Договор с владельцем склада", None),
    "fwhs":   ("810 DSVSK", "Erkin ombor egasi bilan shartnoma", "Договор с владельцем свободного склада", None),
    "zay74":  ("816 ZAYAV74 / 801 BGRN", "Ombor maqomi bo'lmagan joyga joylash arizasi va to'lovlar ta'minoti hujjati",
               "Заявление о размещении вне склада и документ об обеспечении платежей", None),
    "raz51":  ("834 RAZ51", "Bojxona hududida qayta ishlashga ruxsatnoma", "Разрешение на переработку на таможенной территории", None),
    "raz61":  ("835 RAZ61", "Bojxona hududidan tashqarida qayta ishlashga ruxsatnoma", "Разрешение на переработку вне таможенной территории", None),
    "akt75":  ("817 AKT75", "Davlat foydasiga topshirish dalolatnomasi", "Акт передачи товаров в пользу государства", None),
    "akt76":  ("818 AKT76", "Yo'q qilish dalolatnomasi", "Акт уничтожения товаров", None),
    "exkx":   ("439 EXKX", "Ekologiya organining yo'q qilish imkoniyati to'g'risidagi xulosasi", "Заключение экологического органа о возможности уничтожения", None),
    "dpr":    ("808 DPR", "Yuk tashish bitimi", "Договор перевозки груза", None),
    "dlic":   ("49-grafa", "Boj olinmaydigan savdo do'koni litsenziyasi", "Лицензия магазина беспошлинной торговли", None),
    "sprrs":  ("304 SPRRS", "Hisob-kitoblar to'g'risida ma'lumotnoma", "Справка о расчётах", None),
    "dgk":    ("821 DGK", "Komissiya (xizmat) shartnomasi: eksportyor — yuk jo'natuvchi", "Договор комиссии: экспортёр — грузоотправитель", None),
    "eno":    ("427 ENO / 428 MBR", "Eksport nazorati ruxsatnomasi / madaniy boylik sertifikati", "Разрешение экспортного контроля / сертификат на культурные ценности", None),
    "nd":     ("—", "To'liq bo'lmagan BYD (НД) — ro'yxat raqami", "Неполная ГТД (НД) — регистрационный номер", None),
}

# Umumiy shartlar matni (UZ, RU)
C = {
    "pl":    ("yuk bir necha joyda yoki turli tovarlardan iborat bo'lsa", "если груз в нескольких местах или разнородный"),
    "spec":  ("kontrakt spetsifikatsiya yoki qo'shimcha kelishuv asosida bajarilsa", "если поставка идёт по спецификации или доп. соглашению"),
    "knt_tr": ("yukni norezident tashuvchi olib kelgan bo'lsa", "если груз перевёз перевозчик-нерезидент"),
    "coo":   ("imtiyozli (preferensial) boj stavkasi qo'llanilsa", "если применяется преференциальная ставка пошлины"),
    "sst":   ("tovar majburiy sertifikatlanadigan bo'lsa (texnik reglamentlar)", "если товар подлежит обязательной сертификации"),
    "fito":  ("o'simlik mahsulotlari, yog'och, urug' va h.k. uchun", "для растительной продукции, древесины, семян и т.п."),
    "vet":   ("hayvon mahsulotlari, yem, hayvonlar uchun", "для продукции животного происхождения, кормов, животных"),
    "sez":   ("oziq-ovqat, kosmetika, bolalar tovarlari va h.k. uchun", "для пищевых продуктов, косметики, детских товаров и т.п."),
    "lic":   ("litsenziyalanadigan tovarlar uchun", "для лицензируемых товаров"),
    "perm":  ("qonunchilikda ruxsatnoma talab qilingan tovarlar uchun", "для товаров, требующих разрешения по законодательству"),
    "lgt":   ("to'lovlardan imtiyoz (ozod etish) qo'llanilsa", "если применяется льгота (освобождение) по платежам"),
    "ip":    ("deklarant yakka tartibdagi tadbirkor bo'lsa", "если декларант — индивидуальный предприниматель"),
    "poa":   ("BYDni broker yoki ishonchli shaxs taqdim etsa", "если ГТД подаёт брокер или доверенное лицо"),
    "td":    ("yuk ichki postga tranzit (MDP, TD) bilan kelgan bo'lsa — 40-grafa", "если груз доставлен на внутренний пост по транзиту (МДП, ТД) — графа 40"),
    "lease": ("tovar ijaraga olingan bo'lsa", "если товар взят в аренду"),
    "zay74": ("tovar ombor maqomi bo'lmagan bino yoki maydonga joylansa", "если товар размещается вне склада со статусом"),
    "sprrs": ("hisob-kitoblar bo'yicha talab qilinganda", "если требуется по расчётам"),
    "dgk":   ("eksport komissioner orqali bo'lsa", "если экспорт через комиссионера"),
    "eno":   ("eksport nazorati yoki madaniy boylik bo'lgan tovarlar uchun", "для товаров экспортного контроля или культурных ценностей"),
    "exkx":  ("yo'q qilish ekologik xavfli bo'lsa", "если уничтожение экологически значимо"),
    "knt74": ("tovar keyinchalik tashqi savdo kontrakti asosida sotilsa (9, 11, 24-grafalar)",
              "если товар будет продан по внешнеторговому контракту (графы 9, 11, 24)"),
}


def _m(k):
    return {"key": k, "lvl": "m"}


def _s(k, cond):
    return {"key": k, "lvl": "s", "cond": C[cond]}


IMPORT_DOCS = [_m("inv"), _m("trans"), _m("knt"), _s("pl", "pl"), _s("spec", "spec"), _s("td", "td"),
               _s("knt_tr", "knt_tr"), _s("coo_im", "coo"), _s("sst", "sst"), _s("fito", "fito"), _s("vet", "vet"),
               _s("sez", "sez"), _s("lic", "lic"), _s("perm", "perm"), _s("lgt", "lgt"), _s("ipreg", "ip"), _s("poa", "poa")]
EXPORT_DOCS = [_m("inv"), _m("trans"), _m("knt"), _s("pl", "pl"), _s("spec", "spec"), _s("coo_ek", "coo"),
               _s("fito", "fito"), _s("vet", "vet"), _s("lic", "lic"), _s("eno", "eno"), _s("sprrs", "sprrs"),
               _s("dgk", "dgk"), _s("ipreg", "ip"), _s("poa", "poa")]


def _plus(base, *extra, drop=()):
    keys = {e["key"] for e in extra}
    return [d for d in base if d["key"] not in keys and d["key"] not in drop] + list(extra)


# Qo'shimcha kiritiladigan ma'lumotlar (fayl emas)
F_DEADLINE = {"key": "deadline", "type": "date", "uz": "Majburiyat muddati (50-grafa: qaytarib olib chiqish / boshqa rejimga o'tkazish sanasi)",
              "ru": "Срок обязательства (графа 50: дата вывоза / перевода в другой режим)"}
F_PREV = {"key": "prev_no", "type": "text", "uz": "Avvalgi BYD raqami (40-grafa), masalan 26006/13.11.2026/0012345",
          "ru": "Номер предшествующей ГТД (графа 40), напр. 26006/13.11.2026/0012345"}
F_ND = {"key": "nd_no", "type": "text", "uz": "To'liq bo'lmagan BYD (НД) ro'yxat raqami", "ru": "Рег. номер неполной ГТД (НД)"}
F_905 = {"key": "store_reason", "type": "select", "uz": "Saqlash sababi (44-grafa, 905 kodi)", "ru": "Причина хранения (графа 44, код 905)",
         "options": [("001", "sertifikat olish", "получение сертификата"), ("002", "ruxsatnoma / litsenziya olish", "получение разрешения / лицензии"),
                     ("003", "to'lov imtiyozini olish", "получение льготы по платежам"), ("004", "shartnoma bilan bog'liq", "связано с договором"),
                     ("005", "mablag' yo'qligi", "отсутствие средств"), ("006", "qaytarib olib chiqish kutilmoqda", "ожидается обратный вывоз"),
                     ("007", "boshqa shaxsga o'tkazish kutilmoqda", "ожидается передача другому лицу"), ("008", "taqiq qo'yilgan", "наложен запрет")]}
F_WHLIC = {"key": "wh_license", "type": "text", "uz": "Ombor litsenziyasi raqami va sanasi (49-grafa)", "ru": "Номер и дата лицензии склада (графа 49)"}
F_ND_DATE = {"key": "full_due", "type": "date", "uz": "To'liq BYDni taqdim etish muddati (50-grafa)", "ru": "Срок подачи полной ГТД (графа 50)"}
F_RESP = {"key": "resp_person", "type": "text", "uz": "Hujjatlar uchun javobgar shaxs: F.I.Sh., lavozimi, JSHSHIR (50-grafa)",
          "ru": "Ответственное лицо: ФИО, должность, ПИНФЛ (графа 50)"}

# ---------------------------------------------------------------- rejimlar
# group: im (olib kirish), ek (olib chiqish), tr (tranzit), sp (maxsus)
REGIMES = [
    {"key": "IM40", "dir": "IM", "code": "40", "group": "im", "bob": "5", "bands": "23–25",
     "uz": "Erkin muomalaga chiqarish (import)", "ru": "Выпуск для свободного обращения (импорт)",
     "hint_uz": "Tovar O'zbekistonda qoladi, barcha to'lovlar to'lanadi.", "hint_ru": "Товар остаётся в Узбекистане, уплачиваются все платежи.",
     "docs": IMPORT_DOCS, "fields": [], "xml": "full"},
    {"key": "ND40", "dir": "ND", "code": "40", "group": "im", "bob": "191", "bands": "881–882",
     "uz": "To'liq bo'lmagan BYD (НД) — import, shartli chiqarish", "ru": "Неполная ГТД (НД) — импорт, условный выпуск",
     "hint_uz": "Sertifikat hali yo'q: tovar shartli chiqariladi, keyin ПНД topshiriladi.",
     "hint_ru": "Сертификата ещё нет: условный выпуск, затем подаётся ПНД.",
     "docs": _plus(IMPORT_DOCS, drop=("sst",)), "fields": [], "xml": "beta"},
    {"key": "IM40PND", "dir": "IM", "code": "40", "group": "im", "bob": "191", "bands": "883–884",
     "uz": "НД bo'yicha to'liq BYD (ПНД)", "ru": "Полная ГТД по НД (ПНД)",
     "hint_uz": "НД dan keyin: sertifikat (417 ССТ yoki 418) bilan to'liq deklaratsiya.",
     "hint_ru": "После НД: полная декларация с сертификатом (417 ССТ или 418).",
     "docs": _plus(IMPORT_DOCS, {"key": "sst", "lvl": "m"}, {"key": "nd", "lvl": "m"}), "fields": [F_ND], "xml": "full"},
    {"key": "IM41", "dir": "IM", "code": "41", "group": "im", "bob": "7", "bands": "29–31",
     "uz": "Reimport", "ru": "Реимпорт",
     "hint_uz": "Avval eksport qilingan O'zbekiston tovari qaytib kelmoqda.", "hint_ru": "Ранее вывезенный узбекский товар возвращается.",
     "docs": _plus(IMPORT_DOCS, {"key": "prev", "lvl": "m"}), "fields": [F_PREV], "xml": "beta"},
    {"key": "IM42", "dir": "IM", "code": "42", "group": "im", "bob": "8", "bands": "32–34",
     "uz": "Vaqtinchalik olib kirish", "ru": "Временный ввоз",
     "hint_uz": "Tovar muddatga olib kiriladi va qaytib chiqariladi; to'lovlar shartli hisoblanadi (UN).",
     "hint_ru": "Ввоз на срок с последующим вывозом; платежи начисляются условно (UN).",
     "docs": _plus(IMPORT_DOCS, _s("lease", "lease")), "fields": [F_DEADLINE], "xml": "beta"},
    {"key": "IM51", "dir": "IM", "code": "51", "group": "im", "bob": "16", "bands": "76–78",
     "uz": "Bojxona hududida qayta ishlash", "ru": "Переработка на таможенной территории",
     "hint_uz": "Xomashyo qayta ishlash uchun olib kiriladi.", "hint_ru": "Сырьё ввозится для переработки.",
     "docs": _plus(IMPORT_DOCS, {"key": "raz51", "lvl": "m"}), "fields": [F_DEADLINE], "xml": "beta"},
    {"key": "IM70", "dir": "IM", "code": "70", "group": "im", "bob": "10", "bands": "40–42",
     "uz": "Vaqtincha saqlash", "ru": "Временное хранение",
     "hint_uz": "Tovar omborda saqlanadi, keyin boshqa rejimga o'tkaziladi.", "hint_ru": "Товар хранится на складе, затем переводится в другой режим.",
     "docs": [_m("inv"), _m("trans"), {"key": "whs", "lvl": "m"}, _s("pl", "pl"), _s("poa", "poa")],
     "fields": [F_905, F_WHLIC, F_DEADLINE], "xml": "beta"},
    {"key": "IM74", "dir": "IM", "code": "74", "group": "im", "bob": "11", "bands": "43–45",
     "uz": "Bojxona ombori", "ru": "Таможенный склад",
     "hint_uz": "Tovar to'lovlarsiz bojxona omborida saqlanadi.", "hint_ru": "Товар хранится на таможенном складе без уплаты платежей.",
     "docs": [_m("inv"), _m("trans"), {"key": "whs", "lvl": "m"}, _s("knt", "knt74"), _s("pl", "pl"), _s("zay74", "zay74"), _s("poa", "poa")],
     "fields": [F_905, F_WHLIC, F_DEADLINE], "xml": "beta"},
    {"key": "IM71", "dir": "IM", "code": "71", "group": "sp", "bob": "12", "bands": "49–51",
     "uz": "Erkin bojxona zonasi (chet el tovari)", "ru": "Свободная таможенная зона (иностранный товар)",
     "hint_uz": "Chet el tovari EIZ/EBZ hududiga joylashtiriladi.", "hint_ru": "Иностранный товар помещается в СЭЗ/СТЗ.",
     "docs": IMPORT_DOCS, "fields": [], "xml": "beta"},
    {"key": "EK71", "dir": "EK", "code": "71", "group": "sp", "bob": "12", "bands": "46–48",
     "uz": "Erkin bojxona zonasi (O'zbekiston tovari)", "ru": "Свободная таможенная зона (узбекский товар)",
     "hint_uz": "O'zbekiston tovari EBZ hududiga joylashtiriladi.", "hint_ru": "Узбекский товар помещается в СТЗ.",
     "docs": EXPORT_DOCS, "fields": [], "xml": "beta"},
    {"key": "IM73", "dir": "IM", "code": "73", "group": "sp", "bob": "13", "bands": "60–62",
     "uz": "Erkin ombor (chet el tovari)", "ru": "Свободный склад (иностранный товар)",
     "hint_uz": "", "hint_ru": "", "docs": _plus(IMPORT_DOCS, {"key": "fwhs", "lvl": "m"}), "fields": [F_WHLIC], "xml": "beta"},
    {"key": "EK73", "dir": "EK", "code": "73", "group": "sp", "bob": "13", "bands": "57–59",
     "uz": "Erkin ombor (O'zbekiston tovari)", "ru": "Свободный склад (узбекский товар)",
     "hint_uz": "", "hint_ru": "", "docs": _plus(EXPORT_DOCS, {"key": "fwhs", "lvl": "m"}), "fields": [], "xml": "beta"},
    {"key": "IM72", "dir": "IM", "code": "72", "group": "sp", "bob": "14", "bands": "66, 68",
     "uz": "Boj olinmaydigan savdo (chet el tovari)", "ru": "Беспошлинная торговля (иностранный товар)",
     "hint_uz": "", "hint_ru": "", "docs": _plus(IMPORT_DOCS, {"key": "dlic", "lvl": "m"}), "fields": [F_WHLIC], "xml": "beta"},
    {"key": "EK72", "dir": "EK", "code": "72", "group": "sp", "bob": "14", "bands": "67–68",
     "uz": "Boj olinmaydigan savdo (O'zbekiston tovari)", "ru": "Беспошлинная торговля (узбекский товар)",
     "hint_uz": "", "hint_ru": "", "docs": _plus(EXPORT_DOCS, {"key": "dlic", "lvl": "m"}), "fields": [F_WHLIC], "xml": "beta"},
    {"key": "EK10", "dir": "EK", "code": "10", "group": "ek", "bob": "4", "bands": "20–22",
     "uz": "Eksport", "ru": "Экспорт",
     "hint_uz": "O'zbekiston tovari qaytarmaslik sharti bilan olib chiqiladi.", "hint_ru": "Узбекский товар вывозится без обязательства ввоза.",
     "docs": EXPORT_DOCS, "fields": [], "xml": "beta"},
    {"key": "EK11", "dir": "EK", "code": "11", "group": "ek", "bob": "6", "bands": "26–28",
     "uz": "Reeksport", "ru": "Реэкспорт",
     "hint_uz": "Avval olib kirilgan chet el tovari qaytarib olib chiqiladi.", "hint_ru": "Ранее ввезённый иностранный товар вывозится обратно.",
     "docs": _plus(EXPORT_DOCS, {"key": "prev", "lvl": "m"}), "fields": [F_PREV], "xml": "beta"},
    {"key": "EK12", "dir": "EK", "code": "12", "group": "ek", "bob": "9", "bands": "36–38",
     "uz": "Vaqtinchalik olib chiqish", "ru": "Временный вывоз",
     "hint_uz": "Tovar muddatga olib chiqiladi va qaytib keladi.", "hint_ru": "Вывоз на срок с последующим возвратом.",
     "docs": _plus(EXPORT_DOCS, _s("lease", "lease")), "fields": [F_DEADLINE], "xml": "beta"},
    {"key": "EK61", "dir": "EK", "code": "61", "group": "ek", "bob": "15", "bands": "69–71",
     "uz": "Bojxona hududidan tashqarida qayta ishlash", "ru": "Переработка вне таможенной территории",
     "hint_uz": "Tovar chet elda qayta ishlash uchun olib chiqiladi.", "hint_ru": "Товар вывозится для переработки за рубежом.",
     "docs": _plus(EXPORT_DOCS, {"key": "raz61", "lvl": "m"}), "fields": [F_DEADLINE], "xml": "beta"},
    {"key": "TR80", "dir": "TR", "code": "80", "group": "tr", "bob": "19", "bands": "87–88",
     "uz": "Bojxona tranziti", "ru": "Таможенный транзит",
     "hint_uz": "Tovar bojxona nazorati ostida tashiladi.", "hint_ru": "Перевозка товара под таможенным контролем.",
     "docs": [_m("inv"), _m("trans"), {"key": "dpr", "lvl": "m"}, _s("pl", "pl"), _s("perm", "perm"), _s("poa", "poa")],
     "fields": [], "xml": "beta"},
    {"key": "IM75", "dir": "IM", "code": "75", "group": "sp", "bob": "17", "bands": "82, 84",
     "uz": "Davlat foydasiga voz kechish", "ru": "Отказ в пользу государства",
     "hint_uz": "", "hint_ru": "", "docs": [_m("inv"), _m("trans"), {"key": "akt75", "lvl": "m"}, _s("prev", "td"), _s("poa", "poa")],
     "fields": [F_PREV], "xml": "beta"},
    {"key": "IM76", "dir": "IM", "code": "76", "group": "sp", "bob": "18", "bands": "85–86",
     "uz": "Yo'q qilish", "ru": "Уничтожение",
     "hint_uz": "", "hint_ru": "", "docs": [_m("inv"), _m("trans"), {"key": "akt76", "lvl": "m"}, _s("exkx", "exkx"), _s("poa", "poa")],
     "fields": [F_PREV], "xml": "beta"},
]
BY_KEY = {r["key"]: r for r in REGIMES}
GROUPS = [("im", "Olib kirish", "Ввоз"), ("ek", "Olib chiqish", "Вывоз"), ("tr", "Tranzit", "Транзит"),
          ("sp", "Maxsus rejimlar", "Специальные режимы")]
DIR_RU = {"IM": "ИМ", "EK": "ЭК", "TR": "ТР", "ND": "НД"}


def doc_info(key):
    code, uz, ru, ckind = D[key]
    return {"key": key, "code": code, "uz": uz, "ru": ru, "ckind": ckind}


def regime(key):
    r = BY_KEY.get(key)
    if not r:
        return None
    out = dict(r)
    out["docs"] = [{**doc_info(d["key"]), "lvl": d["lvl"], "cond": d.get("cond")} for d in r["docs"]]
    out["grafas"] = grafas(r)
    return out


def grafas(r):
    """Deklarant to'ldiradigan grafalar ro'yxati — yo'riqnoma matnidan."""
    if r["key"] in ("ND40", "IM40PND"):     # 191-bob: 5-bob talablari bo'yicha
        r = BY_KEY["IM40"]
    t = (BOBLAR.get(r["bob"]) or {}).get("text", "")
    first = r["bands"].split("–")[0].split(",")[0].strip()
    m = re.search(rf"(?m)^{first}\..*?grafalari toʻldiriladi:\s*([^\n]+)", t)
    if not m:
        m = re.search(r"grafalari toʻldiriladi:\s*([^\n]+)", t)
    return m.group(1).rstrip(".") if m else ""


def template_key(tmpl):
    """Shablon (parse_xml natijasi) qaysi rejimga tegishli: IM40, IM40PND, EK10 ..."""
    if not tmpl:
        return None
    d = {"ИМ": "IM", "ЭК": "EK", "ТР": "TR", "НД": "ND", "IM": "IM", "EK": "EK", "TR": "TR", "ND": "ND"}.get(
        (tmpl.get("regime") or "").strip().upper(), (tmpl.get("regime") or "").strip())
    k = f"{d}{(tmpl.get('procedure') or '').strip()}"
    if (tmpl.get("decl_kind") or "").strip().upper() in ("ПНД", "PND"):
        k += "PND"
    return k


def kodeks_articles(key):
    r = BY_KEY.get(key)
    if not r:
        return []
    a, b = KODEKS_REJIM.get(key, (0, -1))
    nums = list(range(a, b + 1))
    if r["dir"] in ("IM", "ND"):
        nums += KODEKS_IM
    elif r["dir"] == "EK":
        nums += KODEKS_EK
    return nums


def kodeks_text(key, limit=40000):
    """AI uchun Bojxona kodeksi moddalari: rejim bobi + qiymat + umumiy BYD qoidalari."""
    out = []
    for n in kodeks_articles(key) + KODEKS_CORE:
        m = KODEKS.get(str(n))
        if m:
            out.append(m["title"] + "\n" + m["text"])
    t = "\n\n".join(out)
    return ("O'ZBEKISTON RESPUBLIKASI BOJXONA KODEKSI (joriy tahrir, lex.uz) — tegishli moddalar:\n" + t[:limit]) if t else ""


def rules_text(key, limit=24000):
    """AI uchun: shu rejim bobining matni (IM40 uchun asosiy qoidalar allaqachon promptda)."""
    r = BY_KEY.get(key)
    if not r:
        return ""
    parts = []
    if key != "IM40":
        t = (BOBLAR.get(r["bob"]) or {}).get("text", "")
        head = (BOBLAR.get(r["bob"]) or {}).get("title", "")
        parts.append(f"2773-son yo'riqnoma — {head}\n{t[:limit]}")
    k = kodeks_text(key)
    if k:
        parts.append(k)
    return "\n\n".join(parts)


def checklist_text(key, lang="uz"):
    """Mijozga yuborish uchun hujjatlar ro'yxati (oddiy matn)."""
    r = regime(key)
    if not r:
        return ""
    ru = lang == "ru"
    lines = [("Для оформления ГТД — режим: " if ru else "BYD rasmiylashtirish uchun — rejim: ") +
             f"{DIR_RU.get(r['dir'], r['dir']) if ru else r['dir']} {r['code']} — {r['ru'] if ru else r['uz']}", ""]
    lines.append("Обязательно:" if ru else "Majburiy hujjatlar:")
    for d in r["docs"]:
        if d["lvl"] == "m":
            lines.append(f"• {d['ru'] if ru else d['uz']} ({d['code']})")
    opt = [d for d in r["docs"] if d["lvl"] == "s"]
    if opt:
        lines += ["", "При необходимости:" if ru else "Kerak bo'lsa:"]
        for d in opt:
            cond = (d["cond"][1] if ru else d["cond"][0]) if d.get("cond") else ""
            lines.append(f"• {d['ru'] if ru else d['uz']} — {cond}")
    for f in r["fields"]:
        lines.append(("Также укажите: " if ru else "Shuningdek: ") + (f["ru"] if ru else f["uz"]))
    lines += ["", ("Основание: Инструкция рег. № 2773, глава " if ru else "Asos: 2773-son yo'riqnoma, ") +
              (f"{r['bob']}, п. {r['bands']}" if ru else f"{r['bob']}-bob, {r['bands']}-bandlar")]
    return "\n".join(lines)
