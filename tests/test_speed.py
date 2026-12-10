"""Kutishni qisqartirish: AI chaqiruvlari soni va MXIK so'rovlari parallelligi (tarmoqsiz, soxta javoblar bilan)."""
import json
import os
import threading
import time

import pytest


def test_extract_calls_strong_model_once(monkeypatch, db_mod):
    """Statistikada tezkor model har safar ~65 s yo'qotardi — endi bitta chaqiruv."""
    from app import ai
    calls = []

    def fake_call(model, system, content, tool, user_id, job_id):
        calls.append(model)
        return {"patch": {}, "warnings": [], "confidence": 0.9}
    monkeypatch.setattr(ai, "_call", fake_call)
    monkeypatch.setattr(ai, "models", lambda: ("claude-haiku-5-5", "claude-sonnet-5-5", 0.8))
    out = ai.extract({}, [], [], 1, 1)
    assert calls == ["claude-sonnet-5-5"] and out["_model"] == "claude-sonnet-5-5"


def test_extract_try_main_setting(monkeypatch, db_mod):
    from app import ai
    calls = []

    def fake_call(model, *a):
        calls.append(model)
        return {"patch": {}, "warnings": [], "confidence": 0.95}
    monkeypatch.setattr(ai, "_call", fake_call)
    monkeypatch.setattr(ai, "models", lambda: ("claude-haiku-5-5", "claude-sonnet-5-5", 0.8))
    db_mod.set_setting("extract_try_main", "1")
    try:
        assert ai.extract({}, [], [], 1, 1)["_model"] == "claude-haiku-5-5" and calls == ["claude-haiku-5-5"]
    finally:
        db_mod.set_setting("extract_try_main", "0")


def test_mxik_candidates_parallel(monkeypatch):
    from app import mxik
    mxik._CACHE.clear()
    active, peak, lock = [0], [0], threading.Lock()

    def fake_get(path, **p):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.1)
        with lock:
            active[0] -= 1
        if path.startswith("/position"):
            return {"data": [{"code": f"P{i}", "name": f"pos{i}"} for i in range(15)]}
        if path.startswith("/subposition"):
            return {"data": [{"code": p["positionCode"] + "01", "name": "sub"}]}
        return {"data": {"content": []}}
    monkeypatch.setattr(mxik, "_get", fake_get)
    t = time.time()
    c = mxik.candidates("6909190009", "керамические шарики")
    took = time.time() - t
    assert len(c) == 15
    assert peak[0] > 1 and took < 1.0, (peak[0], took)     # ketma-ket bo'lsa ~1.7 s


def test_wait_page_shows_queue(client, db_mod):
    from conftest import login
    uid = login(client, db_mod, "kutuvchi")
    jid = db_mod.ex("INSERT INTO jobs(user_id,module,status,created) VALUES(?,?,?,?)", (uid, "decl", "jarayonda", db_mod.now()))
    r = client.get(f"/job/{jid}/status").json()
    assert r["status"] == "jarayonda" and "queue" in r
    assert 'id="wq"' in client.get(f"/decl/{jid}").text


def test_rates_failure_cached(monkeypatch, db_mod):
    """cbu.uz javob bermasa — har so'rovda 10 s kutilmaydi."""
    from app import rates
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise OSError("no net")
    monkeypatch.setattr(rates.urllib.request, "urlopen", boom)
    rates._MISS.clear()
    for _ in range(5):
        assert rates.get("2030-01-01") == {}
    assert len(calls) == 1
