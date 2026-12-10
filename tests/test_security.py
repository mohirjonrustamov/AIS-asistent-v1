"""Foydalanuvchilar bir-birining ma'lumotini ko'ra olmasligi va o'zgartira olmasligi (IDOR himoyasi).

A foydalanuvchi har turdagi yozuv yaratadi; B foydalanuvchi ID bilan ishlaydigan barcha manzillarni
sinab ko'radi. Natija: na 200 javobida A ning ma'lumoti, na A ning yozuvlarida o'zgarish bo'lmasligi kerak.
"""
import json
import os

from conftest import login

MARK = "SIRLI-A-MARKER-7731"


def _seed(db, uid):
    data = os.environ["AIS_DATA"]
    p = os.path.join(data, "uploads", "a_secret.txt")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(MARK)
    now = db.now()
    ids = {}
    ids["cid"] = db.ex("INSERT INTO companies(user_id,name,inn,created) VALUES(?,?,?,?)", (uid, MARK, "123456789", now))
    ids["did"] = db.ex("INSERT INTO company_docs(company_id,kind,title,path,created) VALUES(?,?,?,?,?)",
                       (ids["cid"], "kontrakt", MARK, p, now))
    files = json.dumps([{"name": "a.txt", "path": p}])
    for m in ("decl", "check", "tnved", "tranzit"):
        ids[m] = db.ex("INSERT INTO jobs(user_id,company_id,module,status,files_json,decl_json,ai_json,result_json,created) "
                       "VALUES(?,?,?,?,?,?,?,?,?)", (uid, ids["cid"], m, "tayyor", files, json.dumps({"x": MARK}),
                                                    json.dumps({"x": MARK}), json.dumps({"x": MARK}), now))
    ids["tid"] = db.ex("INSERT INTO tickets(user_id,subject,created,updated) VALUES(?,?,?,?)", (uid, MARK, now, now))
    ids["mid"] = db.ex("INSERT INTO ticket_msgs(ticket_id,author_id,text,file_path,file_name,created) VALUES(?,?,?,?,?,?)",
                       (ids["tid"], uid, MARK, p, "a.txt", now))
    ids["pid"] = db.ex("INSERT INTO payments(user_id,plan,months,amount,file_path,created) VALUES(?,?,?,?,?,?)",
                       (uid, "Standart", 1, 1, p, now))
    ids["gid"] = db.ex("INSERT INTO goods(user_id,hs,descr,dkey,updated) VALUES(?,?,?,?,?)", (uid, "8481", MARK, "k", now))
    ids["iid"] = db.ex("INSERT INTO inbox(user_id,src,name,path,created) VALUES(?,?,?,?,?)", (uid, "bot", MARK, p, now))
    ids["lid"] = db.ex("INSERT INTO client_links(user_id,token,label,created) VALUES(?,?,?,?)", (uid, "tok-a-1", MARK, now))
    return ids


def _snapshot(db, uid):
    out = {}
    for t in ("companies", "jobs", "tickets", "goods", "inbox", "client_links", "payments"):
        out[t] = [dict(r) for r in db.q(f"SELECT * FROM {t} WHERE user_id=? ORDER BY id", (uid,))]
    out["company_docs"] = [dict(r) for r in db.q("SELECT d.* FROM company_docs d JOIN companies c ON c.id=d.company_id "
                                                 "WHERE c.user_id=? ORDER BY d.id", (uid,))]
    out["user"] = dict(db.q("SELECT plan,credits,role,active FROM users WHERE id=?", (uid,), one=True))
    return out


def test_other_user_cannot_read_or_change(client, db_mod):
    a = login(client, db_mod, "izol_a")
    ids = _seed(db_mod, a)
    before = _snapshot(db_mod, a)
    # nazorat: egasi o'zi ko'ra oladi (aks holda test hech narsani tekshirmagan bo'lardi)
    assert MARK in client.get(f"/company/{ids['cid']}").text
    assert MARK in client.get(f"/company/{ids['cid']}/doc/{ids['did']}/file").text
    client.cookies.clear()
    login(client, db_mod, "izol_b")

    c, d = ids["cid"], ids["did"]
    gets = [f"/company/{c}", f"/company/{c}/doc/{d}/file", f"/decl/{ids['decl']}", f"/decl/{ids['decl']}/f/0",
            f"/decl/{ids['decl']}/xml", f"/job/{ids['decl']}/status", f"/check/{ids['check']}", f"/tnved/{ids['tnved']}",
            f"/tranzit/{ids['tranzit']}", f"/help/{ids['tid']}", f"/help/file/{ids['mid']}", f"/inbox/{ids['iid']}/file",
            f"/admin/payment/{ids['pid']}/file", f"/admin/ticket/{ids['tid']}", f"/admin/job/{ids['decl']}",
            f"/admin/job/{ids['decl']}/file/0"]
    for path in gets:
        r = client.get(path, follow_redirects=True)
        assert MARK not in r.text, f"B {path} orqali A ning ma'lumotini ko'rdi"

    posts = [f"/company/{c}/doc", f"/company/{c}/doc/{d}/edit", f"/company/{c}/doc/{d}/delete", f"/company/{c}/edit",
             f"/company/{c}/ais-sync", f"/company/{c}/req", f"/company/{c}/broker_contract",
             f"/decl/{ids['decl']}/build", f"/job/{ids['decl']}/delete", f"/decl/{ids['decl']}/delete",
             f"/job/{ids['decl']}/ais", f"/tranzit/{ids['tranzit']}/excel", f"/help/{ids['tid']}/reply",
             f"/help/{ids['tid']}/grant", f"/tovarlar/{ids['gid']}/edit", f"/tovarlar/{ids['gid']}/delete",
             f"/inbox/{ids['iid']}/delete", f"/inbox/links/{ids['lid']}", f"/admin/payment/{ids['pid']}",
             f"/admin/users/{a}", f"/admin/users/{a}/credits", f"/admin/users/{a}/until", f"/admin/users/{a}/2fa-reset",
             f"/admin/ticket/{ids['tid']}/reply"]
    form = {"name": "HACK", "title": "HACK", "hs": "0000", "descr": "HACK", "plan": "Pro", "credits": "999",
            "role": "admin", "active": "0", "text": "HACK", "status": "qabul", "action": "approve", "until": "2099-01-01",
            "inn": "999999999", "notes": "HACK", "kind": "kontrakt"}
    for path in posts:
        r = client.post(path, data=form, follow_redirects=True)
        assert MARK not in r.text, f"B {path} orqali A ning ma'lumotini ko'rdi"

    assert _snapshot(db_mod, a) == before, "B A ning yozuvlarini o'zgartirdi"


def test_xml_with_entities_rejected(tmp_path):
    import pytest
    from gtd import safexml
    from gtd.parse import parse_xml
    bomb = b'<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;">]><T><T1>&b;</T1></T>'
    p = tmp_path / "bomb.xml"
    p.write_bytes(bomb)
    with pytest.raises(safexml.ParseError):
        parse_xml(str(p))
    with pytest.raises(safexml.ParseError):
        safexml.fromstring(bomb)
    assert safexml.fromstring(b"<a><b>1</b></a>").find("b").text == "1"
