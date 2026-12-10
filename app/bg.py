"""Uzoq ishlar (AI tahlili 1–3 daqiqa) fon oqimida bajariladi.

Sabab: sayt Cloudflare orqali ochiladi va u serverdan 100 soniyadan uzoq javob kutmaydi (524 xato).
Shuning uchun forma yuborilgach ish darhol yaratiladi, foydalanuvchi «tayyorlanmoqda» sahifasiga o'tadi,
tahlil esa shu yerda — fonda davom etadi."""
import os
import threading
import traceback
from datetime import datetime, timedelta

from . import db

STALE_MIN = 45          # shuncha daqiqadan beri «jarayonda» bo'lsa — server qayta ishga tushgan, ish to'xtagan
# Bir vaqtda nechta AI tahlili ishlaydi. Qolganlari navbatda kutadi (API cheklovi va kompyuter xotirasi uchun).
# Admin → Sozlamalar: «ai_parallel» (standart 8). Har yangi ish boshlanishida qayta o'qiladi.
PARALLEL = max(1, int(os.environ.get("AIS_AI_PARALLEL", "8") or 8))
_cond = threading.Condition()
_running = 0
_waiting = 0
_lock = threading.Lock()


def limit():
    try:
        v = int(db.get_setting("ai_parallel") or 0)
    except (TypeError, ValueError):
        v = 0
    return max(1, min(50, v)) if v else PARALLEL


def queue_len():
    """Navbatda kutayotgan ishlar soni (tayyorlanmoqda sahifasida ko'rsatish uchun)."""
    return _waiting


def running():
    return _running


def start(jid, fn, user_errors=()):
    """fn() ishni bajaradi va jobs jadvalini o'zi yangilaydi. Xato bo'lsa — ish «xato» holatiga o'tadi."""
    def run():
        global _waiting, _running
        lim = limit()
        with _cond:
            _waiting += 1
            while _running >= lim:
                _cond.wait(timeout=5)
                lim = limit()
            _waiting -= 1
            _running += 1
        try:
            fn()
        except Exception as e:                  # noqa: BLE001
            if isinstance(e, user_errors):
                msg = str(e)
            else:
                msg = ("Kutilmagan ichki xato — administratorga yozildi / Внутренняя ошибка — записано для администратора "
                       f"({type(e).__name__})")
                try:
                    with open(os.path.join(db.DATA, "errors.log"), "a", encoding="utf-8") as f:
                        f.write(f"\n=== {datetime.now():%Y-%m-%d %H:%M:%S} background job {jid}\n")
                        f.write("".join(traceback.format_exception(type(e), e, e.__traceback__)))
                except OSError:
                    pass
            db.ex("UPDATE jobs SET status='xato', error=? WHERE id=? AND status='jarayonda'", (msg[:2000], jid))
        finally:
            with _cond:
                _running -= 1
                _cond.notify()
    if os.environ.get("AIS_SYNC_JOBS"):        # testlar uchun: shu oqimda bajarish
        run()
        return
    threading.Thread(target=run, daemon=True, name=f"job-{jid}").start()


def stale_check(j):
    """Server qayta ishga tushib, fon ishi uzilib qolgan bo'lsa — «xato» deb belgilaydi."""
    if j["status"] != "jarayonda":
        return j
    try:
        created = datetime.fromisoformat(str(j["created"])[:19])
    except ValueError:
        return j
    if datetime.now() - created > timedelta(minutes=STALE_MIN):
        db.ex("UPDATE jobs SET status='xato', error=? WHERE id=? AND status='jarayonda'",
              ("Tahlil to'xtab qoldi (server qayta ishga tushgan bo'lishi mumkin) — qayta yuboring / "
               "Обработка прервалась (возможно, сервер перезапускался) — отправьте снова", j["id"]))
        return db.q("SELECT * FROM jobs WHERE id=?", (j["id"],), one=True)
    return j
