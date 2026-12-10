"""To'liq oqim: kompaniya → hujjat yuklash → (soxta) AI → tekshiruv sahifasi → XML. Tarmoqsiz, pul sarflamasdan."""
import json
import os
import re
import xml.etree.ElementTree as ET

import pytest

from conftest import login

MOCK = os.path.join(os.path.dirname(__file__), "mock")
REQ = {"consignee": {"name": "АО «Намуна-газ» Южное УМГ", "inn": "201234560", "address": "Бухарская обл., г.Газли",
                     "soato": "1706242", "okpo": "00000003"},
       "financial": {"name": "АО «Намуна-газ»", "inn": "201234560", "address": "г.Ташкент", "soato": "1726290"},
       "bank": {"name": "«УЗСАНОАТКУРИЛИШБАНКИ» АТБ", "bank_inn": "200987650", "holder_inn": "201234560"}}


@pytest.fixture()
def flow(client, db_mod, monkeypatch):
    monkeypatch.setenv("AIS_MOCK_DIR", MOCK)
    from app import mxik
    monkeypatch.setattr(mxik, "fill_decl", lambda decl, *a, **k: [])
    uid = login(client, db_mod, "oqim")
    db_mod.ex("UPDATE users SET plan='Pro', monthly_limit=999, daily_limit=999 WHERE id=?", (uid,))
    try:
        db_mod.ex("UPDATE users SET credits=100 WHERE id=?", (uid,))
    except Exception:
        pass
    cid = db_mod.ex("INSERT INTO companies(user_id,name,inn,created) VALUES(?,?,?,?)", (uid, "Namunagaz", "201234560", db_mod.now()))
    db_mod.ex("UPDATE companies SET req_json=? WHERE id=?", (json.dumps(REQ, ensure_ascii=False), cid))
    return uid, cid


def create(client, cid, **extra):
    data = {"regime": "IM40", "company_id": str(cid), "number": "170", "ddate": "2026-12-07", "rate_usd": "12084,47", **extra}
    files = [("files", ("INV.jpg", b"\xff\xd8\xff\xe0fake-invoice", "image/jpeg")),
             ("files", ("CMR.jpg", b"\xff\xd8\xff\xe0fake-cmr", "image/jpeg"))]
    r = client.post("/decl/new", data=data, files=files, follow_redirects=False)
    assert r.status_code in (302, 303), r.text[:300]
    loc = r.headers["location"]
    m = re.search(r"/decl/(\d+)", loc)
    assert m, (loc, client.get(loc).text[:500] if loc else "")
    return int(m.group(1))


def test_full_flow(client, db_mod, flow):
    uid, cid = flow
    jid = create(client, cid)
    j = db_mod.q("SELECT * FROM jobs WHERE id=?", (jid,), one=True)
    assert j["status"] == "tekshirish", j["error"]
    decl = json.loads(j["decl_json"])
    assert decl["number"] == "000170" and decl["items"][0]["hs"] == "2842100008"
    pd = decl.get("payment_doc") or {}
    page = client.get(f"/decl/{jid}")
    assert page.status_code == 200
    t = page.text
    assert "3824999999" in t                                  # ikkinchi kod haqida ogohlantirish
    assert 'id="dz"' in t and "Invoice 244" in t               # manba hujjat paneli
    assert client.get(f"/decl/{jid}/f/0").status_code == 200
    # XML yasash
    d = json.loads(j["decl_json"])          # deklarant odatda profil/kompaniyadan to'ldiradigan grafalar
    d["post"] = "06002"
    d["broker"] = {"name": "ALFA IMPEX MCHJ", "inn": "301234569", "address": "г.Ташкент"}
    d["inspection"] = {"soato": "1706242", "address": "Бухарская обл., г.Газли"}
    d.setdefault("declarant", {}).update(name="NAMUNOV ALISHER", pinfl="30101900000014", phone="901234567", place="г.Ташкент")
    r = client.post(f"/decl/{jid}/build", data={"decl_text": json.dumps(d, ensure_ascii=False), "confirmed": "1"},
                    follow_redirects=False)
    assert r.status_code in (302, 303)
    j = db_mod.q("SELECT * FROM jobs WHERE id=?", (jid,), one=True)
    if not j["xml_path"]:
        msg = re.findall(r'class="(?:flash[^"]*|errbox)"[^>]*>(.*?)</div>', client.get(r.headers["location"]).text, re.S)
        pytest.fail(f"XML yasalmadi: {msg[:3]}")
    assert j["xml_path"] and os.path.exists(j["xml_path"]), (j["status"], j["error"])
    x = client.get(f"/decl/{jid}/xml")
    assert x.status_code == 200
    root = ET.fromstring(x.content)
    assert root.tag == "GTD_eCopy_DefEdFormat"
    g = {e.tag: (e.text or "") for e in root.iter()}
    assert (g["P96T1"], g["P97T1"], g["P98T1"], g["P99T1"], g["P116T1"]) == ("201234560", "26", "02", "00008", "200987650")
    assert g["P20T1"] == "2026-12-07"
    assert "мест 21" in g["P4T2"]


def test_idn_from_form_27_digits(client, db_mod, flow):
    uid, cid = flow
    jid = create(client, cid, idn="200987650201234560260200008")
    decl = json.loads(db_mod.q("SELECT decl_json FROM jobs WHERE id=?", (jid,), one=True)[0])
    assert decl["payment_doc"]["P98T1"] == "02" and decl["payment_doc"]["number"] == "00008"


def test_bad_number_rejected(client, db_mod, flow):
    uid, cid = flow
    r = client.post("/decl/new", data={"regime": "IM40", "company_id": str(cid), "number": "1234567", "ddate": "2026-12-07",
                                       "rate_usd": "12000"}, files=[("files", ("a.jpg", b"x", "image/jpeg"))],
                    follow_redirects=False)
    assert "/decl/new" in r.headers.get("location", "")


def test_other_user_cannot_build(client, db_mod, flow):
    uid, cid = flow
    jid = create(client, cid)
    client.cookies.clear()
    login(client, db_mod, "boshqa")
    r = client.post(f"/decl/{jid}/build", data={"decl_text": "{}"}, follow_redirects=False)
    assert r.status_code in (302, 303) and f"/decl/{jid}" not in r.headers.get("location", "")
    assert client.get(f"/decl/{jid}/xml", follow_redirects=False).status_code in (302, 303, 404)
