"""XML yasash: AIS formati, sanalar, C-grafa, 31-grafa, 46-grafa."""
import copy
import re
import xml.etree.ElementTree as ET

import pytest

from gtd.build import BOX31_LIMIT, box31, build_xml, compute


def tags(x):
    root = ET.fromstring(x)
    out = {}
    for e in root.iter():
        out.setdefault(e.tag, []).append((e.text or "").strip())
    return root, out


def test_root_and_encoding(demo_decl):
    x = build_xml(demo_decl)
    root, t = tags(x)
    assert root.tag == "GTD_eCopy_DefEdFormat"            # AIS qabul qiladigan ildiz
    assert x.lstrip().startswith("<?xml")


def test_dates_are_iso(demo_decl):
    """YuklaGo xatosi: DD.MM.YYYY AIS'da oy-kun almashadi. Bizda doim YYYY-MM-DD."""
    _, t = tags(build_xml(demo_decl))
    for tag in ("P20T1", "P85T1"):
        for v in t.get(tag, []):
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", v), (tag, v)
    for v in t.get("P8T9", []):
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", v), v


@pytest.mark.parametrize("idn,parts", [
    ("200987650201234560260200008", ("201234560", "26", "02", "00008", "200987650")),
    ("200987650 201234560 26 02 00008", ("201234560", "26", "02", "00008", "200987650")),
])
def test_idn_split(demo_decl, idn, parts):
    demo_decl["payment_doc"] = {"idn": idn, "P98T1": "0", "number": "200008"}   # AI noto'g'ri bo'lsa ham IDN ustun
    _, t = tags(build_xml(demo_decl))
    got = (t["P96T1"][0], t["P97T1"][0], t["P98T1"][0], t["P99T1"][0], t["P116T1"][0])
    assert got == parts


def test_box31_limit_keeps_tail(demo_decl):
    d = compute(copy.deepcopy(demo_decl))
    it = dict(d["items"][0], description="Очень длинное описание товара " * 40, places=21, pkg_count=21, pkg_type="паллет")
    txt = box31(d, it)
    assert len(txt.replace("\n", "\r\n")) <= BOX31_LIMIT
    assert "Общее кол. мест: 21" in txt                   # oxiri kesilmaydi
    assert any("qisqartirildi" in w for w in it["_warnings"])


def test_box31_qty_equal_net_not_repeated(demo_decl):
    d = compute(copy.deepcopy(demo_decl))
    it = dict(d["items"][0], qty=d["items"][0]["net"], qty_unit="кг")
    assert "- кол." not in box31(d, it)
    it2 = dict(d["items"][0], qty=12, qty_unit="шт")
    assert "кол. 12 шт" in box31(d, it2)


def test_box31_places_line(demo_decl):
    d = compute(copy.deepcopy(demo_decl))
    it = dict(d["items"][0], places=18, pkg_count=18, pkg_type="паллет")
    assert "2. мест 18, 18 паллет" in box31(d, it)


def test_payments_present(demo_decl):
    d = compute(copy.deepcopy(demo_decl))
    types = {p["type"] for it in d["items"] for p in it["_payments"]}
    assert {"10", "29"} <= types                          # yig'im va QQS
    for it in d["items"]:
        for p in it["_payments"]:
            assert float(p["sum"]) >= 0


def test_vat_is_12_percent_of_base(demo_decl):
    d = compute(copy.deepcopy(demo_decl))
    for it in d["items"]:
        vat = [p for p in it["_payments"] if p["type"] == "29"]
        if vat and float(vat[0].get("rate") or 0) == 12:
            base = float(vat[0]["base"])
            assert abs(float(vat[0]["sum"]) - round(base * 0.12, 2)) < 0.02


def test_dap_stat_value_in_thousands(demo_decl):
    """46-grafa ming USD'da; DAP/DDP/CPT... — ichki yo'lkira ayiriladi."""
    demo_decl["delivery"] = dict(demo_decl.get("delivery") or {}, incoterm="DAP", code="14")
    _, t = tags(build_xml(demo_decl))
    for v in t.get("P24T2", []):
        assert float(v) < 10000, v                        # 18400 USD → 18.1, «18400» emas


def test_xml_escapes_quotes(demo_decl):
    demo_decl["exporter"]["name"] = 'OU "Samplechem" & Co <test>'
    root, t = tags(build_xml(demo_decl))                  # parse xato bermasligi kerak
    assert 'Samplechem' in t["P6T1"][0]


def test_long_names_within_limits(demo_decl):
    demo_decl["exporter"]["name"] = "A" * 300
    demo_decl["exporter"]["address"] = "B " * 200
    _, t = tags(build_xml(demo_decl))
    for tag in ("P6T1", "P7T1"):
        for v in t.get(tag, []):
            assert len(v) <= 100, (tag, len(v))
