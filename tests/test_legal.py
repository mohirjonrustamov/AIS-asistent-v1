"""Ommaviy oferta, maxfiylik siyosati va ularni qabul qilish."""
from conftest import login, make_user


def test_pages_public(client):
    for p in ("/oferta", "/maxfiylik"):
        r = client.get(p)
        assert r.status_code == 200
        assert "Fuqarolik kodeksi" in r.text or "Shaxsga doir" in r.text
    assert client.get("/terms", follow_redirects=False).headers["location"] == "/oferta"


def test_oferta_key_clauses(client):
    t = client.get("/oferta").text
    for w in ("369-moddasi", "370-moddasi", "javob bermaydi", "QANDAY BO", "qaytarilmaydi", "Anthropic"):
        assert w in t, w
    assert t.count('class="card lg-sec"') >= 13


def test_operator_details_shown(client, db_mod):
    db_mod.set_setting("op_name", "«TEST SERVIS» MChJ")
    db_mod.set_setting("op_inn", "123456789")
    t = client.get("/oferta").text
    assert "«TEST SERVIS» MChJ" in t and "123456789" in t
    db_mod.set_setting("op_name", "")
    db_mod.set_setting("op_inn", "")


def test_existing_user_must_accept(client, db_mod):
    uid = login(client, db_mod, "eskifoyd")
    db_mod.ex("UPDATE users SET oferta_ver=NULL WHERE id=?", (uid,))
    r = client.get("/kabinet", follow_redirects=False)
    assert r.headers["location"] == "/oferta/qabul"
    assert client.post("/oferta/qabul", data={}, follow_redirects=False).headers["location"] == "/oferta/qabul"
    r = client.post("/oferta/qabul", data={"agree": "1"}, follow_redirects=False)
    assert r.headers["location"] == "/kabinet"
    assert client.get("/kabinet", follow_redirects=False).status_code == 200
    from app import legal
    assert db_mod.q("SELECT oferta_ver FROM users WHERE id=?", (uid,), one=True)[0] == legal.VERSION


def test_register_requires_both_docs():
    import pathlib
    t = (pathlib.Path(__file__).parent.parent / "app/templates/register.html").read_text(encoding="utf-8")
    assert 'href="/oferta"' in t and 'href="/maxfiylik"' in t and 'name="agree"' in t


def test_admin_saves_operator(client, db_mod):
    make_user(db_mod, "huquq", role="admin")
    client.post("/login", data={"login": "huquq", "password": "Parol-12345"})
    client.post("/admin/billing/plans", data={"op_name": "YaTT Namunov A.", "op_inn": "30101900000014"})
    assert db_mod.get_setting("op_name") == "YaTT Namunov A."
    assert 'name="op_name"' in client.get("/admin/billing").text
    db_mod.set_setting("op_name", "")


def test_accuracy_page(client, db_mod):
    import json
    db_mod.set_setting("bench_json", json.dumps({"at": db_mod.now(), "total": 195, "built": 193, "built_pct": 99.0, "pay_ok": 187,
        "pay_pct": 96.9, "pay_bad": 6, "pay_nopay": 3, "false_xato": 0, "real_xato": 1, "regimes": [["IM 40", 135]],
        "pairs": 159, "pair_fields": 42060, "pair_diff": 93, "pair_pct": 99.78, "pairs_clean": 132, "pairs_clean_pct": 83,
        "verified": 187, "ok_regimes": {"IM40": 130, "EK10": 2}}))
    db_mod.set_setting("cnt_kod_qidiruv", "")
    client.get("/kod-qidiruv?q=0101")
    assert db_mod.get_setting("cnt_kod_qidiruv") == "1"
    t = client.get("/aniqlik").text
    assert "Erkin muomalaga chiqarish" in t and "Bojxona tranziti" in t and "EK 10" in t
    db_mod.set_setting("bench_json", "")
    assert client.get("/aniqlik").status_code == 200          # sinov natijasi hali yo'q — sahifa baribir ochiladi
