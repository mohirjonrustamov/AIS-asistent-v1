"""O'zbekiston Markaziy banki (cbu.uz) kurslari — AIS ham shu kurslardan foydalanadi."""
import json
import time
import urllib.error
import urllib.request

from . import db

URL = "https://cbu.uz/uz/arkhiv-kursov-valyut/json/all/{date}/"
_MISS = {}          # cbu.uz javob bermagan sanalar: 10 daqiqa qayta so'ralmaydi (har sahifa 10 s kutmasin)


def get(date_iso: str) -> dict:
    """{"840": 11973.48, "USD": 11973.48, ...} — 1 birlik uchun so'm. Xato bo'lsa {}."""
    key = f"cbu_{date_iso}"
    cached = db.get_setting(key)
    if cached:
        return json.loads(cached)
    if time.time() - _MISS.get(date_iso, 0) < 600:
        return {}
    try:
        req = urllib.request.Request(URL.format(date=date_iso), headers={"User-Agent": "AIS-asistent"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read().decode("utf-8"))
        out = {}
        for x in data:
            v = round(float(x["Rate"]) / float(x.get("Nominal") or 1), 6)
            out[x["Code"]] = v
            out[x["Ccy"]] = v
        if out:
            db.set_setting(key, json.dumps(out))
        else:
            _MISS[date_iso] = time.time()
        return out
    except (urllib.error.URLError, ValueError, KeyError, TimeoutError, OSError):
        _MISS[date_iso] = time.time()
        return {}
