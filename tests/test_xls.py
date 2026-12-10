"""Eski Excel (.xls) — tekshiruv va deklaratsiya uchun o'qiladi."""
import os
import shutil

from app import ai
from app.main import ALLOWED

F = os.path.join(os.path.dirname(__file__), "files")


def test_xls_binary_read():
    t = ai._file_block(os.path.join(F, "invoice_old.xls"), "inv")[0]["text"]
    assert "[Invoice]" in t and "INV-2026/77" in t and "05.11.2026" in t and "Steel pipe 57x3 | 120 | 1534.5 | 8460" in t


def test_xls_html_export_read():
    t = ai._file_block(os.path.join(F, "invoice_1c.xls"), "inv")[0]["text"]
    assert "Счет-фактура № | УТ-7459" in t and "8 460,00" in t


def test_xlsx_renamed_to_xls(tmp_path):
    from openpyxl import Workbook
    wb = Workbook()
    wb.active.append(["CMR", "244"])
    p = tmp_path / "cmr.xlsx"
    wb.save(p)
    q = tmp_path / "cmr.xls"
    shutil.copy(p, q)
    assert "CMR | 244" in ai._file_block(str(q), "cmr")[0]["text"]


def test_xls_allowed_everywhere():
    assert ".xls" in ALLOWED
    tpl = os.path.join(os.path.dirname(__file__), "..", "app", "templates")
    for f in ("check_new.html", "decl_new.html", "inbox.html", "tnved.html", "client_upload.html"):
        assert ".xls," in open(os.path.join(tpl, f), encoding="utf-8").read(), f
