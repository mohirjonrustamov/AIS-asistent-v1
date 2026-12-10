"""ПНД: 2-grafa bo'linishi, joylar soni, 851 xati qoidasi, to'liq yig'ish."""
import pytest

from app import pnd

G2 = ('OU "Samplechem" Main County Parki str.1/Kesklinna 5 Tallin 10111 Эстония "Shenzhen ABC Trading Co Ltd" '
      '1101 Guangshen Building No.1000 Shennan East Road Sample Community Shenzhen Китай')


def test_split_g2_flat_text_does_not_cut_company():
    a, b, c = pnd.split_g2([], G2)
    assert a.endswith("Эстония") and b.startswith('"Shenzhen ABC Trading Co Ltd"') and c == "Shenzhen Китай"
    assert all(len(x) <= 100 for x in (a, b, c))


def test_split_g2_keeps_printed_lines():
    lines = ['OU "Samplechem" Tallin Эстония', '"Shenzhen ABC" Shenzhen', "Китай"]
    assert pnd.split_g2(lines, "") == tuple(lines)


def test_split_g2_many_lines_merge_to_three():
    out = pnd.split_g2(["A", "B", "C", "D", "E"], "")
    assert len(out) == 3 and "".join(out).replace(" ", "") == "ABCDE"


@pytest.mark.parametrize("text,n", [("вес брутто 21762 кг, 18 паллет; Изготовитель", 18), ("мест 12, ящики", 12),
                                    ("Количество: 21 т", 0), ("25 мм шарики", 0)])
def test_pkg_from_text(text, n):
    assert pnd._pkg_from_text(text) == n


@pytest.mark.parametrize("note,keep", [("", False), ("xato bo'lmasin", False), ("БССТ qolsin", True), ("xat qo'shilsin", True),
                                       ("851 ham", True), ("письмо есть", True), ("oddiy ПНД", False), ("bsst xati bilan", True)])
def test_keep_pledge(note, keep):
    assert pnd.keep_pledge(note) is keep


ND = {"blank": "EDD000001", "post": "06006", "date": "2026-11-11", "reg_number": "0000001", "g2": G2,
      "g8": {"name": '"Южное УМГ"', "address": "Бухарская обл.", "okpo": "00000003", "inn": "201234560", "region": "1706242"},
      "g9": {"name": 'АО "Намуна-газ"', "address": "Ташкент", "inn": "201234560", "region": "1726290"},
      "g11": "233", "g15": "156", "g20": {"code": "14", "incoterm": "DAP", "place": "г.Газли", "box": "50"},
      "g22": {"currency": "840", "total": 38304}, "g23": 11974.02, "g24": ["01", "840"], "g25": "30", "g26": "30",
      "g29": "27001", "g30": {"soato": "1706401", "text": "1706401 Buxoro shaxar sanoatchilar kuchasi"},
      "g44": [{"code": "220", "abbr": "ИНВ", "number": "246", "date": "2026-10-08"},
              {"code": "851", "abbr": "БССТ", "number": "Б/Н", "date": "2026-11-11"}],
      "new_docs": [{"code": "417", "abbr": "ССТ", "number": "0001-01", "date": "2026-11-02"}],
      "items": [{"text31": "1) Изделия керамические (предназначены для осушки газа) - 20160 кг; 2) вес брутто 21762 кг, 18 паллет",
                 "pkg_type": "паллет", "line8": "000", "line9": "009", "line10": "/предназначены для осушки газа",
                 "hs": "6909190009", "origin": "156", "gross": 21762, "net": 20160, "invoice_value": 38304,
                 "customs_value": 458652862.08, "qty": 20160, "qty_unit": "кг", "payments": [{"type": "29", "rate": 12}]}]}
C = {"inn": "201234560", "template_json": None, "id": 0, "req_json": None}


def build(note=""):
    import copy
    return pnd.build(copy.deepcopy(ND), C, {"id": 1}, {}, note)


def test_pnd_real_case_matches_accepted():
    d, w = build()
    assert d["exporter"]["name"].endswith("Эстония")
    assert d["financial"].get("okpo") == "00000003"              # 9-grafa OKPO 8-grafadan
    assert d["inspection"]["address"] == "Buxoro shaxar sanoatchilar kuchasi" and d["inspection"]["soato"] == "1706401"
    it = d["items"][0]
    assert it["places"] == 18 and it["pkg_count"] == 18
    assert it.get("extra_desc") is None                          # tavsifdagi matn 10-qatorda takrorlanmaydi


def test_pnd_851_replaced_by_default():
    d, _ = build()
    codes = [x["code"] for x in d["documents"]]
    assert "417" in codes and "851" not in codes


def test_pnd_851_kept_when_note_says():
    d, _ = build("БССТ xati qolsin")
    codes = [x["code"] for x in d["documents"]]
    assert "851" in codes and "417" in codes


def test_pnd_builds_valid_xml():
    import xml.etree.ElementTree as ET
    from gtd.build import build_xml
    d, _ = build()
    d.setdefault("number", "000169")
    ET.fromstring(build_xml(d))
