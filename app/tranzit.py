"""Tranzit deklaratsiyasi Excel shabloni (bojxona shabloni 2.xlsx): ma'lumotnomalar va to'ldirish."""
import os

from openpyxl import load_workbook

from . import db

TEMPLATE = os.path.join(db.DATA, "kb", "tranzit_shablon.xlsx")
MAIN_SHEET = "Информация о товара"
FIRST_ROW = 3     # 2-qatorga teginilmaydi (СП havolalari)
COLS = ["hs", "brand", "description", "origin", "pkg", "unit", "qty", "net", "gross", "value", "currency"]


def available():
    return os.path.exists(TEMPLATE)


def lists_text():
    """СП1–СП4 ma'lumotnomalari: AIga qisqa ko'rinishda."""
    wb = load_workbook(TEMPLATE, read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets:
        if ws.title in (MAIN_SHEET, "Образец"):
            continue
        rows = []
        for r in ws.iter_rows(min_row=4, values_only=True):
            if r and len(r) >= 3 and r[1] is not None:
                rows.append(f"{r[1]}={r[2]}" + (f" ({r[3]})" if len(r) > 3 and r[3] and r[3] != r[1] else ""))
        out.append(f"[{ws.title}] " + "; ".join(rows))
    return "\n".join(out)


def codes():
    """Tekshiruv uchun: har bir СП ro'yxatidagi ruxsat etilgan kodlar."""
    wb = load_workbook(TEMPLATE, read_only=True, data_only=True)
    res = {}
    for ws in wb.worksheets:
        if ws.title in (MAIN_SHEET, "Образец"):
            continue
        key = "СП" + ws.title.split("СП")[-1].strip(" )") if "СП" in ws.title else ws.title
        res[key] = {str(r[1]) for r in ws.iter_rows(min_row=4, values_only=True) if r and len(r) > 1 and r[1] is not None}
    return res


def fill(rows, out_path):
    wb = load_workbook(TEMPLATE)
    ws = wb[MAIN_SHEET]
    for i, row in enumerate(rows):
        for j, key in enumerate(COLS):
            v = row.get(key)
            if v in (None, ""):
                continue
            if key in ("origin", "pkg", "unit", "currency"):
                v = str(v).zfill(3)
            elif key == "hs":
                v = str(v).replace(" ", "")
            ws.cell(row=FIRST_ROW + i, column=j + 1, value=v)
    wb.save(out_path)
    return out_path


def check(rows):
    """Kodlar ma'lumotnomada bormi — yo'q bo'lsa ogohlantirish."""
    try:
        c = codes()
    except Exception:
        return []
    keymap = {"origin": "СП1", "pkg": "СП2", "unit": "СП3", "currency": "СП4"}
    warn = []
    for i, r in enumerate(rows, 1):
        for k, sp in keymap.items():
            v = str(r.get(k) or "").zfill(3)
            allowed = c.get(sp)
            if allowed and v not in allowed:
                warn.append({"uz": f"{i}-qator: «{k}» kodi {v} {sp} ro'yxatida yo'q",
                             "ru": f"Строка {i}: код «{k}» {v} отсутствует в справочнике {sp}"})
    return warn
