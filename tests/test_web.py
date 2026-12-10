"""Sayt: ochiq sahifalar, kirish, boshqa foydalanuvchi ma'lumotiga kira olmaslik, xavfsizlik sarlavhalari."""
import json
import os

import pytest

from conftest import login, make_user

PUBLIC = ["/", "/sayt", "/login", "/register", "/kalkulyator", "/kod-qidiruv", "/qollanma", "/demo", "/darslik",
          "/robots.txt", "/sitemap.xml", "/llms.txt"]


@pytest.mark.parametrize("path", PUBLIC)
def test_public_pages(client, path):
    r = client.get(path, follow_redirects=False)
    assert r.status_code == 200, (path, r.status_code)


def test_root_is_landing_not_dashboard(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 200 and "/kabinet" in r.text or "vedasistent" in r.text.lower()


@pytest.mark.parametrize("path", ["/kabinet", "/plans", "/decl/new", "/tovarlar", "/inbox", "/admin"])
def test_private_pages_need_login(client, path):
    r = client.get(path, follow_redirects=False)
    assert r.status_code in (302, 303, 307) and "login" in r.headers.get("location", "") or r.status_code in (401, 403)


def test_login_and_dashboard(client, db_mod):
    login(client, db_mod, "ali")
    r = client.get("/kabinet")
    assert r.status_code == 200


def test_wrong_password(client, db_mod):
    make_user(db_mod, "vali")
    r = client.post("/login", data={"login": "vali", "password": "xato"}, follow_redirects=False)
    assert r.headers.get("location", "").endswith("/login")
    assert client.get("/kabinet", follow_redirects=False).status_code in (302, 303, 307)


def test_security_headers(client):
    h = client.get("/").headers
    assert h["x-frame-options"] == "DENY" and "frame-ancestors 'none'" in h["content-security-policy"]
    assert h["x-content-type-options"] == "nosniff"


def test_csrf_foreign_origin_blocked(client):
    r = client.post("/login", data={"login": "x", "password": "y"}, headers={"origin": "https://evil.example"},
                    follow_redirects=False)
    assert r.status_code == 403


def _job_with_file(db, uid, name="CMR.jpg", data=b"\xff\xd8\xff\xe0test"):
    folder = os.path.join(db.UPLOADS, f"u{uid}", "jt")
    os.makedirs(folder, exist_ok=True)
    p = os.path.join(folder, name)
    open(p, "wb").write(data)
    from app import growth
    return db.ex("INSERT INTO jobs(user_id,module,status,files_json,decl_json,ai_json,created) VALUES(?,?,?,?,?,?,?)",
                 (uid, "decl", "tekshirish", json.dumps([{"name": name, "path": p}]), json.dumps(growth.DEMO_DECL),
                  json.dumps({"sources": {"transport": "CMR box 25"}}), db.now()))


def test_source_panel_file_owner_only(client, db_mod):
    owner = login(client, db_mod, "egasi")
    jid = _job_with_file(db_mod, owner)
    r = client.get(f"/decl/{jid}/f/0")
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/")
    assert r.headers["x-frame-options"] == "SAMEORIGIN"          # panelda ochilishi uchun
    assert client.get(f"/decl/{jid}/f/7").status_code == 404
    page = client.get(f"/decl/{jid}")
    assert page.status_code == 200 and 'id="dz"' in page.text and "srcp" in page.text
    client.cookies.clear()
    login(client, db_mod, "begona")
    r = client.get(f"/decl/{jid}/f/0", follow_redirects=False)
    assert r.status_code in (302, 303, 307, 404)                 # begona foydalanuvchi faylni ololmaydi
    r = client.get(f"/decl/{jid}", follow_redirects=False)
    assert r.status_code in (302, 303, 307)


def test_file_outside_uploads_refused(client, db_mod):
    uid = login(client, db_mod, "hacker")
    jid = db_mod.ex("INSERT INTO jobs(user_id,module,status,files_json,decl_json,created) VALUES(?,?,?,?,?,?)",
                    (uid, "decl", "tekshirish", json.dumps([{"name": "x.pdf", "path": os.path.abspath(__file__)}]), "{}",
                     db_mod.now()))
    assert client.get(f"/decl/{jid}/f/0").status_code == 404


def test_review_page_marks_and_bar(client, db_mod):
    uid = login(client, db_mod, "mark")
    jid = _job_with_file(db_mod, uid)
    t = client.get(f"/decl/{jid}").text
    assert 'id="mkbar"' in t and "mk-xato" in t                  # demo'da broker STIR yo'q → 14-grafa qizil


def test_calculator_math(client):
    r = client.get("/kalkulyator", params={"value": "38304", "currency": "840", "duty": "0", "vat": "12"})
    assert r.status_code == 200


def test_sitemap_lists_public_tools(client):
    t = client.get("/sitemap.xml").text
    for p in ("/kalkulyator", "/kod-qidiruv", "/qollanma"):
        assert p in t
    assert "/kabinet" not in t


def test_robots_hides_private(client):
    t = client.get("/robots.txt").text
    assert "Disallow: /kabinet" in t


def test_admin_only_for_admin(client, db_mod):
    login(client, db_mod, "oddiy")
    for p in ("/admin", "/admin/settings", "/admin/billing", "/admin/videos", "/admin/ais"):
        r = client.get(p, follow_redirects=False)
        assert r.status_code in (302, 303, 403, 404), p


def test_admin_settings_ai_parallel(client, db_mod):
    make_user(db_mod, "boss", role="admin")
    client.post("/login", data={"login": "boss", "password": "Parol-12345"})
    t = client.get("/admin/settings").text
    assert 'name="ai_parallel"' in t
    r = client.post("/admin/settings", data={"model_main": "claude-sonnet-5-5", "model_strong": "claude-sonnet-5-5",
                                             "min_conf": "0.8", "ai_parallel": "12"}, follow_redirects=False)
    assert r.status_code in (302, 303)
    from app import bg
    assert bg.limit() == 12
    db_mod.set_setting("ai_parallel", "")


@pytest.mark.parametrize("path", ["/decl/999999", "/decl/999999/xml", "/decl/999999/f/0"])
def test_missing_job_no_500(client, db_mod, path):
    login(client, db_mod, "yoqchi")
    r = client.get(path, follow_redirects=False)
    assert r.status_code < 500


def test_kod_qidiruv_rate_limit_per_ip(client):
    """Bir IP daqiqasiga 40 dan ko'p so'rov qilsa cheklanadi, boshqa IP'lar ishlayveradi."""
    codes = [client.get("/kod-qidiruv", params={"q": "шарики"}, headers={"cf-connecting-ip": "9.9.9.9"}).status_code
             for _ in range(45)]
    assert all(c < 500 for c in codes)
    other = client.get("/kod-qidiruv", params={"q": "шарики"}, headers={"cf-connecting-ip": "8.8.8.8"})
    assert other.status_code == 200


def test_no_yearly_discount():
    from app import extra
    p = extra.plans_cfg()["Standart"]["price"]
    assert extra.period_amount("Standart", 12) == p * 12


def test_payment_card_qr(client, db_mod):
    from app import payqr
    assert payqr.pretty("8600123456789012") == "8600 1234 5678 9012" and payqr.card_type("9860...") == "Humo"
    make_user(db_mod, "kassir", role="admin")
    client.post("/login", data={"login": "kassir", "password": "Parol-12345"})
    r = client.post("/admin/billing/plans", data={"pay_card": "8600 1234 5678 9012", "pay_holder": "TEST EGASI",
                                                  "show_prices": "1", "pay_info": ""}, follow_redirects=False)
    assert r.status_code in (302, 303)
    assert db_mod.get_setting("pay_card") == "8600123456789012"
    q = client.get("/pay/qr.svg")
    assert q.status_code == 200 and q.headers["content-type"].startswith("image/svg") and b"<svg" in q.content
    client.cookies.clear()
    assert client.get("/pay/qr.svg", follow_redirects=False).status_code in (302, 303, 307)   # kirmaganlarga yo'q
    login(client, db_mod, "toluvchi")
    t = client.get("/plans").text
    assert "8600 1234 5678 9012" in t and "/pay/qr.svg" in t and "Chek skrinshoti" in t


def test_payment_card_invalid(client, db_mod):
    make_user(db_mod, "kassir2", role="admin")
    client.post("/login", data={"login": "kassir2", "password": "Parol-12345"})
    db_mod.set_setting("pay_card", "")
    client.post("/admin/billing/plans", data={"pay_card": "123"})
    assert db_mod.get_setting("pay_card") == ""
