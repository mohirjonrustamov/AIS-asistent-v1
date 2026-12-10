"""Ko'p foydalanuvchiga tayyorlik: SQLite WAL, parallel yozish, AI navbati."""
import threading
import time


def test_wal_mode(db_mod):
    assert db_mod.q("PRAGMA journal_mode", one=True)[0].lower() == "wal"


def test_parallel_writes_no_lock(db_mod):
    errs = []

    def w(k):
        try:
            for i in range(30):
                db_mod.ex("INSERT INTO audit(actor_id,action,object,created) VALUES(?,?,?,?)", (None, "lt", f"{k}-{i}", db_mod.now()))
        except Exception as e:          # noqa: BLE001
            errs.append(repr(e))
    ts = [threading.Thread(target=w, args=(k,)) for k in range(20)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs, errs[:3]


def test_ai_queue_limits_parallel(monkeypatch):
    from app import bg
    monkeypatch.delenv("AIS_SYNC_JOBS", raising=False)
    running, peak, done, lock = [0], [0], [0], threading.Lock()

    def job():
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        time.sleep(0.15)
        with lock:
            running[0] -= 1
            done[0] += 1
    n = bg.limit() * 3
    for i in range(n):
        bg.start(-1 - i, job)
    t0 = time.time()
    while done[0] < n and time.time() - t0 < 15:
        time.sleep(0.05)
    assert done[0] == n
    assert peak[0] == bg.limit()             # bir vaqtda ko'pi bilan limit ta, qolgani navbatda kutdi
    assert bg.queue_len() == 0


def test_ai_parallel_setting(db_mod):
    from app import bg
    db_mod.set_setting("ai_parallel", "3")
    try:
        assert bg.limit() == 3
    finally:
        db_mod.set_setting("ai_parallel", "")
    assert bg.limit() == bg.PARALLEL
