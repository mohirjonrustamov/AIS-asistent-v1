"""Tekshiruv qoidalari: xatolarni topadi, AIS qabul qilganlarga soxta «XATO» bermaydi."""
import copy

from gtd.build import compute
from gtd.validate import split_idn, validate


def lv(decl):
    return [(m[0], m[1], m[2]) for m in validate(compute(copy.deepcopy(decl)))]


def has(msgs, lvl, box, word=""):
    return any(m[0] == lvl and m[1] == box and word in m[2] for m in msgs)


def test_demo_has_no_xato_except_profile(demo_decl):
    demo_decl.setdefault("declarant", {})["pinfl"] = "30101900000014"
    demo_decl.setdefault("broker", {}).update(inn="301234569", name="TEST BROKER")
    xs = [m for m in lv(demo_decl) if m[0] == "XATO"]
    assert not xs, xs


def test_bad_phone(demo_decl):
    demo_decl.setdefault("declarant", {})["phone"] = "+9989012345675"
    assert has(lv(demo_decl), "XATO", "54", "telefon")


def test_good_phones(demo_decl):
    for ph in ("901234567", "+998 93 355-75-36", "998901234567"):
        demo_decl.setdefault("declarant", {})["phone"] = ph
        assert not has(lv(demo_decl), "XATO", "54", "telefon"), ph


def test_idn_parts_format(demo_decl):
    demo_decl["payment_doc"] = {"payer_inn": "201234560", "bank_inn": "200987650", "P97T1": "26", "P98T1": "0", "number": "200008"}
    m = lv(demo_decl)
    assert has(m, "XATO", "C", "kontrakt turi") and has(m, "XATO", "C", "IDN raqami")


def test_split_idn():
    assert split_idn("200987650201234560260200008") == {"bank_inn": "200987650", "payer_inn": "201234560",
                                                        "P97T1": "26", "P98T1": "02", "number": "00008"}
    assert split_idn("123") is None


def test_hs_alternatives_warn(demo_decl):
    demo_decl["items"][0]["hs_alt"] = ["3824999999"]
    assert has(lv(demo_decl), "DIQQAT", "33", "3824999999")


def test_hs_alt_same_code_ignored(demo_decl):
    demo_decl["items"][0]["hs_alt"] = [demo_decl["items"][0]["hs"]]
    assert not has(lv(demo_decl), "DIQQAT", "33", "boshqa kod")


def test_net_greater_than_gross(demo_decl):
    demo_decl["items"][0]["net"] = demo_decl["items"][0]["gross"] + 10
    assert has(lv(demo_decl), "XATO", "35/38")


def test_bad_hs_rejected(demo_decl):
    import pytest
    demo_decl["items"][0]["hs"] = "84522100"
    with pytest.raises(ValueError, match="10 raqam"):              # 8 raqamli kod XML'ga yetib bormaydi
        lv(demo_decl)


def test_duplicate_document(demo_decl):
    d0 = dict(demo_decl["documents"][0])
    demo_decl["documents"].append(d0)
    assert has(lv(demo_decl), "DIQQAT", "44", "ikki marta")


def test_invoice_before_contract(demo_decl):
    demo_decl["contract"] = {"number": "K-1", "date": "2026-12-01"}
    demo_decl["documents"].append({"code": "220", "abbr": "ИНВ", "number": "1", "date": "2026-11-01"})
    assert has(lv(demo_decl), "DIQQAT", "44", "kontraktdan")


def test_pnd_851_with_cert_is_not_error(demo_decl):
    """Haqiqiy holat: ПНД 851 БССТ bilan qabul qilingan — bu XATO emas."""
    demo_decl.update(decl_kind="ПНД", reg_number="0000001", blank="EDD000001", P115T1="3")
    demo_decl["documents"] += [{"code": "851", "abbr": "БССТ", "number": "Б/Н", "date": demo_decl["date"]},
                               {"code": "417", "abbr": "ССТ", "number": "0001-01", "date": demo_decl["date"]}]
    m = lv(demo_decl)
    assert not has(m, "XATO", "44", "851")


def test_power_of_attorney_expired(demo_decl):
    demo_decl["responsible"] = {"text": "x", "poa_text": "Доверенность № 1 от 01.01.2024 до 31.12.2024"}
    assert has(lv(demo_decl), "XATO", "50", "tugagan")


def test_messages_are_bilingual(demo_decl):
    demo_decl.setdefault("declarant", {})["phone"] = "12"
    for m in lv(demo_decl):
        assert " ‖ " in m[2] or m[1] in ("31",), m       # o'zbekcha ‖ ruscha
