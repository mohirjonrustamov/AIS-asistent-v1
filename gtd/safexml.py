"""Xavfsiz XML o'qish: foydalanuvchi yuklagan XML/XLSX ichidagi DOCTYPE va ENTITY rad etiladi.

Bu «billion laughs» (xotirani to'ldirish) va tashqi entity hujumlaridan himoya qiladi.
AIS XMLlari va Excel fayllarida DOCTYPE bo'lmaydi, shuning uchun oddiy fayllarga ta'sir qilmaydi.
Tashqi kutubxona (defusedxml) talab qilinmaydi.
"""
import re
import xml.etree.ElementTree as ET

ParseError = ET.ParseError
_BAD = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.I)


def _check(data: bytes):
    if _BAD.search(data):
        raise ET.ParseError("XML ichida DOCTYPE/ENTITY ruxsat etilmaydi")


def fromstring(data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    _check(data)
    return ET.fromstring(data)


def parse(path):
    with open(path, "rb") as f:
        data = f.read()
    _check(data)
    return ET.ElementTree(ET.fromstring(data))
