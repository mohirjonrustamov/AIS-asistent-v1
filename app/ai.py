"""Claude API bilan ishlash: hujjatlardan yuk ma'lumotini ajratish va hujjatlarni solishtirish.

Hujjatlar (PDF, rasm, Excel) to'g'ridan-to'g'ri modelga yuboriladi. Javob majburiy "tool"
orqali faqat JSON ko'rinishida olinadi. Avval arzon model (Haiku), ishonch past yoki xato
bo'lsa — kuchliroq model (Sonnet).
"""
import base64
import io
import json
import mimetypes
import os
import re

from . import db

DEFAULT_PRICES = {  # $ / 1 mln token: kirish, chiqish
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
}

SHIP_KEYS = ["exporter", "trade_country", "dispatch_country", "currency", "delivery", "transport",
             "border_post", "previous_doc", "warehouse", "invoice", "contract", "documents", "items",
             "inland_transport_usd", "post", "container", "payment_doc",
             # AIS bazasidagi 149 juft ketma-ket deklaratsiya bo'yicha: bular ham yukdan yukka o'zgaradi
             "transport_costs", "responsible", "inspection", "cv_method", "P61T1", "P62T1", "P47T1", "P55T1"]
# patch'da null berilsa — shablondagi qiymat o'chiriladi (masalan yangi yuk tranzitsiz keldi)
DEEP = {"responsible", "payment_doc", "inspection"}
NULLABLE = {"previous_doc", "warehouse", "transport_costs", "inland_transport_usd", "contract"}

EXTRACT_RULES = """You prepare an Uzbekistan customs cargo declaration (ГТД, AIS «Декларант») for a customs broker,
in the customs regime named in the task (BOJXONA REJIMI: direction ИМ/ЭК/ТР and regime code).

SOURCES, IN ORDER OF PRIORITY (a higher source always wins):
1. Instruction No. 2773 (the chapter for this regime, given in the task) and the Customs Code articles — WHICH boxes are filled
   in this regime and HOW. A box the chapter does not list (or the AIS table marks closed) stays null, whatever the template has.
2. The NEW shipment documents (invoice, packing list, CMR/СМГС/AWB, transit declaration, contracts...) — every value that
   belongs to this shipment.
3. The company's stored long-term documents (contracts, specifications, certificates, power of attorney).
4. The TEMPLATE — only the company's constant data (requisites, broker, responsible person) and the STYLE of descriptions.
   It may come from another shipment or even another company of the same regime: never copy its shipment values
   (transport, vehicle numbers, container, countries, border post, invoice, documents, goods) into the new declaration.

Return, through the tool, a PATCH with the keys of the template for the NEW shipment. null / empty template keys are
UNKNOWN yet — fill each one from the documents if the instruction says the box is filled in this regime:
the foreign party (see below), trade_country, dispatch_country / dest_country, currency (numeric), delivery {incoterm, code, place,
P53T1 (payment form from the contract: 10 prepayment, 20 letter of credit, 30 bank guarantee, 40 collection,
50 payment after import, 60 consignment, 70 barter, 80 free of charge), P241T1}, transport, container, border_post,
invoice, contract, items. If a value is truly absent from all documents leave it null and add a warning.

Parties (who is in which box):
- IMPORT (ИМ, НД): the company is box 8 (consignee) — NOT in the patch. Box 2 «exporter» = the foreign sender from the documents.
- EXPORT (ЭК): the company is box 2 (exporter) and box 9 — NOT in the patch. Box 8 «consignee» {name, address} = the foreign
  buyer/receiver from the documents; dest_country (box 17) = numeric code of the destination country.
- TRANSIT (ТР): box 2 «exporter» and box 8 «consignee» are the sender and receiver from the transport documents;
  the company (carrier) is box 9. dispatch_country (15) and dest_country (17) from the documents.

Hard rules:
- Never invent. Every value must come from the new documents, the stored company documents, or (only for company constants)
  the template. If you had to guess, set source "taxmin" and add a warning.
- Dates: ISO YYYY-MM-DD. Countries and currencies: numeric codes (860 Uzbekistan, 156 China, 398 Kazakhstan, 643 Russia,
  792 Turkey, 364 Iran, 276 Germany, 380 Italy, 233 Estonia, 840 USD, 978 EUR, 643 RUB, 156 CNY).
- Transit declaration number has the form POST/DD.MM.YYYY/NUMBER, e.g. 27001/04.11.2026/0380733:
  previous_doc.post = POST, previous_doc.date = that date, previous_doc.number = NUMBER, previous_doc.crossed = border crossing date;
  border_post = POST. Vehicle number for transport.departure and transport.border comes from the transit declaration first,
  then CMR. Vehicle country: from documents; if only inferred from the plate format, source "taxmin".
- transport.border_mode / inland_mode (box 25/26) from the transport documents, never from the template:
  "30" road (CMR, truck plate numbers), "20" rail (СМГС railway bill, 8-digit wagon numbers), "40" air (AWB), "10" sea.
  transport.departure.type / border.type: "АВТО", "ЖД", "АВИА", "МОРЕ" accordingly.
- container (box 19): "1" only when the documents show a container number (4 letters + 7 digits, e.g. TCLU8272180);
  a truck/trailer without a container is "0". When "1", ALWAYS write the number into every item that is in that
  container: items[].container = {"number": "CSKU8982363", "part": null} (box 31 item 3; SMGS/bill of lading/CMR show it
  next to the size code like «45G1 1X40»). A wagon number (8 digits) or a truck plate is NOT a container number.
- items: description in Russian, in the same style as the template descriptions for similar goods (if any); keep the
  document's product name, model, grade, size. One item per HS code / per invoice line as the template does it.
  hs: 10 digits. gross/net: kg. invoice_value: in invoice currency (for processing regimes — what the chapter says for box 42).
  qty + qty_unit from the invoice. places / pkg_count / pkg_type: from the packing list. origin: numeric country code
  (only if box 34 is filled in this regime).
  duty_rate: the template's rate only if the HS code is the same; otherwise null and add a warning.
  P30T2 (box 31 line 11): leave null (the company's setting is applied) unless the contract EXPLICITLY says the goods are
  bought under state procurement ("01") or explicitly not ("02").
  Special payments (only when they apply): duty_min {"amount", "cur", "per": "kg"|"шт"} for «20%, но не менее 0,7 долл.США за кг»;
  duty_rate_21 — additional duty (payment 21) when the origin is not confirmed; excise_rate — excise % (payment 27);
  extra_fees [{"type": "79", "mult": 120}] — fees in БРВ.
- documents (box 44): ONLY codes from the classifier, and only the ones this regime uses (see the chapter: e.g. customs warehouse — 809 warehouse contract and
  905 storage reason, no contract 301; temporary storage — 809, 905; free warehouse — 810; refusal — 817; destruction — 818;
  temporary import/export — 303 lease). Shipment documents (220 invoice, 202 CMR / 207 СМГС / 205 AWB, 222 PL) from the new
  documents; long-term company documents (power of attorney 899 etc.) may stay. No duplicates.
- Box 44 codes: use ONLY the classifier below (code + abbreviation). Every NEW document that confirms declared data gets
  its code: 220 invoice, 202 CMR / 207 СМГС / 205 AWB, 301 contract, 307 specification, 701 certificate of origin СТ-1
  (number = certificate number only, e.g. RUUZ6012906839 — not the blank number), 804 export declaration of the country of
  dispatch, 851 letter/document allowing clearance without a conformity certificate, 875 MXIK, 899 power of attorney.
  The packing list (222) is NOT written in box 44 (AIS practice). A document without number: number "Б/Н".
- Box C (payment_doc): the IDN of the foreign trade contract in the Unified electronic system of foreign trade operations,
  written as 5 groups «203556638 312916348 26 02 00001» = bank_inn, payer_inn (importer), P97T1 (year, 2 digits),
  P98T1 (type, 2 digits), number (5 digits). It goes to payment_doc, NEVER to documents (code 306 is only the IDN of a
  carrier contract with a non-resident carrier). Also put the whole 27-digit IDN exactly as printed (digits only) into
  payment_doc.idn — the program splits it itself.
- Box C entry date (previous_doc.crossed): date of the stamp at the border post / date the transit declaration was issued
  at the border post. If the transit declaration number is BORDERPOST/DD.MM.YYYY/NUMBER, crossed = that date (source "tranzit").
  Never estimate it from CMR/invoice dates or arrival at the inland post: if neither is shown, crossed = null.
- post (box 7): the customs post where this declaration is filed — the destination post of the transit declaration
  (box 53) or the post named in the documents/letters; null if not shown.
- delivery.code: the 2-digit numeric code of the incoterm (EXW 01, FCA 02, FAS 03, FOB 04, CFR 05, CIF 06, CPT 07, CIP 08,
  DAP 14, DDP 13...), delivery.incoterm: the letters. P61T1 (box 24 left): nature of transaction code (01 sale).
  P62T1 (box 24 right): NUMERIC code of the settlement currency of the contract (840 USD, 978 EUR, 643 RUB...) — the
  currency in which the contract price/amount is stated. Use a different currency ONLY if the contract explicitly says
  payment is made in it; conversion/exchange-rate clauses do not change it. If unsure, use the invoice currency.
- responsible (box 50): the person from the power of attorney / task: name (full), position («Сотрудник» if not stated),
  phone, pinfl (14 digits of THIS person — never the declarant's), poa_number, poa_date, poa_valid_until.
- items.goods_info: manufacturer, trademark («БЕЗ МАРКИ» when none), model, year (4 digits), tech_params — technical
  parameters of equipment (purpose, power, capacity...) for box 31 line 10.
- invoice: list of {number, date}. contract: {number, date} — only if this regime uses a contract.
- previous_doc (box 40): if there is NO transit / previous declaration, return null.
  warehouse (box 49): customs warehouse / temporary storage licence {license, license_date} only if the documents show it.
- transport_costs (box 45 additions, only regimes with customs value / DTS): costs to the border when the terms
  (EXW, FCA, FOB...) do not include them. Each: {item, code ("17"), currency, amount, place, sum_uzs}. [] when none.
- inspection (box 30): from the transit declaration / CMR destination (warehouse licence like «1706/0013» or SOATO + address).
- responsible (box 50): the person from the stored power of attorney / template; the obligation text of this regime is added
  automatically by the program — do not write it yourself.
- cv_method normally "1"; P61T1 / P62T1 (box 24) — from the contract/invoice, only if box 24 is filled in this regime.
- items.hs_alt: every OTHER 10-digit HS code printed in the documents for this item (e.g. invoice «Customs code
  2842100008 / 3824999999», a different code in the CMR or the certificate of origin), without the chosen hs; [] when none.
- items.P16T2 (box 37, previous procedure): "00" straight from transit, "74" from a customs warehouse.
- Compare the new documents with each other: weights, sums, invoice numbers, HS codes, vehicle numbers, dates.
  Put every discrepancy and every missing document required by the chapter into warnings, short and concrete, each warning
  in two languages: {"uz": "... (Uzbek, Latin script)", "ru": "... (Russian)"}.
- sources: a flat map "field path" -> short source label, e.g. {"items.0.gross": "PL 244", "previous_doc": "tranzit",
  "transport.departure.country": "taxmin"}.
- doc_index: one entry per document found in the uploaded files: {file: exact file name, page: 1-based page where it
  starts (1 for images), kind: one of invoice, packing, cmr, contract, econtract, coo, cert, transit, poa, letter, other,
  number}. One scanned PDF often holds several documents (CMR + packing list + invoice) — list each with its page.
- confidence: 0..1, your honest confidence that the patch is correct and complete.
"""

def _docs44_list():
    try:
        with open(os.path.join(os.path.dirname(__file__), "kb2773", "docs44.json"), encoding="utf-8") as f:
            return "\n".join(f"{x['n']} {x.get('code_ru') or ''} — {(x.get('name_ru') or '')[:70]}" for x in json.load(f))
    except (OSError, ValueError, KeyError):
        return ""


EXTRACT_RULES += "\nBOX 44 CLASSIFIER (code, abbreviation, name):\n" + _docs44_list() + "\n"

CHECK_RULES = """You are a senior customs broker in Uzbekistan. Compare the shipment documents with each other
(and with the company's stored contracts/certificates if given) before a customs declaration is made.
Short and concrete. Do not invent facts; only what is visible in the documents.
Every human-readable text is given in two languages as {"uz": "... (Uzbek, Latin script)", "ru": "... (Russian)"}.
- docs: short labels of the documents (e.g. "INV 244", "PL 244", "CMR 307644", "Tranzit"), used as keys in values.
- matches: rows of a comparison table: field ({uz, ru}: invoice number, gross/net weight, value, HS code, vehicle, sender ID,
  dates, terms...) and the value in each document ({"doc label": "value"}); mark ok=false when values differ.
- mismatches: each discrepancy with the documents involved.
- missing: documents needed for the IM-40 declaration that are absent (payment proof, insurance for CIP/CIF,
  quality certificate, transit declaration, power of attorney...), with why.
- summary: 1-3 sentences.
"""

BI = {"type": "object", "properties": {"uz": {"type": "string"}, "ru": {"type": "string"}}}

EXTRACT_TOOL = {
    "name": "natija",
    "description": "Yangi yuk uchun shablonga patch",
    "input_schema": {
        "type": "object",
        "properties": {
            "patch": {"type": "object"},
            "sources": {"type": "object"},
            "doc_index": {"type": "array", "items": {"type": "object", "properties": {
                "file": {"type": "string"}, "page": {"type": "integer"}, "kind": {"type": "string"},
                "number": {"type": "string"}}}},
            "warnings": {"type": "array", "items": BI},
            "confidence": {"type": "number"},
        },
        "required": ["patch", "warnings", "confidence"],
    },
}

CHECK_TOOL = {
    "name": "hisobot",
    "description": "Hujjatlarni solishtirish hisoboti",
    "input_schema": {
        "type": "object",
        "properties": {
            "docs": {"type": "array", "items": {"type": "string"}},
            "matches": {"type": "array", "items": {"type": "object", "properties": {
                "field": BI, "values": {"type": "object"}, "ok": {"type": "boolean"}}}},
            "mismatches": {"type": "array", "items": BI},
            "missing": {"type": "array", "items": BI},
            "summary": BI,
        },
        "required": ["matches", "mismatches", "missing", "summary"],
    },
}


class AIError(Exception):
    pass


def _file_block(path: str, label: str):
    mime = mimetypes.guess_type(path)[0] or ""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        data = base64.standard_b64encode(open(path, "rb").read()).decode()
        return [{"type": "text", "text": f"--- Hujjat: {label}"},
                {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": data}}]
    if mime in ("image/jpeg", "image/png", "image/gif", "image/webp"):
        data = base64.standard_b64encode(open(path, "rb").read()).decode()
        return [{"type": "text", "text": f"--- Hujjat (rasm): {label}"},
                {"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}}]
    if ext == ".xls":
        head = open(path, "rb").read(8)
        if head[:2] == b"PK":                     # aslida .xlsx (nomi .xls qilib saqlangan)
            ext = ".xlsx"
        elif head[:8] != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":  # Excel 97-2003 emas — HTML/XML ko'rinishidagi «Excel» eksport
            return [{"type": "text", "text": f"--- Hujjat (Excel): {label}\n" + _html_text(path)[:60000]}]
        else:
            return [{"type": "text", "text": f"--- Hujjat (Excel): {label}\n" + "\n".join(xls_lines(path))[:60000]}]
    if ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        src = path if path.lower().endswith((".xlsx", ".xlsm")) else io.BytesIO(open(path, "rb").read())   # .xls nomli xlsx
        wb = load_workbook(src, data_only=True, read_only=True)
        lines, rowtext = [], {}
        for ws in wb.worksheets:
            lines.append(f"[{ws.title}]")
            for n, row in enumerate(ws.iter_rows(values_only=True), 1):
                if any(v is not None for v in row):
                    t = " | ".join("" if v is None else str(v) for v in row)
                    lines.append(f"R{n}: {t}")
                    rowtext[(ws.title, n)] = t
        out = [{"type": "text", "text": f"--- Hujjat (Excel): {label}\n" + "\n".join(lines)[:60000]}]
        # Excel ichidagi rasmlar (tovar rasmi, chizma, xitoycha yozuvli rasm) — ko'pincha tovar nomi faqat shularda bo'ladi
        imgs = xlsx_images(path)
        if imgs:
            out.append({"type": "text", "text": f"--- {label}: ichidagi {len(imgs)} ta rasm. Har bir rasm qaysi qatorga "
                        "joylashgani yozilgan; tovar nomi/turi/materiali shu rasmlarda (yozuv, chizma, kesim) bo'lishi mumkin — "
                        "ularni o'qing va qator bilan bog'lang."})
            for sheet, row, mime, data in imgs:
                where = f"[{sheet}] R{row}" if row else f"[{sheet}]"
                rt = rowtext.get((sheet, row), "")
                out += [{"type": "text", "text": f"Rasm: {where}" + (f" — qator: {rt[:300]}" if rt else "")},
                        {"type": "image", "source": {"type": "base64", "media_type": mime,
                                                     "data": base64.standard_b64encode(data).decode()}}]
        return out
    if ext in (".txt", ".csv", ".xml", ".json"):
        return [{"type": "text", "text": f"--- Hujjat: {label}\n" + open(path, encoding="utf-8", errors="ignore").read()[:60000]}]
    raise AIError(f"Bu fayl turi qo'llab-quvvatlanmaydi: {os.path.basename(path)} (PDF, JPG, PNG, XLSX, XLS bo'lishi kerak)")


def _cell(v):
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
        return str(int(v))
    return str(v).strip()


def xls_lines(path):
    """Eski Excel (.xls, 97–2003) — xlrd (app/_vendor, BSD) bilan matnga: [varaq] va «R<qator>: a | b | c»."""
    import sys
    v = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_vendor")
    if v not in sys.path:
        sys.path.insert(0, v)
    import xlrd
    wb = xlrd.open_workbook(path, on_demand=True)
    lines = []
    try:
        for sh in wb.sheets():
            lines.append(f"[{sh.name}]")
            for r in range(sh.nrows):
                vals = []
                for c in range(sh.ncols):
                    cell = sh.cell(r, c)
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        try:
                            d = xlrd.xldate_as_datetime(cell.value, wb.datemode)
                            vals.append(d.strftime("%d.%m.%Y" if not (d.hour or d.minute) else "%d.%m.%Y %H:%M"))
                            continue
                        except Exception:
                            pass
                    vals.append("" if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK) else _cell(cell.value))
                if any(vals):
                    while vals and not vals[-1]:
                        vals.pop()
                    lines.append(f"R{r + 1}: " + " | ".join(vals))
    finally:
        wb.release_resources()
    return lines


def _html_text(path):
    """1C va boshqa dasturlarning «.xls» deb saqlangan HTML/XML jadvali: teglarsiz, qatorlarga bo'lingan matn."""
    raw = open(path, "rb").read()
    t = None
    for enc in ("utf-8", "cp1251"):
        try:
            t = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    t = t or raw.decode("utf-8", "ignore")
    t = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", t)
    t = re.sub(r"(?i)</t[dh]>|</Cell>", " | ", t)
    t = re.sub(r"(?i)</tr>|</Row>|<br\s*/?>", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    import html as _h
    t = _h.unescape(t)
    return "\n".join(re.sub(r"[ \t\xa0]+", " ", ln).strip(" |") for ln in t.splitlines() if ln.strip(" |\t\xa0"))


_IMG_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}


def xlsx_images(path, limit=60, max_bytes=3_500_000):
    """Excel ichidagi rasmlar: [(varaq, qator(1-dan) yoki None, mime, bytes)], qator bo'yicha tartibda.
    Oddiy (drawing) rasmlar va WPS «DISPIMG» katak-rasmlari. PIL kerak emas — to'g'ridan-to'g'ri zip'dan o'qiladi."""
    import posixpath
    import re as _re
    import zipfile
    from gtd import safexml as ET
    NS = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
          "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
          "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
          "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
          "a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
    RID = "{%s}embed" % NS["r"]
    out, seen = [], set()
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        return []
    names = set(z.namelist())

    def rels(part):
        rp = posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")
        if rp not in names:
            return {}
        try:
            root = ET.fromstring(z.read(rp))
        except ET.ParseError:
            return {}
        return {r.get("Id"): posixpath.normpath(posixpath.join(posixpath.dirname(part), r.get("Target") or ""))
                for r in root.findall("pr:Relationship", NS)}

    def add(sheet, row, media):
        if len(out) >= limit or media in seen or media not in names:
            return
        mime = _IMG_MIME.get(posixpath.splitext(media)[1].lower())
        info = z.getinfo(media)
        if not mime or info.file_size > max_bytes or info.file_size < 200:
            return
        seen.add(media)
        out.append((sheet, row, mime, z.read(media)))

    try:
        wbx = ET.fromstring(z.read("xl/workbook.xml"))
        wrels = rels("xl/workbook.xml")
        sheets = [(s.get("name"), wrels.get(s.get("{%s}id" % NS["r"]))) for s in wbx.findall("x:sheets/x:sheet", NS)]
        # WPS katak-rasmlari: =DISPIMG("ID_...")
        cell_imgs = {}
        if "xl/cellimages.xml" in names:
            crels = rels("xl/cellimages.xml")
            for pic in ET.fromstring(z.read("xl/cellimages.xml")).iter("{%s}pic" % NS["xdr"]):
                nv = pic.find("xdr:nvPicPr/xdr:cNvPr", NS)
                bl = pic.find(".//a:blip", NS)
                if nv is not None and bl is not None and crels.get(bl.get(RID)):
                    cell_imgs[nv.get("name")] = crels[bl.get(RID)]
        for title, part in sheets:
            if not part or part not in names:
                continue
            srels = rels(part)
            anchors = []
            for rid, target in srels.items():
                if "/drawings/" in target and target in names:
                    drels = rels(target)
                    for anc in ET.fromstring(z.read(target)):
                        fr = anc.find("xdr:from/xdr:row", NS)
                        row = int(fr.text) + 1 if fr is not None and (fr.text or "").isdigit() else None
                        for bl in anc.iter("{%s}blip" % NS["a"]):
                            if drels.get(bl.get(RID)):
                                anchors.append((row or 10 ** 6, drels[bl.get(RID)]))
            if cell_imgs:
                sx = z.read(part).decode("utf-8", "ignore")
                for m in _re.finditer(r'<c r="[A-Z]+(\d+)"[^>]*>(?:(?!</c>).)*?DISPIMG\(&quot;(ID_[0-9A-Fa-f]+)&quot;', sx, _re.S):
                    if m.group(2) in cell_imgs:
                        anchors.append((int(m.group(1)), cell_imgs[m.group(2)]))
            for row, media in sorted(anchors):
                add(title, None if row == 10 ** 6 else row, media)
    except (KeyError, ET.ParseError, ValueError):
        pass
    finally:
        z.close()
    return out


def _price(model):
    p = db.get_setting("prices")
    prices = json.loads(p) if p else DEFAULT_PRICES
    return prices.get(model, DEFAULT_PRICES.get(model, (2.0, 10.0)))


def _cap_images(content, limit=95):
    """API bir so'rovda ~100 rasmgacha qabul qiladi — ortig'ini matnli izoh bilan almashtiramiz."""
    n, out = 0, []
    for b in content:
        if isinstance(b, dict) and b.get("type") == "image":
            n += 1
            if n > limit:
                out.append({"type": "text", "text": "(rasm limit tufayli yuborilmadi)"})
                continue
        out.append(b)
    return out


def _call(model, system, content, tool, user_id, job_id):
    content = _cap_images(content)
    mock_dir = os.environ.get("AIS_MOCK_DIR")
    if mock_dir:
        f = os.path.join(mock_dir, f"{tool['name']}.json")
        out = json.load(open(f, encoding="utf-8"))
        db.ex("INSERT INTO usage(user_id,job_id,model,in_tok,out_tok,cache_tok,cost_usd,created) VALUES(?,?,?,?,?,?,?,?)",
              (user_id, job_id, "mock", 0, 0, 0, 0.0, db.now()))
        return out
    key = db.get_setting("api_key") or os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise AIError("API kaliti kiritilmagan. Admin → Sozlamalar bo'limida kiriting.")
    import anthropic
    client = anthropic.Anthropic(api_key=key, max_retries=5, timeout=600)   # 429/529 (band) — kutib qayta urinadi
    try:
        resp = client.messages.create(
            model=model, max_tokens=16000,
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            tools=[tool], tool_choice={"type": "auto"},
            messages=[{"role": "user", "content": content + [{"type": "text", "text":
                f"Javobni FAQAT `{tool['name']}` vositasini chaqirib bering. Boshqa matn yozmang."}]}],
        )
    except anthropic.APIStatusError as e:
        if e.status_code in (429, 529, 503):
            raise AIError("AI xizmati hozir band — 2–3 daqiqadan keyin qayta yuboring (pul yechilmadi) / "
                          "Сервис ИИ сейчас перегружен — отправьте снова через 2–3 минуты (оплата не списана)")
        raise AIError(f"API xatosi ({e.status_code}): {e.message}")
    except anthropic.APIConnectionError:
        raise AIError("API bilan aloqa yo'q. Internetni tekshiring.")
    u = resp.usage
    cache_r = getattr(u, "cache_read_input_tokens", 0) or 0
    cache_w = getattr(u, "cache_creation_input_tokens", 0) or 0
    pin, pout = _price(model)
    cost = (u.input_tokens * pin + cache_w * pin * 1.25 + cache_r * pin * 0.1 + u.output_tokens * pout) / 1_000_000
    db.ex("INSERT INTO usage(user_id,job_id,model,in_tok,out_tok,cache_tok,cost_usd,created) VALUES(?,?,?,?,?,?,?,?)",
          (user_id, job_id, model, u.input_tokens + cache_w, u.output_tokens, cache_r, cost, db.now()))
    for block in resp.content:
        if block.type == "tool_use" and block.name == tool["name"]:
            return block.input
    # zaxira: model JSONni matn sifatida yozgan bo'lsa
    text = "".join(getattr(b, "text", "") for b in resp.content if b.type == "text")
    i, j = text.find("{"), text.rfind("}")
    if i >= 0 and j > i:
        try:
            return json.loads(text[i:j + 1])
        except json.JSONDecodeError:
            pass
    raise AIError("Model kutilgan formatda javob bermadi")


def models():
    return (db.get_setting("model_main") or "claude-haiku-5-5",
            db.get_setting("model_strong") or "claude-sonnet-5-5",
            float(db.get_setting("min_confidence") or 0.8))


def _company_blocks(company_docs):
    blocks = []
    for d in company_docs:
        keys = d.keys() if hasattr(d, "keys") else []
        code = d["code44"] if "code44" in keys and d["code44"] else d["kind"]
        extra = " · ".join(x for x in ((d["number"] if "number" in keys else None), (d["doc_date"] if "doc_date" in keys else None)) if x)
        note = d["note"] if "note" in keys and d["note"] else ""
        label = (f"[44-grafa {code}] {d['title']}{' · ' + extra if extra else ''}"
                 f"{' · izoh (44-grafa «примечание» ga yozilsin): ' + note if note else ''} (kompaniya yacheykasidan)")
        if d["path"] and os.path.exists(d["path"]):
            blocks += _file_block(d["path"], label)
        else:
            blocks.append({"type": "text", "text": f"--- Hujjat (fayli yo'q, faqat rekvizitlar): {label}"})
    if blocks:
        blocks[-1] = dict(blocks[-1], cache_control={"type": "ephemeral"})
    return blocks


# Shablonda (ayniqsa namunasiz — skelet shablonda) yo'q bo'lgan kalitlar shakli: AI ularni hujjatlardan to'ldirishi shart
SHIP_SHAPE = {
    "exporter": {"name": None, "address": None},
    "trade_country": None, "dispatch_country": None, "currency": None,
    "delivery": {"incoterm": None, "code": None, "place": None, "P53T1": None, "P241T1": None},
    "transport": {"departure": {"number": None, "type": None, "country": None},
                  "border": {"number": None, "type": None, "country": None}, "border_mode": None, "inland_mode": None},
    "border_post": None,
    "inspection": {"license": None, "license_date": None, "soato": None, "address": None},
    "invoice": [], "contract": {"number": None, "date": None},
    "P61T1": None, "P62T1": None, "post": None,
    "payment_doc": {"idn": None, "bank_inn": None, "payer_inn": None, "P97T1": None, "P98T1": None, "number": None},
    "responsible": {"name": None, "position": None, "phone": None, "pinfl": None,
                    "poa_number": None, "poa_date": None, "poa_valid_until": None},
}
ITEM_EXAMPLE = {"no": 1, "description": "<31-grafa, ruscha, AIS uslubida>", "brand": "БЕЗ МАРКИ", "hs": "<10 raqam>", "hs_alt": [],
                "origin": "<raqamli mamlakat kodi>", "gross": 0.0, "net": 0.0, "invoice_value": 0.0, "qty": 0, "qty_unit": "шт",
                "places": 0, "pkg_count": 0, "pkg_type": "<коробки/паллеты/...>", "P16T2": "00", "duty_rate": None,
                "container": None,
                "goods_info": {"manufacturer": None, "trademark": "БЕЗ МАРКИ", "model": None, "year": None,
                               "tech_params": None}}


def _fill_shape(tpl, shape):
    """Shablonda bo'lmagan / bo'sh kalitlarni null bilan qo'shadi (AI to'ldirishi kerakligini ko'rsin)."""
    if isinstance(shape, dict):
        base = dict(tpl) if isinstance(tpl, dict) else {}
        for k, v in shape.items():
            base[k] = _fill_shape(base.get(k), v) if k in base or v is not None or isinstance(v, (dict, list)) else None
        return base
    if tpl in (None, "", [], {}):
        return shape
    return tpl


# Yukka oid qiymatlar — har safar YANGI hujjatlardan; shablondagisi (boshqa yuk/kompaniya) AI'ga ham, natijaga ham o'tmaydi
SHIP_ONLY = ("transport", "container", "border_post", "previous_doc", "invoice", "transport_costs", "entry_date",
             "inland_transport_usd")
SHIP_DOCS = {"201", "202", "203", "204", "205", "206", "207", "208", "220", "221", "222", "223"}


def ship_keys(role="8"):
    """Patch kalitlari: import — 2-grafa (jo'natuvchi); eksport — 8-grafa (xaridor) + 17; tranzit — 2 va 8."""
    keys = [k for k in SHIP_KEYS if not (role == "2" and k == "exporter")] + ["dest_country"]
    if role in ("2", "9"):
        keys.append("consignee")
    return keys


def neutralize(template: dict) -> dict:
    """Shablondan yukka oid qiymatlarni olib tashlaydi: faqat kompaniyaning doimiy ma'lumotlari qoladi."""
    t = json.loads(json.dumps(template or {}, ensure_ascii=False))
    tr = t.get("transport") if isinstance(t.get("transport"), dict) else {}
    t["transport"] = {"departure": {"number": None, "type": None, "country": None},
                      "border": {"number": None, "type": None, "country": None},
                      "border_mode": None, "inland_mode": None} if tr or "transport" in t else t.get("transport")
    for k in ("container", "border_post", "entry_date"):
        if k in t:
            t[k] = None
    for k in ("previous_doc", "inland_transport_usd"):
        t.pop(k, None)
    if isinstance(t.get("invoice"), list):
        t["invoice"] = []
    if isinstance(t.get("transport_costs"), list):
        t["transport_costs"] = []
    if isinstance(t.get("documents"), list):
        t["documents"] = [d for d in t["documents"] if not (isinstance(d, dict) and str(d.get("code") or "") in SHIP_DOCS)]
    return t


def extract(template: dict, company_docs, files, user_id, job_id, extra_note="", role="8"):
    keys = ship_keys(role)
    ship = {k: template[k] for k in keys if k in template}
    shape = dict(SHIP_SHAPE, dest_country=None)
    if role == "2":
        shape.pop("exporter", None)
        shape["consignee"] = {"name": None, "address": None}
    elif role == "9":
        shape["consignee"] = {"name": None, "address": None}
    ship = _fill_shape(ship, shape)
    head = "SHABLON (oldingi deklaratsiyaning yukka oid qismi):\n"
    if not ship.get("items"):
        head = ("SHABLON — NAMUNASIZ (kompaniyaning avvalgi deklaratsiyasi yo'q). null / bo'sh qiymatlar hali NOMA'LUM: "
                "ularning HAMMASINI yangi hujjatlardan to'ldiring va patch'da qaytaring (jo'natuvchi, mamlakatlar, valyuta, "
                "yetkazish sharti + kodi + joyi, hisob-kitob shakli P53T1, transport, chegara posti, invoys, kontrakt, tovarlar). "
                "Tovar (items) har biri quyidagi namunadagi kalitlar bilan:\n" + json.dumps(ITEM_EXAMPLE, ensure_ascii=False)
                + "\n\n")
    content = [{"type": "text", "text": head + json.dumps(ship, ensure_ascii=False, indent=1)}]
    content += _company_blocks(company_docs)
    content.append({"type": "text", "text": "=== YANGI YUK HUJJATLARI ==="})
    for f in files:
        content += _file_block(f["path"], f["name"])
    if extra_note:
        content.append({"type": "text", "text": "Deklarant izohi: " + extra_note})
    main, strong, minc = models()
    # Statistika (26 ta deklaratsiya): tezkor model deyarli har safar past ishonch / 16000 token chegarasiga urilib,
    # ~65 s dan keyin baribir kuchli modelga o'tilardi. Shuning uchun to'g'ridan-to'g'ri kuchli model — kutish 2 barobar kam.
    if db.get_setting("extract_try_main") == "1" and main != strong:
        try:
            out = _call(main, EXTRACT_RULES, content, EXTRACT_TOOL, user_id, job_id)
            if isinstance(out.get("patch"), dict) and float(out.get("confidence") or 0) >= minc:
                out["_model"] = main
                return out
        except AIError as e:
            if str(e).startswith(("API kaliti", "Bu fayl", "API bilan")):
                raise
    out = _call(strong, EXTRACT_RULES, content, EXTRACT_TOOL, user_id, job_id)
    out["_model"] = strong
    return out


def check(company_docs, files, user_id, job_id):
    content = _company_blocks(company_docs)
    content.append({"type": "text", "text": "=== TEKSHIRILADIGAN HUJJATLAR ==="})
    for f in files:
        content += _file_block(f["path"], f["name"])
    main, strong, _ = models()
    try:
        out = _call(main, CHECK_RULES, content, CHECK_TOOL, user_id, job_id)
        out["_model"] = main
    except AIError as e:
        if str(e).startswith(("API kaliti", "Bu fayl", "API bilan")):
            raise
        out = _call(strong, CHECK_RULES, content, CHECK_TOOL, user_id, job_id)
        out["_model"] = strong
    return out


def merge(template: dict, patch: dict, role="8") -> dict:
    decl = json.loads(json.dumps(template))
    keys = ship_keys(role)
    for k, v in patch.items():
        if k not in keys:
            continue
        if v is None or v == [] or v == {}:
            if k in NULLABLE:
                decl.pop(k, None)
            continue
        if k in DEEP and isinstance(v, dict) and isinstance(decl.get(k), dict):   # rekvizitdagi qiymatlar saqlansin
            decl[k] = {**decl[k], **{kk: vv for kk, vv in v.items() if vv not in (None, "", [], {})}}
            continue
        decl[k] = v
    return decl


# ============================================================ TN VED
TNVED_PICK_RULES = """You are an Uzbekistan customs classification expert (TN VED of the Republic of Uzbekistan, HS 2022 + changes of 01.06.2025).
From the table of contents and General Interpretation Rules given, choose where the goods can belong.
Return 1-6 candidate 4-digit headings (and their 2-digit groups) that must be studied in detail, most likely first.
If a decisive property is unknown (material, function, power, state, packing...), list up to 4 short clarifying questions."""

TNVED_RULES = """You are an Uzbekistan customs classification expert. Determine the exact 10-digit Uzbekistan TN VED code.
Use ONLY the texts provided: nomenclature lines (format: CODE | – – name ⟨context⟩ | unit), section/group notes,
explanatory notes (ПОЯСНЕНИЯ: scope and "не включаются" exclusions), the 2025 code changes (they override 2022), and the user's confirmed lessons.
Algorithm: understand the goods → group and notes (ОПИ 1) → heading (ОПИ 2-5) checking ПОЯСНЕНИЯ exclusions →
subheading/10 digits comparing only same-level lines (ОПИ 6) → check 2025 changes → self-check.
Hard rules: never invent a code; the code must appear in the given nomenclature lines exactly (or in the 2025 changes);
EAEU/Russian 9-10th digits are not Uzbek; if the given texts are not enough, say so and lower confidence.
Do NOT give duty/VAT rates. Every text field is bilingual {"uz": Uzbek Latin, "ru": Russian}.
If several goods are given (invoice), classify each one separately in items."""

TNVED_PICK_TOOL = {
    "name": "nomzodlar",
    "description": "Ko'rib chiqiladigan pozitsiyalar",
    "input_schema": {"type": "object", "properties": {
        "goods": {"type": "array", "items": {"type": "string"}},
        "headings": {"type": "array", "items": {"type": "string"}},
        "questions": {"type": "array", "items": BI}},
        "required": ["headings"]},
}

TNVED_TOOL = {
    "name": "kod",
    "description": "Tasniflash natijasi",
    "input_schema": {"type": "object", "properties": {
        "items": {"type": "array", "items": {"type": "object", "properties": {
            "goods": {"type": "string"},
            "code": {"type": "string", "description": "10 raqam, bo'shliqsiz"},
            "name_path": {"type": "array", "items": {"type": "string"}, "description": "rasmiy ruscha ierarxiya, yuqoridan pastga"},
            "unit": {"type": "string"},
            "status2025": BI,
            "reasoning": {"type": "array", "items": BI},
            "rejected": {"type": "array", "items": BI},
            "explanatory": BI,
            "confidence": {"type": "string", "enum": ["yuqori", "o'rta", "past"]},
            "questions": {"type": "array", "items": BI}}}}},
        "required": ["items"]},
}


def tnved_classify(kbase, desc, files, user_id, job_id):
    main, strong, _ = models()
    head = [{"type": "text", "text": "UMUMIY QOIDALAR VA MUNDARIJA:\n" + kbase.toc(), "cache_control": {"type": "ephemeral"}}]
    goods = [{"type": "text", "text": "TOVAR TAVSIFI:\n" + (desc or "(faqat hujjatda)")}]
    for f in files:
        goods += _file_block(f["path"], f["name"])
    pick = _call(main, TNVED_PICK_RULES, head + goods, TNVED_PICK_TOOL, user_id, job_id)
    heads = [h for h in (pick.get("headings") or []) if h and h[:4].isdigit()][:6]
    if not heads:
        raise AIError("Mos pozitsiya topilmadi — tavsifni aniqroq yozing")
    ctx = kbase.context([h[:4] for h in heads])
    content = [{"type": "text", "text": ctx}] + goods
    out = _call(strong, TNVED_RULES, content, TNVED_TOOL, user_id, job_id)
    out["_headings"] = heads
    out["_questions"] = pick.get("questions") or []
    out["_model"] = strong
    for it in out.get("items") or []:
        it["verified"] = kbase.has_code(it.get("code"))
    return out


# ============================================================ Tranzit
TRANZIT_RULES = """You extract goods rows for the Uzbekistan customs transit declaration Excel template from shipment documents.
Rules from the broker (strict): never make mistakes, take everything exactly from the documents;
if several lines have the same goods name, DO NOT merge them — every document line is its own row;
do not translate goods names — write them exactly as in the document.
Columns: hs (10 digits if shown, else the most specific shown), brand (brand/model/trademark as in the document; if none, the goods name),
description (as in the document), origin (numeric country code from the given list), pkg (packaging code from the given СП2 list),
unit (unit code from the given СП3 list, e.g. 166 kg, 796 pcs), qty (number in that unit), net (kg, may be null), gross (kg),
value (invoice value), currency (numeric code from СП4, e.g. 840 USD, 978 EUR).
warnings: bilingual {"uz","ru"} notes about anything unclear (missing gross per line, sum mismatches...)."""

TRANZIT_TOOL = {
    "name": "qatorlar",
    "description": "Tranzit Excel qatorlari",
    "input_schema": {"type": "object", "properties": {
        "rows": {"type": "array", "items": {"type": "object", "properties": {
            "hs": {"type": "string"}, "brand": {"type": "string"}, "description": {"type": "string"},
            "origin": {"type": "string"}, "pkg": {"type": "string"}, "unit": {"type": "string"},
            "qty": {"type": "number"}, "net": {"type": ["number", "null"]}, "gross": {"type": "number"},
            "value": {"type": "number"}, "currency": {"type": "string"}}}},
        "warnings": {"type": "array", "items": BI}},
        "required": ["rows"]},
}


def tranzit_extract(lists_text, files, user_id, job_id):
    _, strong, _ = models()
    content = [{"type": "text", "text": "MA'LUMOTNOMALAR (kodlar):\n" + lists_text, "cache_control": {"type": "ephemeral"}}]
    for f in files:
        content += _file_block(f["path"], f["name"])
    out = _call(strong, TRANZIT_RULES, content, TRANZIT_TOOL, user_id, job_id)
    out["_model"] = strong
    return out
