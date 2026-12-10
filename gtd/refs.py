"""Ma'lumotnomalar: hujjat kodlari (44-grafa), BHM tarixi, yig'im shkalasi.

Hammasi namunalardagi va rasmiy manbalardagi qiymatlar. Model xotirasidan kod olinmaydi.
"""
import json
import os
from datetime import date
from decimal import Decimal as D

# 44-grafa: kod -> AIS "Декларант" qisqartmasi (namunalardan olingan)
DOC_ABBR = {
    "202": "СМР",      # CMR
    "205": "АВИА",     # aviayuk xati (AWB)
    "208": "ТТН",      # yuk xati / TTN
    "220": "ИНВ",      # invoys
    "301": "КНТ",      # kontrakt
    "307": "SPES_N",   # spetsifikatsiya
    "417": "ССТ",      # muvofiqlik sertifikati (UZ.SMT-...) — ПНДda НД'dagi 851 o'rniga
    "418": "УЗСТ",     # "Sanoat xavfsizligi" xati (PU-...: sertifikatlash o'rnatilgan joyda)
    "851": "БССТ",     # НД bosqichidagi hujjat (БССТ № ..., НД sanasida) — ПНДda olib tashlanadi
    "701": "СПТИМ",    # kelib chiqish sertifikati
    "804": "ЭкГТД",    # jo'natuvchi davlat eksport deklaratsiyasi
    "811": "ДОГ",      # tashish shartnomasi
    "875": "MXIK",     # MXIK kodi
    "899": "ДРГДОК",   # boshqa hujjat (ishonchnoma)
    "904": "МЕТОД",    # bojxona qiymatini aniqlash usuli
}

# BHM (bazaviy hisoblash miqdori), so'mda: (amal qila boshlagan sana, qiymat)
BRV_HISTORY = [
    (date(2024, 10, 1), D("375000")),
    (date(2025, 8, 1), D("412000")),
    (date(2026, 9, 1), D("440000")),
]

# Bojxona rasmiylashtiruvi uchun yig'im (VMQ-55, 31.01.2025, 1-a band, 01.01.2026 dan)
# (bojxona qiymati USD dagi yuqori chegara, BHM soni)
FEE_SCALE = [
    (D("10000"), D("1")),
    (D("20000"), D("1.5")),
    (D("40000"), D("2.5")),
    (D("60000"), D("4")),
    (D("100000"), D("7")),
    (D("200000"), D("10")),
    (D("500000"), D("15")),
    (D("1000000"), D("20")),
    (None, D("25")),
]

# 20-grafa, 1-kichik grafa: yetkazib berish sharti (AIS «Справочник условия поставок»)
# 01 namunadan (EXW); 03–14 AIS skrinidan. 02 va 15+ hali tasdiqlanmagan.
INCOTERM_CODE = {
    "EXW": "01", "FAS": "03", "FOB": "04", "CFR": "05", "CIF": "06", "CPT": "07",
    "CIP": "08", "DAF": "09", "DES": "10", "DEQ": "11", "DDU": "12", "DDP": "13", "DAP": "14",
}

# 20-grafa, 3-kichik grafa: hisob-kitob shakli (AIS «Форма расчетов») -> P53T1
PAYMENT_FORM = {
    "10": "Предоплата", "20": "Аккредитив", "30": "Гарантия банка", "40": "Инкассо",
    "50": "По факту импорта", "60": "По консигнации", "70": "Бартерная операция",
    "80": "Поставка на безвозмездной основе",
}

# 20-grafa, 4-kichik grafa: jo'natish shakli (AIS «Форма отправки») -> P241T1
SHIPMENT_FORM = {
    "01": "Tovarni kontrakt tuzgan shaxsning o'zi jo'natadi",
    "02": "Tovarni kontrakt tuzgan shaxs emas, boshqa shaxs jo'natadi",
}

# DAP/DDP va boshqa D-shartlarda statistik qiymatdan ayiriladigan ichki yo'lkira (USD), odatiy
INLAND_DEFAULT_USD = 300

# Transport turi (25/26-grafa) -> 18/21-grafa yozuvi
TRANSPORT_WORD = {"30": "АВТО", "40": "АВИА", "20": "ЖД", "10": "МОРЕ"}


TARIF_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tarif.json")


def load_tarif() -> dict:
    """TIF TN kodi -> {"rate": boj %, "source": qayerdan olingan}. O'z deklaratsiyalaringizdan yig'iladi."""
    if not os.path.exists(TARIF_PATH):
        return {}
    return json.load(open(TARIF_PATH, encoding="utf-8"))


def brv_on(d: date) -> D:
    val = None
    for start, v in BRV_HISTORY:
        if d >= start:
            val = v
    if val is None:
        raise ValueError(f"{d} sanasi uchun BHM ma'lumotnomada yo'q")
    return val


def fee_multiplier(customs_value_usd: D) -> D:
    for limit, mult in FEE_SCALE:
        if limit is None or customs_value_usd <= limit:
            return mult
    raise AssertionError
