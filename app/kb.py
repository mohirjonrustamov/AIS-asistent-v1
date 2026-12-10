"""TN VED bilimlar bazasi (data/kb/*.md): mundarija, nomenklatura, izohlar, Пояснения, 2025 o'zgarishlar, saboqlar.

AIga butun baza (≈1 mln token) emas, faqat kerakli pozitsiyalar bo'lagi yuboriladi.
"""
import glob
import os
import re

from . import db

KB_DIR = os.path.join(db.DATA, "kb")
CODE_LINE = re.compile(r"^\s*(\d[\d ]{3,14}\d)\s*\|")
HEAD_LINE = re.compile(r"^#{2,6}\s*(\d{4})\s*[—–-]")
GROUP_HDR = re.compile(r"^#{1,3}\s*(?:ГРУППА|Группа)\s+(\d{1,2})\b")
SECTION_HDR = re.compile(r"^#{1,2}\s*РАЗДЕЛ\s+([IVXL]+)\b")
POY_HDR = re.compile(r"^#{1,6}\s*ПОЯСНЕНИЯ к товарной позиции\s+(\d{4})")
ANY_CODE = re.compile(r"\b(\d{4})\s?(\d{2})\s?(\d{3})\s?(\d)\b")


class KB:
    def __init__(self):
        self.loaded = False
        self.toc_text = ""
        self.lessons = ""
        self.lines = {}        # "8414" -> [nomenklatura qatorlari]
        self.group_notes = {}  # "84" -> izohlar matni
        self.section_notes = {}
        self.group_section = {}
        self.poy = {}          # "8414" -> Пояснения matni
        self.changes = {}      # "8414" -> 2025 qatorlari
        self.codes = set()
        self.files = []

    # ---------------------------------------------------------------- yuklash
    def load(self):
        self.__init__()
        paths = sorted(glob.glob(os.path.join(KB_DIR, "**", "*.md"), recursive=True))
        self.files = [os.path.basename(p) for p in paths]
        for p in paths:
            name = os.path.basename(p)
            text = open(p, encoding="utf-8", errors="ignore").read()
            if "Pravila" in name or "oglavlenie" in name:
                self.toc_text = text
            elif "saboq" in name.lower():
                self.lessons += text + "\n"
            elif "izmeneniya" in name:
                self._load_changes(text)
            elif name.startswith("POYASNENIYA"):
                self._load_poy(text)
            elif "Razdel" in name:
                self._load_nomen(text)
        self.loaded = bool(paths)
        return self

    def _load_nomen(self, text):
        group, section = None, None
        notes_open = True
        last = None
        for line in text.splitlines():
            m = HEAD_LINE.match(line)
            if m:
                last = m.group(1)
                self.lines.setdefault(last, []).append(line.lstrip("# ").strip())
                notes_open = False
                continue
            m = SECTION_HDR.match(line)
            if m:
                section, group, notes_open = m.group(1), None, True
                self.section_notes.setdefault(section, [])
                continue
            m = GROUP_HDR.match(line)
            if m:
                group, notes_open = m.group(1).zfill(2), True
                self.group_notes.setdefault(group, [])
                if section:
                    self.group_section[group] = section
                continue
            m = CODE_LINE.match(line)
            if m:
                code = m.group(1).replace(" ", "")
                last = code[:4]
                self.lines.setdefault(last, []).append(line.strip())
                if len(code) == 10:
                    self.codes.add(code)
                notes_open = False
                continue
            if not notes_open and last and line.strip().startswith("|"):
                self.lines[last].append("      " + line.strip())   # oldingi qatorning davomi
                continue
            if line.startswith("#"):
                last = None
            if notes_open and line.strip():
                if group:
                    self.group_notes[group].append(line)
                elif section:
                    self.section_notes[section].append(line)

    def _load_poy(self, text):
        cur = None
        for line in text.splitlines():
            m = POY_HDR.match(line)
            if m:
                cur = m.group(1)
                self.poy.setdefault(cur, [])
            elif re.match(r"^#{1,3}\s", line):
                cur = None
            if cur:
                self.poy[cur].append(line)

    def _load_changes(self, text):
        for line in text.splitlines():
            found = ANY_CODE.findall(line)
            for parts in found:
                code = "".join(parts)
                self.changes.setdefault(code[:4], []).append(line.strip())
                self.codes.add(code)

    # ---------------------------------------------------------------- foydalanish
    def toc(self):
        return self.toc_text[:60000]

    def has_code(self, code):
        return bool(code) and re.sub(r"\D", "", code) in self.codes

    def context(self, headings, limit=180000):
        parts = []
        if self.lessons:
            parts.append("=== FOYDALANUVCHI TASDIQLAGAN SABOQLAR ===\n" + self.lessons[:15000])
        seen_groups = set()
        for h in headings:
            g = h[:2]
            if g not in seen_groups:
                seen_groups.add(g)
                sec = self.group_section.get(g)
                if sec and self.section_notes.get(sec):
                    parts.append(f"=== {sec}-BO'LIM IZOHLARI ===\n" + "\n".join(self.section_notes[sec])[:12000])
                if self.group_notes.get(g):
                    parts.append(f"=== {g}-GURUH IZOHLARI ===\n" + "\n".join(self.group_notes[g])[:20000])
        for h in headings:
            if self.lines.get(h):
                parts.append(f"=== {h} NOMENKLATURA ===\n" + "\n".join(self.lines[h]))
            if self.poy.get(h):
                parts.append(f"=== {h} ПОЯСНЕНИЯ ===\n" + "\n".join(self.poy[h])[:25000])
            if self.changes.get(h):
                parts.append(f"=== {h} 2025 O'ZGARISHLAR (2022 dan ustun) ===\n" + "\n".join(dict.fromkeys(self.changes[h])))
        text = "\n\n".join(parts)
        return text[:limit]

    def stats(self):
        return {"files": len(self.files), "headings": len(self.lines), "codes": len(self.codes),
                "poy": len(self.poy), "changes": sum(len(v) for v in self.changes.values()), "toc": len(self.toc_text)}


_kb = None


def get():
    global _kb
    if _kb is None or not _kb.loaded:
        _kb = KB().load()
    return _kb


def reload():
    global _kb
    _kb = KB().load()
    return _kb
