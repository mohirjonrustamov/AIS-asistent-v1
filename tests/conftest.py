"""Umumiy sozlama: testlar haqiqiy bazaga tegmaydi — vaqtinchalik papkada alohida baza ochiladi."""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
_TMP = tempfile.mkdtemp(prefix="ais_test_")
os.environ["AIS_DATA"] = _TMP                                   # alohida baza va yuklamalar
os.environ.setdefault("AIS_AIS_DIR", os.path.join(ROOT, "data", "ais"))   # AIS ma'lumotnomalari (faqat o'qiladi)
os.environ["AIS_NO_BG"] = "1"                                   # Telegram bot va fon jarayonlari ishga tushmaydi
os.environ["AIS_SYNC_JOBS"] = "1"
os.environ.pop("AIS_HTTPS", None)

import pytest  # noqa: E402


@pytest.fixture(scope="session")
def app_mod():
    from app import main
    return main


@pytest.fixture(scope="session")
def db_mod(app_mod):
    from app import db
    return db


def make_user(db, login, role="user", pw="Parol-12345"):
    u = db.q("SELECT id FROM users WHERE login=?", (login,), one=True)
    if u:
        return u["id"]
    from app import legal
    return db.ex("INSERT INTO users(login,name,pass_hash,role,plan,monthly_limit,daily_limit,created,oferta_ver) "
                 "VALUES(?,?,?,?,?,?,?,?,?)", (login, login.title(), db.hash_pw(pw), role, "Bepul", 5, 5, db.now(), legal.VERSION))


@pytest.fixture()
def client(app_mod, db_mod):
    from fastapi.testclient import TestClient
    make_user(db_mod, "admin1", role="admin")                     # /setup ga yo'naltirmasligi uchun
    with TestClient(app_mod.app) as c:
        yield c


def login(client, db, name, pw="Parol-12345"):
    uid = make_user(db, name, pw=pw)
    r = client.post("/login", data={"login": name, "password": pw}, follow_redirects=False)
    assert r.status_code in (302, 303), r.text[:200]
    return uid


@pytest.fixture()
def demo_decl():
    import copy
    from app import growth
    return copy.deepcopy(growth.DEMO_DECL)


# ---- /aniqlik sahifasi uchun: oxirgi ishga tushirish natijasi (testlar soni, o'tgan/yiqilgan)
_RUN = {"files": {}, "passed": 0, "failed": 0}


def pytest_collection_finish(session):
    import os
    for it in session.items:
        f = os.path.basename(str(it.fspath))[:-3]
        _RUN["files"][f] = _RUN["files"].get(f, 0) + 1


def pytest_runtest_logreport(report):
    if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
        if report.outcome == "passed":
            _RUN["passed"] += 1
        elif report.outcome == "failed":
            _RUN["failed"] += 1


def pytest_sessionfinish(session, exitstatus):
    import json, os
    from datetime import datetime
    if session.config.option.keyword or session.config.args != [] and not any(a.rstrip("/\\").endswith("tests") for a in session.config.args):
        return                                         # faqat to'liq to'plam ishga tushganda yoziladi
    out = dict(_RUN, total=sum(_RUN["files"].values()), at=datetime.now().strftime("%Y-%m-%d %H:%M"))
    try:
        with open(os.path.join(os.path.dirname(__file__), "last_run.json"), "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False)
    except OSError:
        pass
