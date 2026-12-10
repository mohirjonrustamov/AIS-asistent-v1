"""MXIK (ИКПУ) — tasnif.soliq.uz katalogidan avtomatik topish.

MXIK 17 xonali: guruh(3) · sinf(5) · pozitsiya(8) · subpozitsiya(11) · brend(14) · atribut(17).
Sinf kodi TN VED ning dastlabki 4 raqamiga mos: 3901 -> 03901. Shuning uchun:
  1) TN VED kodidan sinf -> pozitsiyalar -> subpozitsiyalar (bazaviy MXIK = subpozitsiya + "000000");
  2) tavsif bo'yicha qidiruv shu sinf ichida qo'shimcha nomzod beradi;
  3) bir nechta nomzod bo'lsa — AI tavsifga qarab tanlaydi; kod tasnif.soliq.uz da borligi tekshiriladi.
"""
import json
import re
import time
import urllib.parse
import urllib.request

BASE = "https://tasnif.soliq.uz/api/cls-api"
_CACHE = {}
TTL = 6 * 3600


class MxikError(Exception):
    pass


def _get(path, **params):
    url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    hit = _CACHE.get(url)
    if hit and time.time() - hit[0] < TTL:
        return hit[1]
    req = urllib.request.Request(url, headers={"User-Agent": "AIS-asistent/1.0", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        raise MxikError(f"tasnif.soliq.uz bilan aloqa yo'q ({type(e).__name__})")
    _CACHE[url] = (time.time(), data)
    if len(_CACHE) > 2000:
        try:
            _CACHE.pop(next(iter(_CACHE)), None)
        except (RuntimeError, StopIteration):      # parallel oqimlar bir vaqtda o'zgartirsa
            pass
    return data


def norm(code):
    d = re.sub(r"\D", "", code or "")
    return d if len(d) == 17 else None


def class_of_hs(hs):
    d = re.sub(r"\D", "", hs or "")
    return "0" + d[:4] if len(d) >= 4 else None


def card(code, lang="ru"):
    """MXIK kartasi (nomi, guruh, birliklar) yoki None."""
    c = norm(code)
    if not c:
        return None
    try:
        d = _get("/mxik/get/by-mxik", mxikCode=c, lang=lang)
    except MxikError:
        raise
    if not isinstance(d, dict) or not d.get("mxikCode"):
        return None
    return {"code": d["mxikCode"], "name": d.get("mxikName") or d.get("subPositionName"),
            "path": " › ".join(x for x in (d.get("className"), d.get("positionName"), d.get("subPositionName")) if x),
            "unit": d.get("unitName") or d.get("commonUnitName")}


def candidates(hs, text="", lang="ru", limit=40):
    """TN VED kodi (va tavsif) bo'yicha bazaviy MXIK nomzodlari."""
    cls = class_of_hs(hs)
    out, seen = [], set()

    def add(code, name, path):
        if code and code not in seen and len(out) < limit:
            seen.add(code)
            out.append({"code": code, "name": name, "path": path})

    if cls:
        pos = _get("/position/short-info", classCode=cls, page=0, size=50, lang=lang).get("data") or []
        from concurrent.futures import ThreadPoolExecutor

        def subs_of(p):                                  # 15 ta so'rov ketma-ket emas — parallel (kutish ~10 barobar kam)
            try:
                return _get("/subposition/short-info", positionCode=p["code"], page=0, size=100, lang=lang).get("data") or []
            except MxikError:
                return []
        with ThreadPoolExecutor(max_workers=8) as ex:
            for p, subs in zip(pos[:15], ex.map(subs_of, pos[:15])):
                for s in subs:
                    add(s["code"] + "000000", s.get("name"), p.get("name") or "")
    words = (text or "").strip()
    if words:
        try:
            res = _get("/mxik/search-subposition", search_text=words[:80], page=0, size=30, lang=lang)
            for it in ((res.get("data") or {}).get("content") or []):
                if not cls or (it.get("classCode") == cls):
                    add(it.get("mxikCode"), it.get("mxikName") or it.get("subPositionName"),
                        " › ".join(x for x in (it.get("positionName"), it.get("subPositionName")) if x))
        except MxikError:
            pass
    return out


PICK_TOOL = {
    "name": "mxik_tanlash",
    "description": "Har bir tovar uchun ro'yxatdagi eng mos MXIK nomzodini tanlash",
    "input_schema": {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
        "i": {"type": "integer", "description": "tovar tartib raqami (0 dan)"},
        "code": {"type": "string", "description": "tanlangan nomzodning 17 xonali kodi; mos nomzod bo'lmasa bo'sh"},
        "confidence": {"type": "number", "description": "0..1"},
        "why": {"type": "string", "description": "qisqa sabab (o'zbekcha)"}}, "required": ["i", "code", "confidence"]}}},
        "required": ["items"]},
}


def pick_many(goods, user_id=None, job_id=None):
    """goods: [{hs, description}] -> [{code, name, path, confidence, why, alts}] (har tovar uchun yoki None)."""
    from . import ai
    from concurrent.futures import ThreadPoolExecutor

    def cand(g):
        try:
            return candidates(g.get("hs"), g.get("description", ""))
        except MxikError:
            return []
    with ThreadPoolExecutor(max_workers=6) as ex:     # tovarlar bo'yicha ham parallel
        cands = list(ex.map(cand, goods))
    result = [None] * len(goods)
    ask = []
    for i, cs in enumerate(cands):
        if len(cs) == 1:
            result[i] = {**cs[0], "confidence": 0.9, "why": "TN VED sinfida yagona subpozitsiya", "alts": []}
        elif len(cs) > 1:
            ask.append(i)
    if ask:
        lines = []
        for i in ask:
            g = goods[i]
            lines.append(f"TOVAR {i}: TN VED {g.get('hs')} — {g.get('description', '')[:400]}")
            for c in cands[i]:
                lines.append(f"   {c['code']} | {c['path']} › {c['name']}")
        system = ("Siz O'zbekiston MXIK (ИКПУ, tasnif.soliq.uz) katalogi bo'yicha mutaxassissiz. Har bir tovar uchun "
                  "FAQAT berilgan nomzodlardan tovar tavsifiga eng mos keladigan bitta MXIK ni tanlang. "
                  "Material, ishlov berish darajasi, vazifasini hisobga oling. Mos nomzod bo'lmasa code bo'sh qoldiring.")
        main, _strong, _ = ai.models()
        try:
            out = ai._call(main, system, [{"type": "text", "text": "\n".join(lines)}], PICK_TOOL, user_id, job_id)
            for r in out.get("items") or []:
                i = r.get("i")
                if i in ask:
                    hit = next((c for c in cands[i] if c["code"] == norm(r.get("code"))), None)
                    if hit:
                        result[i] = {**hit, "confidence": float(r.get("confidence") or 0), "why": r.get("why") or "",
                                     "alts": [c for c in cands[i] if c["code"] != hit["code"]][:5]}
        except Exception:
            pass
    return result


def fill_decl(decl, user_id=None, job_id=None):
    """Deklaratsiya tovarlariga MXIK qo'yadi. Mavjud kod TN VED sinfiga mos kelmasa — almashtiradi.
    Qaytaradi: ogohlantirishlar ro'yxati (o'zbekcha)."""
    items = decl.get("items") or []
    need, notes = [], []
    for n, it in enumerate(items):
        cls = class_of_hs(it.get("hs"))
        cur = norm(it.get("mxik"))
        if cur and cls and cur.startswith(cls):
            continue
        if cur and cls:
            notes.append({"uz": f"{n + 1}-tovar: MXIK {cur} TN VED {it.get('hs')} sinfiga mos emas — qayta tanlandi",
                          "ru": f"Товар {n + 1}: ИКПУ {cur} не соответствует классу ТН ВЭД {it.get('hs')} — подобран заново"})
        need.append(n)
    if not need:
        return notes
    try:
        picks = pick_many([{"hs": items[n].get("hs"), "description": items[n].get("description", "")} for n in need],
                          user_id, job_id)
    except Exception:
        return notes + [{"uz": "MXIK avtomatik topilmadi: tasnif.soliq.uz bilan aloqa yo'q", "ru": "ИКПУ не подобран: нет связи с tasnif.soliq.uz"}]
    auto = decl.setdefault("_mxik_auto", {})
    for n, p in zip(need, picks):
        if p:
            items[n]["mxik"] = p["code"]
            auto[str(n)] = {"name": p["name"], "path": p["path"], "conf": p.get("confidence"), "why": p.get("why", ""),
                            "alts": p.get("alts", [])}
            if (p.get("confidence") or 0) < 0.7:
                notes.append({"uz": f"{n + 1}-tovar: MXIK {p['code']} ishonch past — tekshiring",
                              "ru": f"Товар {n + 1}: ИКПУ {p['code']} — низкая уверенность, проверьте"})
        else:
            notes.append({"uz": f"{n + 1}-tovar: mos MXIK topilmadi — qo'lda kiriting (tasnif.soliq.uz)",
                          "ru": f"Товар {n + 1}: подходящий ИКПУ не найден — введите вручную (tasnif.soliq.uz)"})
    return notes
