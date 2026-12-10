"""Cloudflare statistikasi: API javobini o'qish, bazaga yozish, admin panelda ko'rsatish (tarmoqsiz)."""
from datetime import date, timedelta

from conftest import make_user


def _fake_call(days):
    def call(url, token, payload=None, timeout=25):
        assert token == "test-token"
        if "zones?name=" in url:
            return {"result": [{"id": "zone123"}]}
        today = date.today()
        return {"data": {"viewer": {"zones": [{"httpRequests1dGroups": [
            {"dimensions": {"date": (today - timedelta(days=i)).isoformat()},
             "sum": {"requests": 100 + i, "pageViews": 50, "bytes": 1048576 * 2, "cachedBytes": 0, "threats": 0},
             "uniq": {"uniques": 10 + i}} for i in range(days)]}]}}}
    return call


def test_fetch_and_admin(client, db_mod, monkeypatch):
    from app import cfstats
    db_mod.ex("DELETE FROM cf_daily", ())
    for k in ("cf_token", "cf_zone", "cf_last", "cf_error"):
        db_mod.set_setting(k, "")
    monkeypatch.setattr(cfstats, "_call", _fake_call(40))
    make_user(db_mod, "cfadmin", role="admin")
    client.post("/login", data={"login": "cfadmin", "password": "Parol-12345"})
    r = client.post("/admin/cf", data={"token": "test-token", "zone": ""}, follow_redirects=True)
    assert r.status_code == 200
    assert db_mod.get_setting("cf_zone") == "zone123"
    assert db_mod.q("SELECT COUNT(*) n FROM cf_daily", one=True)["n"] == 40
    s = cfstats.summary()
    assert s["has_data"] and s["tot"]["u"] == sum(10 + i for i in range(30))
    assert s["best"]["cf"] == 39 and s["months"]
    t = client.get("/admin/stats").text
    assert "Cloudflare" in t and "test-token" not in t                      # token sahifaga chiqmaydi
    assert str(s["tot"]["u"]) in t.replace(" ", "").replace(" ", "")


def test_token_not_in_telegram_backup():
    import inspect
    from app import extra
    assert "'cf_token'" in inspect.getsource(extra.tg_backup_now)


def test_error_is_shown(client, db_mod, monkeypatch):
    from app import cfstats

    def bad(*a, **k):
        raise OSError("tarmoq yo'q")
    monkeypatch.setattr(cfstats, "_call", bad)
    db_mod.set_setting("cf_token", "test-token")
    db_mod.set_setting("cf_zone", "zone123")
    n, err = cfstats.fetch()
    assert n == 0 and "tarmoq" in err and "tarmoq" in db_mod.get_setting("cf_error")
    for k in ("cf_token", "cf_zone", "cf_last", "cf_error"):
        db_mod.set_setting(k, "")
