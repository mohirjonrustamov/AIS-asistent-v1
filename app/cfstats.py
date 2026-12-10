"""Cloudflare statistikasi: saytga kirgan noyob tashrifchilar (mehmonlar ham), so'rovlar, trafik.

Cloudflare har kuni hisoblaydi; biz GraphQL Analytics API orqali kunlik raqamlarni olib,
o'z bazamizga (cf_daily) yozamiz. Shunday qilib Cloudflare'dagi butun tarix admin panelda turadi.
Token faqat «Analytics: Read» huquqiga ega bo'lishi kerak; u bazada saqlanadi, kodda emas,
va Telegram zaxira nusxasiga tushmaydi.
"""
import json
import threading
import time
import urllib.request
from datetime import date, datetime, timedelta

from fastapi import Form, Request
from fastapi.responses import RedirectResponse

from . import db, visits
from .main import app, flash, render, user

API = "https://api.cloudflare.com/client/v4"
REFRESH_SEC = 3 * 3600
_busy = threading.Lock()

QUERY = """query($zone: String!, $since: Date!, $until: Date!) {
  viewer { zones(filter: {zoneTag: $zone}) {
    httpRequests1dGroups(limit: 400, filter: {date_geq: $since, date_leq: $until}, orderBy: [date_ASC]) {
      dimensions { date }
      sum { requests pageViews bytes cachedBytes threats }
      uniq { uniques }
    } } } }"""


def _call(url, token, payload=None, timeout=25):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET",
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (doimiy https manzil)
        return json.loads(r.read().decode("utf-8"))


def zone_id(token):
    z = (db.get_setting("cf_zone") or "").strip()
    if z:
        return z
    host = (db.get_setting("cf_host") or "vedasistent.uz").strip()
    res = _call(f"{API}/zones?name={host}", token)
    items = res.get("result") or []
    if not items:
        raise RuntimeError("Zone topilmadi: Zone ID ni qo'lda kiriting yoki tokenga Zone:Read huquqini bering")
    db.set_setting("cf_zone", items[0]["id"])
    return items[0]["id"]


def fetch(days=365):
    """Cloudflare'dan kunlik raqamlarni olib, cf_daily ga yozadi. Qaytaradi: (kunlar soni, xato matni)."""
    token = (db.get_setting("cf_token") or "").strip()
    if not token:
        return 0, "Token kiritilmagan"
    if not _busy.acquire(blocking=False):
        return 0, "Yangilanmoqda"
    try:
        zone = zone_id(token)
        until = date.today()
        groups, err = None, ""
        for span in (days, 90, 30):                     # bepul tarifda uzun davr cheklangan bo'lishi mumkin
            since = until - timedelta(days=span - 1)
            res = _call(f"{API}/graphql", token, {"query": QUERY, "variables": {
                "zone": zone, "since": since.isoformat(), "until": until.isoformat()}})
            if res.get("errors"):
                err = "; ".join(e.get("message", "") for e in res["errors"])[:300]
                continue
            groups = res["data"]["viewer"]["zones"][0]["httpRequests1dGroups"] if res["data"]["viewer"]["zones"] else []
            break
        if groups is None:
            db.set_setting("cf_error", err or "Noma'lum xato")
            return 0, err
        now = db.now()
        for g in groups:
            s, u = g["sum"], g["uniq"]
            db.ex("""INSERT INTO cf_daily(day, uniques, requests, pageviews, bytes, cached, threats, fetched)
                     VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(day) DO UPDATE SET uniques=excluded.uniques,
                     requests=excluded.requests, pageviews=excluded.pageviews, bytes=excluded.bytes,
                     cached=excluded.cached, threats=excluded.threats, fetched=excluded.fetched""",
                  (g["dimensions"]["date"], u.get("uniques") or 0, s.get("requests") or 0, s.get("pageViews") or 0,
                   s.get("bytes") or 0, s.get("cachedBytes") or 0, s.get("threats") or 0, now))
        db.set_setting("cf_last", str(time.time()))
        db.set_setting("cf_error", "")
        return len(groups), ""
    except Exception as e:                              # tarmoq, token, ruxsat
        msg = str(e)[:300]
        db.set_setting("cf_error", msg)
        return 0, msg
    finally:
        _busy.release()


def refresh_if_stale():
    if not db.get_setting("cf_token"):
        return
    try:
        last = float(db.get_setting("cf_last") or 0)
    except ValueError:
        last = 0
    if time.time() - last > REFRESH_SEC:
        threading.Thread(target=fetch, daemon=True).start()


def summary(days=30):
    """Admin panel uchun: Cloudflare kunlik raqamlari + bizning ro'yxatdan o'tgan foydalanuvchilar."""
    refresh_if_stale()
    today = date.today()
    start = today - timedelta(days=days - 1)
    cf = {r["day"]: r for r in db.q("SELECT * FROM cf_daily WHERE day >= ?", (start.isoformat(),))}
    own = {r["day"]: r["u"] for r in db.q("""SELECT v.day, COUNT(v.uid) u FROM visits v WHERE v.day >= ?
          AND v.uid IS NOT NULL AND v.uid NOT IN (SELECT id FROM users WHERE role='admin') GROUP BY v.day""",
                                          (start.isoformat(),))}
    series = []
    for i in range(days):
        d = (start + timedelta(days=i)).isoformat()
        r = cf.get(d)
        series.append({"day": d, "cf": r["uniques"] if r else 0, "req": r["requests"] if r else 0,
                       "users": own.get(d, 0), "has": bool(r)})
    tot = db.q("""SELECT COALESCE(SUM(uniques),0) u, COALESCE(SUM(requests),0) r, COALESCE(SUM(bytes),0) b,
                  COALESCE(SUM(threats),0) t, COUNT(*) n FROM cf_daily WHERE day >= ?""", (start.isoformat(),), one=True)
    all_t = db.q("SELECT COALESCE(SUM(uniques),0) u, MIN(day) d, COUNT(*) n FROM cf_daily", one=True)
    cfm = {r["m"]: r for r in db.q("""SELECT substr(day,1,7) m, SUM(uniques) u, SUM(requests) r, SUM(bytes) b
                                       FROM cf_daily GROUP BY m""")}
    ownm = {r["m"]: r for r in db.q("""SELECT substr(v.day,1,7) m, COUNT(DISTINCT v.uid) u, COUNT(DISTINCT v.day) days
          FROM visits v WHERE v.uid IS NOT NULL AND v.uid NOT IN (SELECT id FROM users WHERE role='admin') GROUP BY m""")}
    regm = {r["m"]: r["n"] for r in db.q("""SELECT substr(created,1,7) m, COUNT(*) n FROM users WHERE role!='admin'
                                           GROUP BY m""")}
    months = []
    for m in sorted(set(cfm) | set(ownm) | set(regm), reverse=True):
        c, o = cfm.get(m), ownm.get(m)
        months.append({"m": m, "cf": c["u"] if c else None, "req": c["r"] if c else None,
                       "mb": round((c["b"] or 0) / 1048576) if c else None,
                       "users": o["u"] if o else 0, "regs": regm.get(m, 0), "days": o["days"] if o else 0})
    best = max(series, key=lambda x: x["cf"]) if series else None
    ds = start.isoformat()
    regs = db.q("SELECT COUNT(*) n FROM users WHERE role!='admin' AND created >= ?", (ds,), one=True)["n"]
    active = db.q("""SELECT COUNT(DISTINCT v.uid) n FROM visits v WHERE v.day >= ? AND v.uid IS NOT NULL
                     AND v.uid NOT IN (SELECT id FROM users WHERE role='admin')""", (ds,), one=True)["n"]
    payers = db.q("""SELECT COUNT(DISTINCT user_id) n FROM payments WHERE status='tasdiqlandi'
                     AND COALESCE(decided, created) >= ?""", (ds,), one=True)["n"]
    try:
        last = datetime.fromtimestamp(float(db.get_setting("cf_last") or 0))
        last = last.strftime("%Y-%m-%d %H:%M") if last.year > 2000 else ""
    except ValueError:
        last = ""
    peak = max([x["cf"] for x in series] + [1])
    return {"connected": bool(db.get_setting("cf_token")), "has_data": bool(tot["n"]), "series": series, "peak": peak,
            "tot": tot, "all": all_t, "months": months, "best": best, "days": days,
            "funnel": {"visitors": tot["u"], "regs": regs, "active": active, "payers": payers},
            "last": last, "error": db.get_setting("cf_error") or "", "zone": bool(db.get_setting("cf_zone"))}


@app.get("/admin/stats")
def stats_page(request: Request):
    u = user(request, admin=True)
    return render(request, "admin_stats.html", u, vs=visits.stats(), cf=summary())


@app.post("/admin/cf")
def cf_save(request: Request, token: str = Form(""), zone: str = Form(""), clear: str = Form("")):
    u = user(request, admin=True)
    if clear:
        for k in ("cf_token", "cf_zone", "cf_last", "cf_error"):
            db.set_setting(k, "")
        db.audit(u, "Cloudflare ulanishini o'chirdi", "")
        flash(request, "Cloudflare ulanishi o'chirildi")
        return RedirectResponse("/admin/stats", 303)
    if token.strip():
        db.set_setting("cf_token", token.strip())
    if zone.strip() or token.strip():
        db.set_setting("cf_zone", zone.strip())
    db.audit(u, "Cloudflare statistikasini uladi", "")
    n, err = fetch()
    if err:
        flash(request, f"Cloudflare: {err}", "err")
    else:
        flash(request, f"Cloudflare: {n} kunlik statistika yuklandi")
    return RedirectResponse("/admin/stats", 303)


@app.post("/admin/cf/refresh")
def cf_refresh(request: Request):
    user(request, admin=True)
    n, err = fetch()
    flash(request, f"Cloudflare: {err}" if err else f"Yangilandi: {n} kun", "err" if err else "ok")
    return RedirectResponse("/admin/stats", 303)
