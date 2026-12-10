"""To'lov kartasi: raqamni chiroyli ko'rsatish va QR kod (SVG). qrcode kutubxonasi app/_vendor ichida (BSD litsenziya),
alohida o'rnatish shart emas."""
import io
import os
import re
import sys

_V = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_vendor")
if _V not in sys.path:
    sys.path.insert(0, _V)

_CACHE = {}


def digits(s):
    return re.sub(r"\D", "", s or "")


def pretty(card):
    d = digits(card)
    return " ".join(d[i:i + 4] for i in range(0, len(d), 4)) if d else ""


def card_type(card):
    d = digits(card)
    if d.startswith("8600") or d.startswith("5614"):
        return "Uzcard"
    if d.startswith("9860"):
        return "Humo"
    if d.startswith("4"):
        return "Visa"
    if d[:1] == "5" or d[:2] == "22":
        return "Mastercard"
    return ""


def svg(text):
    """Matn uchun QR kod (SVG). Telefon kamerasi bilan skanerlansa — karta raqami chiqadi, nusxalash mumkin."""
    if text in _CACHE:
        return _CACHE[text]
    import qrcode
    import qrcode.image.svg
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=2,
                      image_factory=qrcode.image.svg.SvgPathFillImage)
    q.add_data(text)
    q.make(fit=True)
    b = io.BytesIO()
    q.make_image().save(b)
    out = b.getvalue().decode("utf-8")
    _CACHE[text] = out
    return out


def info(db):
    card = db.get_setting("pay_card") or ""
    return {"card": pretty(card), "digits": digits(card), "holder": db.get_setting("pay_holder") or "",
            "type": card_type(card), "qr_img": bool(db.get_setting("pay_qr_path"))}
