"""2-bosqich: TN VED, Tranzit Excel, Yordam markazi, Tariflar, admin (murojaatlar, jurnal, bilimlar bazasi, eksport)."""
import json
import os
from datetime import datetime, timedelta

from fastapi import File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from . import ai, db, kb, tranzit
from .main import app, check_limit, flash, render, save_uploads, to_num, user, wait_page


def _job_create(u, module, company_id=None):
    return db.ex("INSERT INTO jobs(user_id,company_id,module,status,created) VALUES(?,?,?,?,?)",
                 (u["id"], company_id or None, module, "jarayonda", db.now()))


def _job_fail(request, jid, e, back):
    db.ex("UPDATE jobs SET status='xato', error=? WHERE id=?", (str(e), jid))
    flash(request, f"Xato: {e}", "err")
    return RedirectResponse(back, 303)


def _own(u, jid, module):
    j = db.q("SELECT * FROM jobs WHERE id=? AND user_id=? AND module=? AND status!='ochirilgan'", (jid, u["id"], module), one=True)
    if not j:
        from .main import Redirect
        raise Redirect("/kabinet")
    return j


# ================================================================== TN VED
@app.get("/tnved", response_class=HTMLResponse)
def tnved_page(request: Request):
    u = user(request)
    jobs = db.q("SELECT * FROM jobs WHERE user_id=? AND module='tnved' AND status!='ochirilgan' ORDER BY id DESC LIMIT 15", (u["id"],))
    rows = []
    for j in jobs:
        r = db.jload(j["result_json"], {})
        rows.append(dict(j, desc=(db.jload(j["files_json"], {}) or {}).get("desc", ""),
                         codes=", ".join(it.get("code") or "?" for it in r.get("items", []))))
    return render(request, "tnved.html", u, jobs=rows, kbs=kb.get().stats())


@app.post("/tnved")
async def tnved_run(request: Request, desc: str = Form(""), files: list[UploadFile] = File(None)):
    u = user(request)
    if not check_limit(request, u):
        return RedirectResponse("/tnved", 303)
    base = kb.get()
    if not base.loaded:
        flash(request, "TN VED bilimlar bazasi yuklanmagan. Admin → Bilimlar bazasi.", "err")
        return RedirectResponse("/tnved", 303)
    if not desc.strip() and not any(f and f.filename for f in (files or [])):
        flash(request, "Tovar tavsifini yozing yoki hujjat yuklang", "err")
        return RedirectResponse("/tnved", 303)
    jid = _job_create(u, "tnved")
    try:
        saved = await save_uploads(files or [], os.path.join(db.UPLOADS, f"u{u['id']}", f"j{jid}"))
    except ValueError as e:
        return _job_fail(request, jid, e, "/tnved")
    d = desc.strip()

    def work():
        out = ai.tnved_classify(base, d, saved, u["id"], jid)
        try:
            from . import mxik
            goods = [{"hs": it.get("code"), "description": f"{it.get('goods') or ''} {d}"[:500]} for it in out.get("items") or []]
            for it, p in zip(out.get("items") or [], mxik.pick_many(goods, u["id"], jid)):
                it["mxik"] = p
        except Exception:
            out["_mxik_err"] = 1
        db.ex("UPDATE jobs SET status='tayyor', files_json=?, result_json=? WHERE id=?",
              (json.dumps({"desc": d, "files": saved}, ensure_ascii=False), json.dumps(out, ensure_ascii=False), jid))
    from . import bg
    bg.start(jid, work, user_errors=(ai.AIError, ValueError))
    return RedirectResponse(f"/tnved/{jid}", 303)


@app.get("/tnved/{jid}", response_class=HTMLResponse)
def tnved_view(request: Request, jid: int):
    u = user(request)
    j = _own(u, jid, "tnved")
    w = wait_page(request, u, j, "/tnved", "TN VED")
    if w:
        return w
    return render(request, "tnved_result.html", u, j=j, rep=db.jload(j["result_json"], {}),
                  inp=db.jload(j["files_json"], {}) or {})


# ================================================================== Tranzit
@app.get("/tranzit", response_class=HTMLResponse)
def tranzit_page(request: Request):
    u = user(request)
    jobs = db.q("SELECT * FROM jobs WHERE user_id=? AND module='tranzit' AND status!='ochirilgan' ORDER BY id DESC LIMIT 15", (u["id"],))
    return render(request, "tranzit.html", u, jobs=jobs, ready=tranzit.available())


@app.post("/tranzit")
async def tranzit_run(request: Request, files: list[UploadFile] = File(...)):
    u = user(request)
    if not tranzit.available():
        flash(request, "Tranzit Excel shabloni yuklanmagan. Admin → Bilimlar bazasi.", "err")
        return RedirectResponse("/tranzit", 303)
    if not check_limit(request, u):
        return RedirectResponse("/tranzit", 303)
    jid = _job_create(u, "tranzit")
    try:
        saved = await save_uploads(files, os.path.join(db.UPLOADS, f"u{u['id']}", f"j{jid}"))
        if not saved:
            raise ValueError("Hujjat yuklanmadi")
    except ValueError as e:
        return _job_fail(request, jid, e, "/tranzit")

    def work():
        out = ai.tranzit_extract(tranzit.lists_text(), saved, u["id"], jid)
        out["warnings"] = (out.get("warnings") or []) + tranzit.check(out.get("rows") or [])
        db.ex("UPDATE jobs SET status='tekshirish', files_json=?, result_json=? WHERE id=?",
              (json.dumps(saved, ensure_ascii=False), json.dumps(out, ensure_ascii=False), jid))
    from . import bg
    bg.start(jid, work, user_errors=(ai.AIError, ValueError))
    return RedirectResponse(f"/tranzit/{jid}", 303)


@app.get("/tranzit/{jid}", response_class=HTMLResponse)
def tranzit_view(request: Request, jid: int):
    u = user(request)
    j = _own(u, jid, "tranzit")
    w = wait_page(request, u, j, "/tranzit", "Tranzit Excel")
    if w:
        return w
    rep = db.jload(j["result_json"], {})
    rows = rep.get("rows") or []
    tot = {"net": sum(r.get("net") or 0 for r in rows), "gross": sum(r.get("gross") or 0 for r in rows),
           "value": sum(r.get("value") or 0 for r in rows)}
    return render(request, "tranzit_result.html", u, j=j, rep=rep, rows=rows, cols=tranzit.COLS, tot=tot,
                  files=db.jload(j["files_json"], []))


@app.post("/tranzit/{jid}/excel")
async def tranzit_excel(request: Request, jid: int):
    u = user(request)
    j = _own(u, jid, "tranzit")
    form = await request.form()
    rep = db.jload(j["result_json"], {})
    rows = []
    n = int(form.get("n") or 0)
    for i in range(n):
        if form.get(f"r{i}_del"):
            continue
        r = {}
        for c in tranzit.COLS:
            v = (form.get(f"r{i}_{c}") or "").strip()
            r[c] = to_num(v) if c in ("qty", "net", "gross", "value") and v else (v or None)
        if any(r.values()):
            rows.append(r)
    rep["rows"] = rows
    folder = os.path.join(db.OUTPUTS, f"u{u['id']}")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"tranzit_{jid}.xlsx")
    tranzit.fill(rows, path)
    db.ex("UPDATE jobs SET status='tayyor', result_json=?, xml_path=? WHERE id=?", (json.dumps(rep, ensure_ascii=False), path, jid))
    return FileResponse(path, filename=f"tranzit_{jid}.xlsx",
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ================================================================== Yordam markazi
def _grant_active(t):
    return bool(t and t["grant_until"] and t["grant_until"] > db.now())


@app.get("/help", response_class=HTMLResponse)
def help_page(request: Request):
    u = user(request)
    tickets = db.q("SELECT * FROM tickets WHERE user_id=? ORDER BY updated DESC", (u["id"],))
    jobs = db.q("SELECT id, module, decl_json, created FROM jobs WHERE user_id=? AND status NOT IN ('xato','ochirilgan') ORDER BY id DESC LIMIT 30", (u["id"],))
    MODN = {"decl": ("Deklaratsiya", "Декларация"), "check": ("Tekshiruv", "Проверка"), "tnved": ("TN VED kodi", "Код ТН ВЭД"),
            "tranzit": ("Tranzit Excel", "Транзит Excel")}
    jl = []
    for j in jobs:
        tail = (db.jload(j['decl_json'], {}) or {}).get('number') or j['created'][:10]
        mu, mr = MODN.get(j["module"], (j["module"], j["module"]))
        jl.append({"id": j["id"], "label": f"#{j['id']} · {mu} · {tail}", "label_ru": f"#{j['id']} · {mr} · {tail}"})
    return render(request, "help.html", u, tickets=tickets, jobs=jl)


@app.post("/help/new")
async def help_new(request: Request, subject: str = Form(...), text: str = Form(...), job_id: int = Form(0),
                   grant: str = Form(""), file: UploadFile = File(None)):
    u = user(request)
    if job_id and (not 0 < job_id < 2 ** 62 or not db.q("SELECT id FROM jobs WHERE id=? AND user_id=?", (job_id, u["id"]), one=True)):
        job_id = 0
    grant_until = (datetime.now() + timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S") if grant and job_id else None
    tid = db.ex("INSERT INTO tickets(user_id,job_id,subject,status,grant_until,created,updated) VALUES(?,?,?,?,?,?,?)",
                (u["id"], job_id or None, subject.strip(), "yangi", grant_until, db.now(), db.now()))
    await _add_msg(u, tid, text, file, is_admin=False)
    if grant_until:
        db.audit(u, "ruxsat berdi (24 soat)", f"ish #{job_id}", u["id"], f"murojaat #{tid}")
    from .extra import notify
    notify(f"Yangi murojaat #{tid} — {u['login']}\n{subject.strip()}\n{text.strip()[:300]}", "ticket")
    flash(request, "Murojaat yuborildi")
    return RedirectResponse(f"/help/{tid}", 303)


async def _add_msg(u, tid, text, file, is_admin, internal=False):
    fpath = fname = None
    if file and file.filename:
        saved = await save_uploads([file], os.path.join(db.UPLOADS, "tickets", f"t{tid}"))
        fpath, fname = saved[0]["path"], saved[0]["name"]
    if (text or "").strip() or fpath:
        db.ex("INSERT INTO ticket_msgs(ticket_id,author_id,is_admin,text,file_path,file_name,internal,created) VALUES(?,?,?,?,?,?,?,?)",
              (tid, u["id"], 1 if is_admin else 0, (text or "").strip(), fpath, fname, 1 if internal else 0, db.now()))
        db.ex("UPDATE tickets SET updated=? WHERE id=?", (db.now(), tid))


@app.get("/help/{tid}", response_class=HTMLResponse)
def help_thread(request: Request, tid: int):
    u = user(request)
    t = db.q("SELECT * FROM tickets WHERE id=? AND user_id=?", (tid, u["id"]), one=True)
    if not t:
        return RedirectResponse("/help", 303)
    msgs = db.q("SELECT * FROM ticket_msgs WHERE ticket_id=? AND internal=0 ORDER BY id", (tid,))
    log = db.q("SELECT * FROM audit WHERE owner_id=? AND (object=? OR reason=?) ORDER BY id DESC",
               (u["id"], f"ish #{t['job_id']}", f"murojaat #{tid}")) if t["job_id"] else []
    return render(request, "help_thread.html", u, t=t, msgs=msgs, log=log, granted=_grant_active(t), admin_view=False)


@app.post("/help/{tid}/reply")
async def help_reply(request: Request, tid: int, text: str = Form(""), file: UploadFile = File(None)):
    u = user(request)
    t = db.q("SELECT * FROM tickets WHERE id=? AND user_id=?", (tid, u["id"]), one=True)
    if t:
        await _add_msg(u, tid, text, file, is_admin=False)
        from .extra import notify
        notify(f"Murojaat #{tid} — {u['login']} javob yozdi:\n{(text or '').strip()[:300]}", "ticket")
        if t["status"] in ("yopilgan", "javob berildi"):     # mijoz yana yozdi — admin ro'yxatida yuqoriga chiqadi
            db.ex("UPDATE tickets SET status='yangi' WHERE id=?", (tid,))
    return RedirectResponse(f"/help/{tid}", 303)


@app.post("/help/{tid}/grant")
def help_grant(request: Request, tid: int, on: str = Form("")):
    u = user(request)
    t = db.q("SELECT * FROM tickets WHERE id=? AND user_id=?", (tid, u["id"]), one=True)
    if t and t["job_id"]:
        until = (datetime.now() + timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S") if on else None
        db.ex("UPDATE tickets SET grant_until=? WHERE id=?", (until, tid))
        db.audit(u, "ruxsat berdi (24 soat)" if on else "ruxsatni bekor qildi", f"ish #{t['job_id']}", u["id"], f"murojaat #{tid}")
    return RedirectResponse(f"/help/{tid}", 303)


@app.get("/help/file/{mid}")
def help_file(request: Request, mid: int):
    u = user(request)
    m = db.q("SELECT m.*, t.user_id owner FROM ticket_msgs m JOIN tickets t ON t.id=m.ticket_id WHERE m.id=?", (mid,), one=True)
    if not m or not m["file_path"] or (m["owner"] != u["id"] and u["role"] != "admin") or (m["internal"] and u["role"] != "admin"):
        return RedirectResponse("/help", 303)
    return FileResponse(m["file_path"], filename=m["file_name"])


# ================================================================== Tariflar
@app.get("/plans", response_class=HTMLResponse)
def plans(request: Request):
    u = user(request)
    from . import extra, payqr
    pays = db.q("SELECT * FROM payments WHERE user_id=? ORDER BY id DESC LIMIT 20", (u["id"],))
    cfg = extra.plans_cfg()
    amounts = {p: {m: extra.period_amount(p, m) for m in (1, 3, 6, 12)} for p in cfg}
    return render(request, "plans.html", u, cfg=cfg, show=extra.show_prices(), pays=pays, amounts=amounts,
                  pay_info=db.get_setting("pay_info") or "", disc=extra.YEAR_DISCOUNT, pi=payqr.info(db))


# ================================================================== Admin: murojaatlar
@app.get("/admin/tickets", response_class=HTMLResponse)
def admin_tickets(request: Request, status: str = ""):
    u = user(request, admin=True)
    sql = """SELECT t.*, us.login, (SELECT COUNT(*) FROM ticket_msgs m WHERE m.ticket_id=t.id) n FROM tickets t
             JOIN users us ON us.id=t.user_id"""
    args = []
    if status:
        sql += " WHERE t.status=?"
        args.append(status)
    rows = db.q(sql + " ORDER BY CASE t.status WHEN 'yangi' THEN 0 WHEN 'jarayonda' THEN 1 ELSE 2 END, t.updated DESC", args)
    return render(request, "admin_tickets.html", u, rows=rows, st=status, now=db.now())


@app.get("/admin/ticket/{tid}", response_class=HTMLResponse)
def admin_ticket(request: Request, tid: int):
    u = user(request, admin=True)
    t = db.q("SELECT t.*, us.login, us.name uname FROM tickets t JOIN users us ON us.id=t.user_id WHERE t.id=?", (tid,), one=True)
    if not t:
        return RedirectResponse("/admin/tickets", 303)
    msgs = db.q("SELECT * FROM ticket_msgs WHERE ticket_id=? ORDER BY id", (tid,))
    log = db.q("SELECT * FROM audit WHERE reason=? OR object=? ORDER BY id DESC", (f"murojaat #{tid}", f"ish #{t['job_id']}"))
    return render(request, "help_thread.html", u, t=t, msgs=msgs, log=log, granted=_grant_active(t), admin_view=True)


@app.post("/admin/ticket/{tid}/reply")
async def admin_ticket_reply(request: Request, tid: int, text: str = Form(""), internal: str = Form(""),
                             status: str = Form(""), file: UploadFile = File(None)):
    u = user(request, admin=True)
    if db.q("SELECT id FROM tickets WHERE id=?", (tid,), one=True):
        await _add_msg(u, tid, text, file, is_admin=True, internal=bool(internal))
        if status in ("yangi", "jarayonda", "javob berildi", "yopilgan"):
            db.ex("UPDATE tickets SET status=? WHERE id=?", (status, tid))
        elif text.strip() and not internal:
            db.ex("UPDATE tickets SET status='javob berildi' WHERE id=?", (tid,))
    return RedirectResponse(f"/admin/ticket/{tid}", 303)


@app.get("/admin/job/{jid}", response_class=HTMLResponse)
def admin_job(request: Request, jid: int, t: int = 0):
    u = user(request, admin=True)
    tk = db.q("SELECT * FROM tickets WHERE id=? AND job_id=?", (t, jid), one=True)
    j = db.q("SELECT * FROM jobs WHERE id=?", (jid,), one=True)
    if not j or not (j["user_id"] == u["id"] or _grant_active(tk)):
        flash(request, "Ruxsat yo'q: mijoz bu ishga kirish ruxsatini bermagan yoki muddati tugagan", "err")
        return RedirectResponse(f"/admin/ticket/{t}" if t else "/admin/tickets", 303)
    if j["user_id"] != u["id"]:
        db.audit(u, "hujjatlarni ko'rdi", f"ish #{jid}", j["user_id"], f"murojaat #{t}")
    files = db.jload(j["files_json"], [])
    if isinstance(files, dict):
        files = files.get("files") or []
    return render(request, "admin_job.html", u, j=j, t=tk, files=files,
                  decl=json.dumps(db.jload(j["decl_json"], {}), ensure_ascii=False, indent=2),
                  res=json.dumps(db.jload(j["result_json"], {}), ensure_ascii=False, indent=2)[:60000])


@app.get("/admin/job/{jid}/file/{i}")
def admin_job_file(request: Request, jid: int, i: int, t: int = 0):
    u = user(request, admin=True)
    tk = db.q("SELECT * FROM tickets WHERE id=? AND job_id=?", (t, jid), one=True)
    j = db.q("SELECT * FROM jobs WHERE id=?", (jid,), one=True)
    if not j or not (j["user_id"] == u["id"] or _grant_active(tk)):
        return RedirectResponse("/admin/tickets", 303)
    files = db.jload(j["files_json"], [])
    if isinstance(files, dict):
        files = files.get("files") or []
    if i >= len(files):
        return RedirectResponse(f"/admin/job/{jid}?t={t}", 303)
    if j["user_id"] != u["id"]:
        db.audit(u, "faylni ochdi", f"ish #{jid}", j["user_id"], f"murojaat #{t}: {files[i]['name']}")
    return FileResponse(files[i]["path"], filename=files[i]["name"])


@app.get("/admin/audit", response_class=HTMLResponse)
def admin_audit(request: Request):
    u = user(request, admin=True)
    rows = db.q("SELECT * FROM audit ORDER BY id DESC LIMIT 500")
    return render(request, "admin_audit.html", u, rows=rows)


# ================================================================== Admin: bilimlar bazasi
@app.get("/admin/kb", response_class=HTMLResponse)
def admin_kb(request: Request):
    u = user(request, admin=True)
    return render(request, "admin_kb.html", u, st=kb.get().stats(), files=kb.get().files, tz=tranzit.available())


@app.post("/admin/kb")
async def admin_kb_upload(request: Request, files: list[UploadFile] = File(...)):
    u = user(request, admin=True)
    os.makedirs(kb.KB_DIR, exist_ok=True)
    n = 0
    for f in files:
        if not f or not f.filename:
            continue
        name = os.path.basename(f.filename)
        if name.lower().endswith(".md"):
            open(os.path.join(kb.KB_DIR, name), "wb").write(await f.read())
            n += 1
        elif name.lower().endswith(".json"):
            try:
                bundle = json.loads((await f.read()).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                flash(request, "JSON fayl o'qilmadi", "err")
                return RedirectResponse("/admin/kb", 303)
            for fn, content in bundle.items():
                fn = os.path.basename(fn)
                if fn.lower().endswith(".md") and isinstance(content, str):
                    open(os.path.join(kb.KB_DIR, fn), "w", encoding="utf-8").write(content)
                    n += 1
        elif name.lower().endswith(".xlsx"):
            open(tranzit.TEMPLATE, "wb").write(await f.read())
            n += 1
    kb.reload()
    db.audit(u, "bilimlar bazasini yangiladi", f"{n} fayl")
    flash(request, f"Yuklandi: {n} fayl")
    return RedirectResponse("/admin/kb", 303)


# ================================================================== Admin: reestr eksport
@app.get("/admin/reestr.xlsx")
def admin_reestr_xlsx(request: Request):
    u = user(request, admin=True)
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Reestr"
    cols = ["hs", "regime", "descr", "price_cur", "cur", "price_usd", "unit", "disp", "origin", "post", "date",
            "number", "item_no", "method", "mxik", "ais_status", "ais_reg"]
    ws.append(["Kod", "Rejim", "Tavsif", "Narx (val.)", "Valyuta", "Narx $", "Birlik", "Jo'natish", "Kelib chiqish",
               "Post", "Sana", "YBD №", "Tovar №", "Usul", "MXIK", "AIS", "AIS ro'yxat raqami"])
    for r in db.q("SELECT * FROM reestr ORDER BY date DESC, id DESC"):
        ws.append([r[c] for c in cols])
    path = os.path.join(db.OUTPUTS, "reestr.xlsx")
    wb.save(path)
    db.audit(u, "reestrni eksport qildi")
    return FileResponse(path, filename=f"reestr_{datetime.now():%Y%m%d}.xlsx")


# ================================================================== Ogohlantirishlar (bosh sahifa)
def warnings_for(uid):
    out = []
    today = datetime.now().date()
    docs = db.q("""SELECT d.*, c.name cname, c.id cid FROM company_docs d JOIN companies c ON c.id=d.company_id
                   WHERE c.user_id=?""", (uid,))
    for d in docs:
        if d["valid_until"]:
            try:
                left = (datetime.fromisoformat(d["valid_until"]).date() - today).days
            except ValueError:
                left = None
            if left is not None and left < 0:
                out.append({"lvl": "err", "cid": d["cid"], "uz": f"{d['cname']}: «{d['title']}» muddati tugagan ({d['valid_until']})",
                            "ru": f"{d['cname']}: срок «{d['title']}» истёк ({d['valid_until']})"})
            elif left is not None and left <= 30:
                out.append({"lvl": "warn", "cid": d["cid"], "uz": f"{d['cname']}: «{d['title']}» muddati {left} kundan keyin tugaydi ({d['valid_until']})",
                            "ru": f"{d['cname']}: срок «{d['title']}» истекает через {left} дн. ({d['valid_until']})"})
        if d["kind"] == "contract" and d["amount"]:
            used = contract_used(d["company_id"], d["number"] or d["title"])
            pct = used / d["amount"] * 100 if d["amount"] else 0
            if pct >= 80:
                out.append({"lvl": "err" if pct >= 100 else "warn", "cid": d["cid"],
                            "uz": f"{d['cname']}: {d['number'] or d['title']} kontrakti summasining {pct:.0f}% i ishlatilgan",
                            "ru": f"{d['cname']}: по контракту {d['number'] or d['title']} использовано {pct:.0f}% суммы"})
    return out


def contract_used(company_id, number):
    used = 0.0
    for j in db.q("SELECT decl_json FROM jobs WHERE company_id=? AND module='decl' AND status='tayyor'", (company_id,)):
        d = db.jload(j["decl_json"], {}) or {}
        if str((d.get("contract") or {}).get("number") or "").strip() == str(number or "").strip():
            used += sum(float(it.get("invoice_value") or 0) for it in d.get("items") or [])
    return used


@app.post("/admin/backup")
def admin_backup(request: Request):
    u = user(request, admin=True)
    path = db.backup(force=True)
    db.audit(u, "zaxira nusxa", os.path.basename(path))
    flash(request, "Zaxira nusxa yaratildi")
    return RedirectResponse("/admin/settings", 303)


# ================================================================== Qonunchilik (Bojxona kodeksi + 2773-son yo'riqnoma)
@app.get("/qonun", response_class=HTMLResponse)
def qonun(request: Request, q: str = "", m: str = "", b: str = "", src: str = "kodeks"):
    u = user(request)
    from .regimes import KODEKS, KODEKS_RU, BOBLAR, BOBLAR_RU
    q = q.strip()[:80]
    src = "2773" if src == "2773" else "kodeks"
    uz, ru = (BOBLAR, BOBLAR_RU) if src == "2773" else (KODEKS, KODEKS_RU)
    key = b if src == "2773" else m

    def clean(t):
        return "\n".join(l for l in (t or "").split("\n")
                         if l.strip() not in ("Oldingi tahrirga qarang.", "Oldingi\xa0tahrirga\xa0qarang.",
                                              "См. предыдущую редакцию.")).strip()

    def view(d, k):
        v = d.get(k) or {}
        return {"title": v.get("title", ""), "text": clean(v.get("text")), "bob": v.get("bob", ""), "bolim": v.get("bolim", "")}

    item = None
    if key and (key in uz or key in ru):
        item = {"uz": view(uz, key), "ru": view(ru, key), "kind": src, "id": key}
        if not item["uz"]["title"]:
            item["uz"] = item["ru"]
        if not item["ru"]["title"]:
            item["ru"] = item["uz"]
    keys = list(uz) + [k for k in ru if k not in uz]
    if src == "kodeks":
        def _ord(k):
            d = "".join(ch for ch in k if ch.isdigit()) or "0"
            return (int(d[:3]) if len(d) > 3 else int(d), d, k)
        keys.sort(key=_ord)
    if item and key in keys:
        i = keys.index(key)
        item["prev"] = keys[i - 1] if i > 0 else None
        item["next"] = keys[i + 1] if i + 1 < len(keys) else None
    results = []
    if q:
        ql = q.lower()
        for k in keys:
            row, n, tscore = {"id": k}, 0, 0
            for lang, d in (("uz", uz), ("ru", ru)):
                v = d.get(k) or {}
                t, txt = v.get("title", ""), clean(v.get("text"))
                row["t_" + lang] = t
                hay = (t + "\n" + txt).lower()
                c = hay.count(ql)
                if c:
                    i = hay.find(ql)
                    row["s_" + lang] = (t + "\n" + txt)[max(0, i - 80): i + 160].replace("\n", " ")
                    n += c
                    tscore += t.lower().count(ql)
            if n:
                row["n"], row["ts"] = n, tscore
                row["t_uz"] = row.get("t_uz") or row.get("t_ru")
                row["t_ru"] = row.get("t_ru") or row.get("t_uz")
                results.append(row)
        results.sort(key=lambda r: (-r["ts"], -r["n"]))
        results = results[:60]
    elif not item:
        results = [{"id": k, "t_uz": (uz.get(k) or ru.get(k))["title"], "t_ru": (ru.get(k) or uz.get(k))["title"]} for k in keys]
    return render(request, "qonun.html", u, q=q, results=results, item=item, src=src)
