"""Saytga kirishlar statistikasi: mehmonlar, foydalanuvchilar, botlar, admin paneli."""
from conftest import login, make_user


def _reset(db):
    from app import visits
    db.ex("DELETE FROM visits", ())
    visits._last.clear()


def test_guest_user_and_bot(client, db_mod):
    from app import visits
    _reset(db_mod)
    client.get("/", headers={"user-agent": "Mozilla/5.0 Chrome"})
    client.get("/", headers={"user-agent": "Mozilla/5.0 Chrome"})              # shu odam qayta — bitta hisoblanadi
    client.get("/", headers={"user-agent": "Googlebot/2.1"})                    # bot — hisobga olinmaydi
    client.get("/static/style.css", headers={"user-agent": "Mozilla/5.0"})      # statik fayl — yo'q
    rows = db_mod.q("SELECT * FROM visits", ())
    assert len(rows) == 1 and rows[0]["vid"].startswith("g") and rows[0]["uid"] is None
    assert "." not in rows[0]["vid"] and len(rows[0]["vid"]) == 17                # IP ochiq saqlanmaydi

    uid = login(client, db_mod, "mehmon1")
    client.get("/kabinet", headers={"user-agent": "Mozilla/5.0 Chrome"})
    assert db_mod.q("SELECT 1 FROM visits WHERE vid=? AND uid=?", (f"u{uid}", uid), one=True)

    s = visits.stats()
    assert s["today"]["n"] == 2 and s["today"]["u"] == 1
    assert s["online"]["n"] == 2 and s["month"]["n"] == 2
    assert len(s["daily"]) == 30 and s["daily"][-1]["n"] == 2
    assert s["recent"][0]["login"] == "mehmon1"


def test_admin_not_counted_and_page(client, db_mod):
    _reset(db_mod)
    make_user(db_mod, "statadmin", role="admin")
    client.post("/login", data={"login": "statadmin", "password": "Parol-12345"})
    client.get("/kabinet", headers={"user-agent": "Mozilla/5.0"})
    t = client.get("/admin/stats").text
    assert "Saytga kirishlar" in t or "Посещаемость" in t
    from app import visits
    assert visits.stats()["today"]["n"] == 0                                     # admin o'zi hisobga kirmaydi


def test_backfill_from_history(client, db_mod):
    from app import visits
    _reset(db_mod)
    db_mod.set_setting("visits_backfill_v1", "")
    uid = make_user(db_mod, "eski1")
    db_mod.ex("INSERT INTO audit(actor_id, actor, action, created) VALUES(?,?,?,?)", (uid, "eski1", "kirdi", "2026-11-03 10:15:00"))
    db_mod.ex("INSERT INTO audit(actor_id, actor, action, created) VALUES(?,?,?,?)", (uid, "eski1", "kirdi", "2026-11-03 18:40:00"))
    visits.backfill()
    r = db_mod.q("SELECT * FROM visits WHERE day='2026-11-03' AND vid=?", (f"u{uid}",), one=True)
    assert r and r["last"] - r["first"] > 8 * 3600
    assert visits.backfill() == 0                                                 # ikkinchi marta ishlamaydi
    s = visits.stats()
    assert any(m["m"] == "2026-11" and m["u"] >= 1 for m in s["months"])
    assert s["total"]["u"] >= 1 and s["first"] <= "2026-11-03"
