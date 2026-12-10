"""AIS asistent — veb ilova (FastAPI)."""
import copy
import json
import os
import re
import secrets
from datetime import date, datetime
from decimal import Decimal as D

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from gtd.build import box31, build_xml, compute
from gtd.parse import parse_xml
from gtd.validate import validate

from . import ai, db, rates, visits

HERE = os.path.dirname(os.path.abspath(__file__))
db.init()
app = FastAPI(title="AIS asistent", docs_url=None, redoc_url=None, openapi_url=None)
PUBLIC_HOST = os.environ.get("AIS_PUBLIC_HOST", "")  # masalan ais.asistent.uz
HTTPS = os.environ.get("AIS_HTTPS") == "1"     # Cloudflare Tunnel orqali ochilganda yoqiladi
STATIC_OK = {"/static/style.css", "/static/i18n.js", "/static/og.png", "/static/public.css", "/static/fonts/manrope-latin-wght-normal.woff2",
             "/static/fonts/manrope-latin-ext-wght-normal.woff2", "/static/fonts/manrope-cyrillic-wght-normal.woff2",
             "/static/fonts/jetbrains-mono-latin-wght-normal.woff2"}  # faqat shular ochiq; boshqa hech narsa


@app.middleware("http")
async def security(request: Request, call_next):
    path = request.url.path
    # 1) /static ichida faqat sayt fayllari — tasodifan qo'yilgan hujjatlar ochilmaydi
    if path.startswith("/static/") and path not in STATIC_OK and not path.startswith("/static/demo/"):
        return HTMLResponse("Not found", status_code=404)
    # 2) CSRF: POST faqat shu saytning o'z sahifalaridan
    if request.method == "POST":
        host = request.headers.get("host", "")
        src = request.headers.get("origin") or request.headers.get("referer") or ""
        if src and src.split("://", 1)[-1].split("/", 1)[0] not in (host, PUBLIC_HOST):
            return HTMLResponse("Forbidden (origin)", status_code=403)
    resp = await call_next(request)
    visits.track(request, resp, _ip(request))  # kirishlar statistikasi (bot va statik fayllarsiz)
    h = resp.headers
    h["X-Content-Type-Options"] = "nosniff"
    h["Referrer-Policy"] = "same-origin"
    h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if re.fullmatch(r"/decl/\d+/f/\d+", path):
        # manba hujjat paneli: PDF/rasm faqat o'z saytimiz sahifasi ichida ochiladi (PDF ko'ruvchiga CSP xalaqit bermasin)
        h["X-Frame-Options"] = "SAMEORIGIN"
        h["Content-Security-Policy"] = "frame-ancestors 'self'"
        h["Cache-Control"] = "private, max-age=300"
        if HTTPS:
            h["Strict-Transport-Security"] = "max-age=31536000"
        return resp
    h["X-Frame-Options"] = "DENY"
    h["Content-Security-Policy"] = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                                    "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
    if HTTPS:
        h["Strict-Transport-Security"] = "max-age=31536000"
    if path.startswith(("/decl", "/check", "/tnved", "/tranzit", "/help", "/admin", "/company")):
        h["Cache-Control"] = "no-store"
    return resp


app.add_middleware(SessionMiddleware, secret_key=db.secret_key(), max_age=14 * 24 * 3600, same_site="lax", https_only=HTTPS)
try:
    visits.backfill()  # bir marta: hisoblagichdan oldingi kunlar foydalanuvchilar faolligidan tiklanadi
    visits.cleanup()  # 400 kundan eski kirish yozuvlari o'chiriladi
except Exception:
    pass
app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")

# kirishni taxmin qilishdan himoya: 15 daqiqada 5 ta xato urinish
_FAILS = {}


def _ip(request):
    return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "?")


def login_blocked(request, login):
    import time
    now_t = time.time()
    ip = _ip(request)
    # bir IP+login: 5 xato; bir IP umumiy: 20 xato (15 daqiqa). Boshqa joydan egasi bloklanmaydi.
    for key, lim in ((f"pair:{ip}:{login.lower()}", 5), (f"ip:{ip}", 20)):
        fails = [t for t in _FAILS.get(key, []) if now_t - t < 900]
        _FAILS[key] = fails
        if len(fails) >= lim:
            return True
    return False


def login_failed(request, login):
    import time
    ip = _ip(request)
    for key in (f"pair:{ip}:{login.lower()}", f"ip:{ip}"):
        _FAILS.setdefault(key, []).append(time.time())
T = Jinja2Templates(directory=os.path.join(HERE, "templates"))

ALLOWED = {".pdf", ".jpg", ".jpeg", ".png", ".webp", ".xlsx", ".xlsm", ".xls", ".txt", ".csv"}
MAX_FILE = 30 * 1024 * 1024


def fmt(x):
    return f"{D(str(x)):,.2f}".replace(",", " ")


T.env.filters["fmt"] = fmt


def srcs(sources, *prefixes):
    """AI bergan manbalar: berilgan maydon yo'li bilan boshlanadiganlar."""
    out = []
    for k, v in (sources or {}).items():
        if any(k == p or k.startswith(p + ".") for p in prefixes) and v not in out:
            out.append(str(v))
    return out


T.env.globals["srcs"] = srcs

ITEM_BOX = {"32", "34", "35", "37", "38", "39", "41", "42", "43", "45", "46"}   # BYD ko'rinishida «32/33» katagida turadi


def grafa_marks(msgs, edited=()):
    """Tekshiruv xabarlari va deklarant tuzatgan grafalar → {grafa: {"lvl": XATO/DIQQAT/EDIT, "msgs": [...]}} (BYD katagini belgilash uchun)."""
    out = {}

    def toks(box):
        for t in re.split(r"[/\s–(),]+", str(box or "")):
            t = t.strip()
            if not t or t in ("-", "MXIK", "boshqa"):
                continue
            yield "33" if t in ITEM_BOX else t

    for lvl, box, text in msgs or []:
        for t in toks(box):
            m = out.setdefault(t, {"lvl": lvl, "msgs": []})
            if lvl == "XATO":
                m["lvl"] = "XATO"
            m["msgs"].append(str(text).split(" ‖ ")[0])
    for g in edited or ():
        for t in toks(g):
            out.setdefault(t, {"lvl": "EDIT", "msgs": []})
    return out


class Redirect(Exception):
    def __init__(self, url):
        self.url = url


@app.exception_handler(Redirect)
async def _redir(request, exc):
    return RedirectResponse(exc.url, status_code=303)


_ERR_PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>AIS asistent</title><link rel="stylesheet" href="/static/style.css"></head><body style="display:flex;align-items:center;justify-content:center;min-height:100vh">
<div class="card" style="max-width:520px;padding:24px;line-height:1.6"><h2>{code}</h2>
<p>Kutilmagan xato yuz berdi. Iltimos, sahifani qayta oching yoki ma'lumotni tekshirib qayta urinib ko'ring. Takrorlansa — «Yordam markazi»ga yozing.</p>
<p>Произошла непредвиденная ошибка. Обновите страницу или проверьте данные и повторите. Если повторится — напишите в «Центр помощи».</p>
<p><a class="btn pri" href="/">← Bosh sahifa / Главная</a> <a class="btn" href="/help">Yordam / Помощь</a></p></div></body></html>"""


@app.exception_handler(OverflowError)
async def _overflow(request, exc):
    return HTMLResponse(_ERR_PAGE.format(code="400"), status_code=400)


@app.exception_handler(Exception)
async def _any_error(request, exc):
    import traceback
    from starlette.requests import ClientDisconnect
    if isinstance(exc, ClientDisconnect):          # foydalanuvchi yuklashni to'xtatgan / internet uzilgan — xato emas
        return HTMLResponse("", status_code=499)
    try:
        os.makedirs(db.DATA, exist_ok=True)
        with open(os.path.join(db.DATA, "errors.log"), "a", encoding="utf-8") as f:
            f.write(f"\n=== {datetime.now():%Y-%m-%d %H:%M:%S} {request.method} {request.url.path}\n")
            f.write("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
    except Exception:
        pass
    return HTMLResponse(_ERR_PAGE.format(code="500"), status_code=500)


def user(request: Request, admin=False, _skip_phone=False):
    uid = request.session.get("uid")
    u = db.q("SELECT * FROM users WHERE id=? AND active=1", (uid,), one=True) if uid else None
    if not u:
        if not db.q("SELECT id FROM users LIMIT 1", one=True):
            raise Redirect("/setup")
        raise Redirect("/login")
    if admin and u["role"] != "admin":
        raise Redirect("/kabinet")
    if not _skip_phone and u["role"] != "admin" and not u["phone_verified"]:
        from .phone import require_phone
        if require_phone():
            raise Redirect("/verify-phone")
    return u


def render(request, name, u=None, **ctx):
    flash = request.session.pop("flash", None)
    usage = db.month_usage(u["id"], u["plan"]) if u else None
    return T.TemplateResponse(request, name, {"u": u, "usage": usage, "flash": flash, **ctx})


RU_FLASH = {
    "Bepul sinov amallari tugadi. Davom etish uchun tarif tanlang.": "Бесплатные пробные действия закончились. Чтобы продолжить, выберите тариф.",
    "Oylik limit tugadi. Tarifni oshirish uchun admin bilan bog'laning.": "Месячный лимит исчерпан. Для повышения тарифа свяжитесь с администратором.",
    "Bugungi limit tugadi. Ertaga davom eting.": "Дневной лимит исчерпан. Продолжите завтра.",
    "Parol kamida 8 belgi bo'lsin": "Пароль должен быть не короче 8 символов",
    "Login yoki parol noto'g'ri": "Неверный логин или пароль",
    "Shablon saqlandi": "Шаблон сохранён", "Hujjat yacheykaga saqlandi": "Документ сохранён в карточке",
    "Saqlandi. XML olish uchun «Tekshirdim» belgisini qo'ying.": "Сохранено. Чтобы получить XML, поставьте отметку «Я проверил».",
    "XML tayyor": "XML готов", "Bunday login bor": "Такой логин уже есть", "Saqlandi": "Сохранено",
    "Narxlar JSON formatida emas": "Цены не в формате JSON", "Sozlamalar saqlandi": "Настройки сохранены",
    "Murojaat yuborildi": "Обращение отправлено", "Javob yuborildi": "Ответ отправлен",
    "API kaliti kiritilmagan. Admin → Sozlamalar bo'limida kiriting.": "API-ключ не введён. Укажите его в разделе Админ → Настройки.",
    "API bilan aloqa yo'q. Internetni tekshiring.": "Нет связи с API. Проверьте интернет.",
    "Model kutilgan formatda javob bermadi": "Модель ответила не в ожидаемом формате",
    "Hujjat yuklanmadi": "Документ не загружен",
    "Juda ko'p xato urinish. 15 daqiqadan keyin qayta urinib ko'ring.": "Слишком много неудачных попыток. Повторите через 15 минут.",
    "Fayllar jami 80 MB dan oshmasin": "Общий размер файлов не должен превышать 80 МБ",
    "Zaxira nusxa yaratildi": "Резервная копия создана",
    "TN VED bilimlar bazasi yuklanmagan. Admin → Bilimlar bazasi.": "База знаний ТН ВЭД не загружена. Админ → База знаний.",
    "Tovar tavsifini yozing yoki hujjat yuklang": "Напишите описание товара или загрузите документ",
    "Tranzit Excel shabloni yuklanmagan. Admin → Bilimlar bazasi.": "Шаблон транзита не загружен. Админ → База знаний.",
    "Ruxsat yo'q: mijoz bu ishga kirish ruxsatini bermagan yoki muddati tugagan": "Нет доступа: клиент не разрешил доступ или срок истёк",
    "JSON fayl o'qilmadi": "JSON-файл не прочитан",
    "Obuna muddati tugadi — Bepul tarifga o'tkazildi. Tarif va obuna bo'limida uzaytiring.": "Срок подписки истёк — переведено на Бесплатный тариф. Продлите в разделе «Тариф и подписка».",
    "Tarifingizdagi kompaniya yacheykalari soni tugadi": "Лимит карточек компаний по вашему тарифу исчерпан",
    "Vaqt tugadi, qaytadan kiring": "Время истекло, войдите заново", "Kod noto'g'ri": "Неверный код",
    "Joriy parol noto'g'ri": "Текущий пароль неверный", "Yangi parollar bir xil emas": "Новые пароли не совпадают",
    "Parol o'zgartirildi": "Пароль изменён", "Ikki bosqichli kirish yoqildi": "Двухэтапный вход включён",
    "Ikki bosqichli kirish o'chirildi": "Двухэтапный вход отключён",
    "Sizda tekshirilayotgan so'rov bor": "У вас уже есть заявка на проверке",
    "So'rov yuborildi. To'lov tasdiqlangach tarif yoqiladi.": "Заявка отправлена. Тариф включится после подтверждения оплаты.",
    "Telegram ulandi": "Telegram подключён", "Botga avval /start yozing, keyin qayta bosing": "Сначала напишите боту /start, затем нажмите снова",
    "Hujjat kodi va raqamini kiriting yoki fayl tanlang": "Укажите код и номер документа или выберите файл",
    "Deklaratsiya o'chirildi": "Декларация удалена", "O'chirildi": "Удалено",
    "Yuborildi": "Отправлено", "Fayl tanlanmagan": "Файл не выбран", "Profil saqlandi": "Профиль сохранён",
    "Kompaniyaning AIS qabul qilgan oxirgi XML faylini yuklang": "Загрузите последний принятый АИС XML-файл компании",
    "YBD raqami, sana va USD kursini kiriting": "Укажите номер ГТД, дату и курс USD", "Kompaniyani tanlang": "Выберите компанию",
    "Juda ko'p so'rov. Birozdan keyin urinib ko'ring.": "Слишком много запросов. Попробуйте позже.",
    "Bu raqamga Telegram orqali kod yuborib bo'lmadi. Raqamda Telegram ochilganini tekshiring.": "Не удалось отправить код в Telegram на этот номер. Проверьте, что на номере есть Telegram.",
    "Kod yuborishda xato. Birozdan keyin urinib ko'ring.": "Ошибка отправки кода. Попробуйте позже.",
    "Kod so'ralmagan. Qaytadan boshlang.": "Код не запрашивался. Начните заново.",
    "Kod muddati tugadi. Yangi kod so'rang.": "Срок кода истёк. Запросите новый.",
    "Urinishlar tugadi. Yangi kod so'rang.": "Попытки исчерпаны. Запросите новый код.",
    "Telefon raqami noto'g'ri. Masalan: +998 90 123 45 67": "Неверный номер телефона. Например: +998 90 123 45 67",
    "Ismingizni yozing": "Укажите имя", "Foydalanish shartlariga rozilik bering": "Подтвердите согласие с условиями",
    "Bu raqam bilan akkaunt bor. Kiring yoki parolni tiklang.": "Аккаунт с этим номером уже есть. Войдите или восстановите пароль.",
    "Xush kelibsiz! Akkaunt yaratildi.": "Добро пожаловать! Аккаунт создан.", "Yangi kod yuborildi": "Новый код отправлен",
    "Bu raqam boshqa akkauntga bog'langan": "Этот номер привязан к другому аккаунту", "Telefon tasdiqlandi": "Телефон подтверждён",
    "Kompaniya yaratildi. Endi doimiy rekvizitlarni to'ldiring (Soliq bazasidan to'ldirish tugmasi bor)":
        "Компания создана. Теперь заполните постоянные реквизиты (есть кнопка «Заполнить из базы налоговой»)",
    "YBD raqamini kiriting (sana va kurs НД dan olinadi)": "Укажите номер ГТД (дата и курс берутся из НД)",
    "Kompaniyani tanlang. Yangi kompaniya bo'lsa — avval «Kompaniyalar» bo'limida yarating va rekvizitlarini to'ldiring":
        "Выберите компанию. Если компания новая — сначала создайте её в разделе «Компании» и заполните реквизиты",
    "Rekvizitlar saqlandi — endi namunasiz deklaratsiya qilish mumkin": "Реквизиты сохранены — теперь можно оформлять декларации",
    "Bu STIR AIS bazasida topilmadi": "Этот ИНН не найден в базе АИС", "Avval AIS bazasini yangilang": "Сначала обновите базу АИС",
    "Kalit saqlandi": "Ключ сохранён",
}
RU_PREFIX = [("Shablon rejimi mos emas: ", "Режим шаблона не совпадает: "), ("Majburiy hujjat yetishmaydi: ", "Не хватает обязательного документа: "),
             ("Yuklandi: ", "Загружено: "), ("Xato: ", "Ошибка: "), ("XML o'qilmadi: ", "XML не прочитан: "), ("Shablon saqlanmadi: ", "Шаблон не сохранён: "),
             ("Ma'lumotda xato: ", "Ошибка в данных: "), ("XML yasalmadi: ", "XML не создан: "),
             ("Foydalanuvchi yaratildi: ", "Пользователь создан: "), ("API xatosi", "Ошибка API"),
             ("Ulanish ishlayapti: ", "Подключение работает: "),
             ("Sinov: ", "Проверка: "), ("Kompaniya AIS bazasidan qo'shildi. Shablonlar: ", "Компания добавлена из базы АИС. Шаблоны: "),
             ("AIS bazasidan yangilandi: ", "Обновлено из базы АИС: "), ("Shablonlar AIS bazasidan yangilandi: ", "Шаблоны обновлены из базы АИС: ")]


def ru_text(msg):
    if msg in RU_FLASH:
        return RU_FLASH[msg]
    for uz, ru in RU_PREFIX:
        if msg.startswith(uz):
            return ru + ru_text(msg[len(uz):])
    if " / " in msg:                      # "o'zbekcha / по-русски" ko'rinishidagi ikki tilli xabar
        return msg.split(" / ", 1)[1]
    return msg


def uz_text(msg):
    for uz, _ in RU_PREFIX:
        if msg.startswith(uz):
            return uz + uz_text(msg[len(uz):])
    return msg.split(" / ", 1)[0] if " / " in msg and msg not in RU_FLASH else msg


def flash(request, msg, kind="ok"):
    if " ‖ " in msg:                            # «uz ‖ ru» — builder/validator xabarlari
        head = next((uz for uz, _ in RU_PREFIX if msg.startswith(uz)), "")
        uz, ru = msg[len(head):].split(" ‖ ", 1)
        request.session["flash"] = {"msg": {"uz": head + uz, "ru": ru_text(head) + ru}, "kind": kind}
        return
    request.session["flash"] = {"msg": {"uz": uz_text(msg), "ru": ru_text(msg)}, "kind": kind}


def own_company(u, cid):
    c = db.q("SELECT * FROM companies WHERE id=? AND user_id=?", (cid, u["id"]), one=True)
    if not c:
        raise Redirect("/companies")
    return c


def own_job(u, jid, module):
    j = db.q("SELECT * FROM jobs WHERE id=? AND user_id=? AND module=? AND status!='ochirilgan'", (jid, u["id"], module), one=True)
    if not j:
        raise Redirect("/kabinet")
    return j


async def save_uploads(files, folder):
    out = []
    total = 0
    os.makedirs(folder, exist_ok=True)
    for f in files:
        if not f or not f.filename:
            continue
        name = os.path.basename(f.filename)
        ext = os.path.splitext(name)[1].lower()
        if ext not in ALLOWED and ext != ".xml":
            raise ValueError(f"{name}: bu fayl turi qabul qilinmaydi")
        data = await f.read()
        total += len(data)
        if len(data) > MAX_FILE:
            raise ValueError(f"{name}: fayl 30 MB dan katta")
        if total > 80 * 1024 * 1024:
            raise ValueError("Fayllar jami 80 MB dan oshmasin")
        safe = re.sub(r"[^\w.\-]+", "_", name)
        path = os.path.join(folder, f"{secrets.token_hex(4)}_{safe}")
        open(path, "wb").write(data)
        out.append({"name": name, "path": path})
    return out


def _gw_stats():
    from .phone import gw_stats
    return gw_stats()


def _notify(text, event="other"):
    from .extra import notify
    notify(text, event)


def check_limit(request, u):
    if u["role"] == "admin":
        return True
    from .extra import expire_if_needed
    u, expired = expire_if_needed(u)
    if expired:
        flash(request, "Obuna muddati tugadi — Bepul tarifga o'tkazildi. Tarif va obuna bo'limida uzaytiring.", "err")
    m = db.month_usage(u["id"], u["plan"])
    over = m["month"] >= u["monthly_limit"] or m["day"] >= u["daily_limit"]
    if over and (u["credits"] if "credits" in u.keys() else 0) > 0:
        from .growth import use_credit
        if use_credit(u["id"]):                          # paket / taklif amallari — limitdan tashqari
            return True
    if m["trial"] and m["month"] >= u["monthly_limit"]:
        _notify(f"Bepul sinov tugadi: {u['login']} ({m['month']}/{u['monthly_limit']})", "limit")
        flash(request, "Bepul sinov amallari tugadi. Davom etish uchun tarif tanlang.", "err")
        return False
    if m["month"] >= u["monthly_limit"]:
        _notify(f"Oylik limit tugadi: {u['login']} ({u['plan']}, {u['monthly_limit']})", "limit")
        flash(request, "Oylik limit tugadi. Tarifni oshirish uchun admin bilan bog'laning.", "err")
        return False
    if m["day"] >= u["daily_limit"]:
        flash(request, "Bugungi limit tugadi. Ertaga davom eting.", "err")
        return False
    return True


# ------------------------------------------------------------------ kirish
@app.get("/setup", response_class=HTMLResponse)
def setup_page(request: Request):
    if db.q("SELECT id FROM users LIMIT 1", one=True):
        return RedirectResponse("/login", 303)
    return render(request, "setup.html")


@app.post("/setup")
def setup_do(request: Request, login: str = Form(...), name: str = Form(""), password: str = Form(...)):
    if db.q("SELECT id FROM users LIMIT 1", one=True):
        return RedirectResponse("/login", 303)
    if len(password) < 8:
        flash(request, "Parol kamida 8 belgi bo'lsin", "err")
        return RedirectResponse("/setup", 303)
    uid = db.ex("INSERT INTO users(login,name,pass_hash,role,plan,monthly_limit,daily_limit,created) VALUES(?,?,?,?,?,?,?,?)",
                (login.strip(), name.strip(), db.hash_pw(password), "admin", "Admin", 100000, 100000, db.now()))
    request.session["uid"] = uid
    return RedirectResponse("/kabinet", 303)


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    from .phone import gw_ready, reg_open
    return render(request, "login.html", reg=reg_open(), forgot=gw_ready())


@app.post("/login")
def login_do(request: Request, login: str = Form(...), password: str = Form(...)):
    login = login.strip()
    if login_blocked(request, login):
        _notify(f"Kirish bloklandi: login «{login}», IP {_ip(request)}", "security")
        flash(request, "Juda ko'p xato urinish. 15 daqiqadan keyin qayta urinib ko'ring.", "err")
        return RedirectResponse("/login", 303)
    u = db.q("SELECT * FROM users WHERE login=? COLLATE NOCASE AND active=1", (login,), one=True)
    if not u:
        from .phone import norm_phone
        ph = norm_phone(login) if re.fullmatch(r"[+\d\s()-]{9,20}", login) else None
        if ph:
            u = db.q("SELECT * FROM users WHERE phone=? AND phone_verified=1 AND active=1", (ph,), one=True)
    if not u or not db.check_pw(password, u["pass_hash"]):
        login_failed(request, login)
        db.audit(None, "kirish xato", login, u["id"] if u else None, _ip(request))
        flash(request, "Login yoki parol noto'g'ri. Kirish uchun: login (masalan «irina») yoki tasdiqlangan telefon raqami / "
                       "Неверный логин или пароль. Для входа: логин (например «irina») или подтверждённый номер телефона", "err")
        return RedirectResponse("/login", 303)
    request.session.clear()
    if u["totp_secret"]:
        import time
        request.session["pending_uid"] = u["id"]
        request.session["pending_t"] = time.time()
        return RedirectResponse("/login/2fa", 303)
    request.session["uid"] = u["id"]
    db.audit(u, "kirdi", "", u["id"], _ip(request))
    return RedirectResponse("/kabinet", 303)


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", 303)


# ------------------------------------------------------------------ bosh sahifa
# ------------------------------------------------------------------ ochiq sahifalar va SEO
SITE_URL = os.environ.get("AIS_SITE_URL", "https://vedasistent.uz").rstrip("/")
T.env.globals["site_url"] = SITE_URL
PUBLIC_PAGES = [("/", "1.0", "weekly"), ("/register", "0.8", "monthly"), ("/oferta", "0.3", "yearly"), ("/maxfiylik", "0.3", "yearly")]
FAQ = [
    {"q_uz": "AIS asistent nima?", "q_ru": "Что такое AIS asistent?",
     "a_uz": "Bojxona brokerlari va tashqi savdo kompaniyalari uchun xizmat: yuklangan hujjatlardan AIS «Декларант» dasturiga "
             "import qilinadigan bojxona yuk deklaratsiyasi (BYD) XML faylini tayyorlaydi. GoldSoft yoki Bojxona qo'mitasining "
             "rasmiy mahsuloti emas.",
     "a_ru": "Сервис для таможенных брокеров и участников ВЭД: из загруженных документов готовит XML-файл грузовой таможенной "
             "декларации (ГТД) для импорта в АИС «Декларант». Не является официальным продуктом GoldSoft или Таможенного комитета."},
    {"q_uz": "Qaysi hujjatlar kerak?", "q_ru": "Какие документы нужны?",
     "a_uz": "Odatda invoys, transport hujjati (CMR, temir yo'l yoki aviayuk xati), packing list, tranzit deklaratsiyasi, kontrakt "
             "va kelib chiqish sertifikati. PDF, rasm va Excel fayllar qabul qilinadi.",
     "a_ru": "Обычно инвойс, транспортный документ (CMR, ж/д или авианакладная), упаковочный лист, транзитная декларация, "
             "контракт и сертификат происхождения. Принимаются PDF, фото и Excel."},
    {"q_uz": "Qaysi bojxona rejimlari qo'llab-quvvatlanadi?", "q_ru": "Какие таможенные режимы поддерживаются?",
     "a_uz": "21 rejim: import (ИМ 40), eksport (ЭК 10), tranzit (ТР 80), vaqtincha olib kirish va olib chiqish, bojxona ombori, "
             "qayta ishlash, НД va ПНД va boshqalar — har biri 2773-son yo'riqnomaning tegishli bobi bo'yicha.",
     "a_ru": "21 режим: импорт (ИМ 40), экспорт (ЭК 10), транзит (ТР 80), временный ввоз и вывоз, таможенный склад, "
             "переработка, НД и ПНД и другие — каждый по соответствующей главе Инструкции № 2773."},
    {"q_uz": "Natijani tekshirish kerakmi?", "q_ru": "Нужно ли проверять результат?",
     "a_uz": "Ha. Tizim har bir grafaning manbasini ko'rsatadi va shubhali joylarni belgilaydi, lekin XML'ni AIS'ga yuborishdan "
             "oldin tekshirish va javobgarlik foydalanuvchida.",
     "a_ru": "Да. Система показывает источник каждой графы и отмечает сомнительные места, но проверка перед отправкой в АИС "
             "и ответственность — на пользователе."},
    {"q_uz": "Hujjatlarim kimga ko'rinadi?", "q_ru": "Кто видит мои документы?",
     "a_uz": "Faqat sizga. Mutaxassis ularni faqat siz yordam markazida ruxsat berganingizda, 24 soat davomida ko'radi va har bir "
             "ko'rish jurnalga yoziladi.",
     "a_ru": "Только вы. Специалист видит их лишь с вашего разрешения в центре помощи, в течение 24 часов, и каждый просмотр "
             "записывается в журнал."},
]


def _ld_json():
    from .extra import plans_cfg, show_prices, PLAN_ORDER
    app_ld = {"@type": "SoftwareApplication", "name": "AIS asistent", "url": SITE_URL + "/",
              "applicationCategory": "BusinessApplication", "operatingSystem": "Web",
              "inLanguage": ["uz", "ru"], "areaServed": "UZ",
              "description": "Bojxona yuk deklaratsiyasi (BYD) XML faylini invoys, CMR, packing list va tranzit hujjatlaridan "
                             "AIS «Декларант» uchun tayyorlash; 21 bojxona rejimi, TN VED kodi, to'lovlar hisobi."}
    if show_prices():
        cfg = plans_cfg()
        app_ld["offers"] = [{"@type": "Offer", "name": k, "price": cfg[k]["price"], "priceCurrency": "UZS"}
                            for k in PLAN_ORDER if k in cfg]
    faq_ld = {"@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q["q_uz"], "acceptedAnswer": {"@type": "Answer", "text": q["a_uz"]}} for q in FAQ]}
    site_ld = {"@type": "WebSite", "name": "AIS asistent", "url": SITE_URL + "/", "inLanguage": ["uz", "ru"]}
    return json.dumps({"@context": "https://schema.org", "@graph": [site_ld, app_ld, faq_ld]},
                      ensure_ascii=False).replace("</", "<\\/")


def landing(request):
    from .extra import plans_cfg, show_prices, PLAN_ORDER
    from .phone import reg_open
    from .regimes import BY_KEY
    pre = {"IM": "ИМ", "EK": "ЭК", "TR": "ТР", "ND": "НД"}
    regs = [{"code": "ПНД" if k.endswith("PND") else f"{pre.get(r['dir'], r['dir'])} {r['code']}", "uz": r["uz"], "ru": r["ru"]}
            for k, r in BY_KEY.items()]
    cfg = plans_cfg()
    prices = [(k, cfg[k]) for k in PLAN_ORDER if k in cfg] if show_prices() else []
    return render(request, "landing.html", reg=reg_open(), regimes=regs, prices=prices, faq=FAQ, ld_json=_ld_json(),
                  logged=bool(request.session.get("uid")))


@app.get("/sayt", response_class=HTMLResponse)
def site_home(request: Request):
    """Kabinetdagi logotip: kirgan foydalanuvchi ham saytning bosh (tanishtiruv) sahifasini ko'radi."""
    return landing(request)


@app.get("/robots.txt", response_class=PlainTextResponse)
def robots_txt():
    private = ["/admin", "/decl", "/companies", "/company", "/check", "/tnved", "/tranzit", "/profile", "/account",
               "/help", "/plans", "/qonun", "/forgot", "/verify-phone", "/setup", "/login_2fa", "/job", "/files", "/static/sinov",
               "/inbox", "/tovarlar", "/firma", "/taklif", "/yuklash", "/video/", "/kabinet", "/sayt"]
    return ("User-agent: *\nAllow: /\n" + "".join(f"Disallow: {p}\n" for p in private)
            + f"\nSitemap: {SITE_URL}/sitemap.xml\n")


@app.get("/sitemap.xml")
def sitemap_xml():
    from .growth import public_paths
    urls = "".join(f"<url><loc>{SITE_URL}{p}</loc><changefreq>{f}</changefreq><priority>{pr}</priority></url>"
                   for p, pr, f in PUBLIC_PAGES + public_paths())
    return Response('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    + urls + "</urlset>\n", media_type="application/xml")


@app.get("/llms.txt", response_class=PlainTextResponse)
def llms_txt():
    lines = ["# AIS asistent", "",
             "> Bojxona brokerlari va tashqi savdo kompaniyalari uchun xizmat (O'zbekiston): invoys, CMR, packing list, "
             "tranzit deklaratsiyasi va IDN'dan AIS «Декларант» dasturiga import qilinadigan bojxona yuk deklaratsiyasi (BYD/ГТД) "
             "XML faylini 2773-son yo'riqnoma va Bojxona kodeksi bo'yicha tayyorlaydi. Mustaqil xizmat; GoldSoft yoki Bojxona "
             "qo'mitasining rasmiy mahsuloti emas.", "",
             "## Imkoniyatlar", "- BYD XML: 1–54-grafalar, C grafa, 44-grafa hujjatlari, 31-grafa matni",
             "- 21 bojxona rejimi (ИМ 40, ЭК 10, ТР 80, ИМ 74, НД/ПНД va boshqalar)",
             "- 47-grafa to'lovlari: yig'im, boj, aksiz, QQS", "- TN VED kodini tavsif, rasm yoki Excel invoys bo'yicha topish",
             "- Tayyor deklaratsiyani hujjatlar bilan solishtirib tekshirish", "",
             "## Sahifalar", f"- [Bosh sahifa]({SITE_URL}/): xizmat haqida, savollar",
             f"- [Ro'yxatdan o'tish]({SITE_URL}/register)", f"- [Foydalanish shartlari]({SITE_URL}/terms)",
             f"- [Demo: namunaviy hujjatlardan BYD]({SITE_URL}/demo)", f"- [Bojxona to'lovlari kalkulyatori]({SITE_URL}/kalkulyator)",
             f"- [TN VED kodini qidirish]({SITE_URL}/kod-qidiruv)", f"- [BYD grafalari qo'llanmasi (ИМ 40, 2773-son yo'riqnoma)]({SITE_URL}/qollanma)",
             f"- [Video darsliklar]({SITE_URL}/darslik)", f"- [Aniqlik statistikasi]({SITE_URL}/aniqlik)", "",
             "## Savollar"]
    lines += [f"- {q['q_uz']} — {q['a_uz']}" for q in FAQ]
    return "\n".join(lines) + "\n"


FAVICON = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="14" fill="#0B6E99"/>'
           '<text x="32" y="44" font-family="Segoe UI,Arial,sans-serif" font-size="36" font-weight="700" fill="#fff" '
           'text-anchor="middle">A</text></svg>')


@app.get("/favicon.svg")
@app.get("/favicon.ico")
def favicon():
    return Response(FAVICON, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=604800"})


@app.get("/", response_class=HTMLResponse)
def root(request: Request):
    """vedasistent.uz — har doim saytning bosh (tanishtiruv) sahifasi; kabinet — /kabinet."""
    if not db.q("SELECT id FROM users LIMIT 1", one=True):
        return RedirectResponse("/setup", 303)
    return landing(request)


@app.get("/kabinet", response_class=HTMLResponse)
def home(request: Request):
    u = user(request)
    from .legal import needs_accept
    if needs_accept(u):                        # oferta yangi tahriri (yoki eski foydalanuvchi) — avval qabul qilsin
        return RedirectResponse("/oferta/qabul", 303)
    jobs = db.q("""SELECT j.*, c.name cname FROM jobs j LEFT JOIN companies c ON c.id=j.company_id
                   WHERE j.user_id=? AND j.status!='ochirilgan' ORDER BY j.id DESC LIMIT 15""", (u["id"],))
    comps = db.q("SELECT * FROM companies WHERE user_id=? ORDER BY name", (u["id"],))
    from .more import warnings_for
    return render(request, "home.html", u, jobs=[dict(j, decl=db.jload(j["decl_json"], {})) for j in jobs], comps=comps,
                  warns=warnings_for(u["id"]))


# ------------------------------------------------------------------ kompaniyalar
@app.get("/companies", response_class=HTMLResponse)
def companies(request: Request):
    u = user(request)
    comps = db.q("""SELECT c.*, (SELECT COUNT(*) FROM jobs j WHERE j.company_id=c.id AND j.module='decl' AND j.status='tayyor') n
                    FROM companies c WHERE user_id=? ORDER BY name""", (u["id"],))
    from .ais_web import can_ais, req_missing
    comps = [dict(c, miss=req_missing(c)) for c in comps]
    return render(request, "companies.html", u, comps=comps, ais=can_ais(u))


def template_from_xml(path):
    decl = parse_xml(path)
    decl.pop("dts_p10", None)
    if decl.get("decl_kind") != "ПНД":
        decl.pop("reg_number", None)
        decl["blank"] = "ED"
    return decl


def _company_input_error(name, inn):
    if not name:
        return "Kompaniya nomini kiriting / Укажите название компании"
    if inn and not (inn.isdigit() and len(inn) in (9, 14)):
        return "STIR 9 raqam (yoki JShShIR 14 raqam) bo'lishi kerak / ИНН — 9 цифр (или ПИНФЛ — 14 цифр)"
    return None


@app.post("/companies/new")
async def company_new(request: Request, name: str = Form(...), inn: str = Form(""), xml: UploadFile = File(None)):
    u = user(request)
    from .extra import company_limit_ok
    if not company_limit_ok(u):
        flash(request, "Tarifingizdagi kompaniya yacheykalari soni tugadi", "err")
        return RedirectResponse("/companies", 303)
    tmpl, src = None, None                     # namuna XML endi qabul qilinmaydi — rekvizitlar + yo'riqnoma
    name, inn = (name or "").strip()[:300], re.sub(r"\s", "", inn or "")
    bad = _company_input_error(name, inn)
    if bad:
        flash(request, bad, "err")
        return RedirectResponse("/companies", 303)
    dup = db.q("SELECT id FROM companies WHERE user_id=? AND inn=? AND inn!=''", (u["id"], inn), one=True)
    if dup:
        flash(request, "Bu STIR bilan kompaniya allaqachon bor — o'sha ochildi / Компания с этим ИНН уже есть — открыта она")
        return RedirectResponse(f"/company/{dup['id']}", 303)
    cid = db.ex("INSERT INTO companies(user_id,name,inn,template_json,template_src,created) VALUES(?,?,?,?,?,?)",
                (u["id"], name, inn, json.dumps(tmpl, ensure_ascii=False) if tmpl else None, src, db.now()))
    if not tmpl:
        flash(request, "Kompaniya yaratildi. Endi doimiy rekvizitlarni to'ldiring (Soliq bazasidan to'ldirish tugmasi bor)")
        return RedirectResponse(f"/company/{cid}#req", 303)
    return RedirectResponse(f"/company/{cid}", 303)


@app.get("/company/{cid}", response_class=HTMLResponse)
def company(request: Request, cid: int):
    u = user(request)
    c = own_company(u, cid)
    from .more import contract_used
    docs = []
    for d in db.q("SELECT * FROM company_docs WHERE company_id=? ORDER BY COALESCE(code44, kind), id", (cid,)):
        d = dict(d)
        if d["kind"] == "contract" and d.get("amount"):
            d["used"] = contract_used(cid, d.get("number") or d["title"])
            d["pct"] = min(100, d["used"] / d["amount"] * 100)
        docs.append(d)
    jobs = db.q("SELECT * FROM jobs WHERE company_id=? AND module='decl' AND status!='ochirilgan' ORDER BY id DESC LIMIT 30", (cid,))
    tmpl = db.jload(c["template_json"])
    regs = sorted(k for k in company_regimes(c) if k)
    from .regimes import DOCS44
    common = ["301", "302", "307", "303", "305", "306", "417", "441", "851", "701", "702", "419", "404", "406", "101",
              "809", "810", "821", "502", "222", "220"]
    codes44 = [DOCS44[k] for k in common if k in DOCS44] + [v for k, v in sorted(DOCS44.items()) if k not in common]
    from .ais_web import REQ_FORM, can_ais, company_req
    from . import aisdb
    req, req_src = company_req(c)
    ais_e = aisdb.company(c["inn"]) if can_ais(u) and c["inn"] else None
    return render(request, "company.html", u, c=c, docs=docs, tmpl=tmpl, regs=regs, codes44=codes44, ncommon=sum(1 for k in common if k in DOCS44),
                  req=req, req_src=req_src, req_form=REQ_FORM, ais_on=can_ais(u), ais_e=ais_e,
                  bcon=(db.jload(c["req_json"], {}) or {}).get("broker_contract") or {} if c["req_json"] else {},
                  tmpl_text=json.dumps(tmpl, ensure_ascii=False, indent=2) if tmpl else "",
                  jobs=[dict(j, decl=db.jload(j["decl_json"], {})) for j in jobs])


def kind_of_code(code):
    c = (code or "").split()[0] if code else ""
    if c == "301":
        return "contract"
    if c in ("302", "307"):
        return "spec"
    if c[:1] in ("4", "7") or c in ("101", "851"):
        return "cert"
    if c == "POA":
        return "poa"
    return "other"


@app.post("/company/{cid}/doc")
async def company_doc(request: Request, cid: int):
    u = user(request)
    own_company(u, cid)
    form = await request.form()
    L_ = lambda k: form.getlist(k)
    codes, nums, dates, valids, amts, curs, files, notes = (L_("code"), L_("number"), L_("doc_date"), L_("valid_until"),
                                                             L_("amount"), L_("currency"), L_("file"), L_("note"))
    from .regimes import DOCS44
    n = 0
    for i, code in enumerate(codes):
        f = files[i] if i < len(files) else None
        g = lambda arr: (str(arr[i]).strip() if i < len(arr) else "")
        code = str(code).strip()
        has_file = bool(getattr(f, "filename", ""))
        # fayl bo'lmasa ham: kod va raqam (yoki sana) kiritilgan bo'lsa hujjat saqlanadi — 44-grafaga yoziladi
        if not has_file and not (code and (g(nums) or g(dates))):
            continue
        saved = [{"path": "", "name": ""}]
        if has_file:
            try:
                saved = await save_uploads([f], os.path.join(db.UPLOADS, f"u{u['id']}", f"c{cid}"))
            except ValueError as e:
                flash(request, str(e), "err")
                return RedirectResponse(f"/company/{cid}", 303)
        info = DOCS44.get(code.split()[0]) if code else None
        title = f"{code} {info['code']}" if info else (code or saved[0]["name"])
        try:
            amount = to_num(g(amts))
        except ValueError:
            amount = None
        db.ex("""INSERT INTO company_docs(company_id,kind,title,path,created,number,amount,currency,valid_until,code44,doc_date,note)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
              (cid, kind_of_code(code), title, saved[0]["path"], db.now(), g(nums)[:100] or None, amount,
               g(curs).upper()[:3] or None, g(valids) or None, code or None, g(dates) or None, g(notes)[:300] or None))
        n += 1
    flash(request, "Hujjat yacheykaga saqlandi" if n else "Hujjat kodi va raqamini kiriting yoki fayl tanlang", "ok" if n else "err")
    return RedirectResponse(f"/company/{cid}", 303)


@app.get("/company/{cid}/doc/{did}/file")
def company_doc_file(request: Request, cid: int, did: int):
    u = user(request)
    own_company(u, cid)
    d = db.q("SELECT * FROM company_docs WHERE id=? AND company_id=?", (did, cid), one=True)
    if not d or not d["path"] or not os.path.exists(d["path"]):
        return RedirectResponse(f"/company/{cid}", 303)
    return FileResponse(d["path"], filename=os.path.basename(d["path"]))


@app.post("/company/{cid}/doc/{did}/edit")
async def company_doc_edit(request: Request, cid: int, did: int):
    """Doimiy hujjatni tahrirlash: raqam, sana, muddat, izoh, summa; xohlasa faylni almashtirish."""
    u = user(request)
    own_company(u, cid)
    d = db.q("SELECT * FROM company_docs WHERE id=? AND company_id=?", (did, cid), one=True)
    if not d:
        return RedirectResponse(f"/company/{cid}", 303)
    form = await request.form()
    g = lambda k: str(form.get(k) or "").strip()
    try:
        amount = to_num(g("amount")) if g("amount") else None
    except ValueError:
        amount = None
    path = d["path"]
    f = form.get("file")
    if getattr(f, "filename", ""):
        try:
            saved = await save_uploads([f], os.path.join(db.UPLOADS, f"u{u['id']}", f"c{cid}"))
        except ValueError as e:
            flash(request, str(e), "err")
            return RedirectResponse(f"/company/{cid}#docs", 303)
        try:
            if path:
                os.remove(path)
        except OSError:
            pass
        path = saved[0]["path"]
    db.ex("UPDATE company_docs SET number=?, doc_date=?, valid_until=?, note=?, amount=?, currency=?, path=? WHERE id=?",
          (g("number")[:100] or None, g("doc_date") or None, g("valid_until") or None, g("note")[:300] or None, amount,
           g("currency").upper()[:3] or None, path, did))
    flash(request, "Saqlandi")
    return RedirectResponse(f"/company/{cid}#docs", 303)


@app.post("/company/{cid}/doc/{did}/delete")
def company_doc_del(request: Request, cid: int, did: int):
    u = user(request)
    own_company(u, cid)
    d = db.q("SELECT * FROM company_docs WHERE id=? AND company_id=?", (did, cid), one=True)
    if d:
        db.ex("DELETE FROM company_docs WHERE id=?", (did,))
        try:
            if d["path"]:
                os.remove(d["path"])
        except OSError:
            pass
    return RedirectResponse(f"/company/{cid}", 303)


@app.post("/company/{cid}/edit")
def company_edit(request: Request, cid: int, name: str = Form(...), inn: str = Form(""), notes: str = Form("")):
    u = user(request)
    own_company(u, cid)
    name, inn = (name or "").strip()[:300], re.sub(r"\s", "", inn or "")
    bad = _company_input_error(name, inn)
    if bad:
        flash(request, bad, "err")
        return RedirectResponse(f"/company/{cid}", 303)
    db.ex("UPDATE companies SET name=?, inn=?, notes=? WHERE id=?", (name, inn, (notes or "")[:5000], cid))
    flash(request, "Saqlandi")
    return RedirectResponse(f"/company/{cid}", 303)


@app.get("/api/mxik")
def api_mxik(request: Request, hs: str = "", q: str = "", code: str = ""):
    user(request)
    from . import mxik
    try:
        if code:
            return {"ok": True, "card": mxik.card(code)}
        return {"ok": True, "items": mxik.candidates(hs, q)}
    except mxik.MxikError as e:
        return {"ok": False, "error": str(e)}


@app.get("/api/rates")
def api_rates(request: Request, date: str = ""):
    user(request)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date or ""):
        return {}
    r = rates.get(date)
    return {k: r[k] for k in ("USD", "EUR", "RUB", "CNY") if k in r} | ({"ok": True} if r else {"ok": False})


# ------------------------------------------------------------------ deklaratsiya
PROFILE_FIELDS = [
    ("broker_name", "Broker firmasi nomi", "Название брокерской фирмы"),
    ("broker_inn", "Broker firmasi STIR", "ИНН брокерской фирмы"),
    ("broker_address", "Broker firmasi manzili", "Адрес брокерской фирмы"),
    ("decl_name", "Deklarant F.I.Sh.", "ФИО декларанта"),
    ("decl_pinfl", "Deklarant JSHSHIR", "ПИНФЛ декларанта"),
    ("decl_phone", "Telefon", "Телефон"),
    ("decl_email", "E-pochta", "Эл. почта"),
    ("decl_place", "Joy (shahar)", "Место (город)"),
]


def profile_of(u):
    try:
        return json.loads(u["profile_json"] or "{}")
    except (json.JSONDecodeError, TypeError, IndexError, KeyError):
        return {}


def apply_profile(decl, u):
    """14-grafa (broker) va 54-grafa (deklarant) — foydalanuvchi profilidan."""
    p = profile_of(u)
    if not p:
        return
    br = decl.setdefault("broker", {})
    for k_from, k_to in (("broker_name", "name"), ("broker_inn", "inn"), ("broker_address", "address")):
        if p.get(k_from):
            br[k_to] = p[k_from]
    dc = decl.setdefault("declarant", {})
    for k_from, k_to in (("decl_name", "name"), ("decl_pinfl", "pinfl"), ("decl_phone", "phone"),
                         ("decl_email", "email"), ("decl_place", "place")):
        if p.get(k_from):
            dc[k_to] = p[k_from]


@app.get("/profile", response_class=HTMLResponse)
def profile_page(request: Request):
    u = user(request)
    return render(request, "profile.html", u, pf=profile_of(u), fields=PROFILE_FIELDS)


@app.post("/profile")
async def profile_save(request: Request):
    u = user(request)
    form = await request.form()
    p = {k: str(form.get(k) or "").strip()[:300] for k, _, _ in PROFILE_FIELDS}
    p["decl_pinfl"] = re.sub(r"\D", "", p["decl_pinfl"])[:14]
    p["broker_inn"] = re.sub(r"\D", "", p["broker_inn"])[:9]
    name = str(form.get("name") or "").strip()[:80]
    db.ex("UPDATE users SET profile_json=?, name=COALESCE(NULLIF(?, ''), name) WHERE id=?",
          (json.dumps(p, ensure_ascii=False), name, u["id"]))
    db.audit(u, "profilni o'zgartirdi", "", u["id"])
    flash(request, "Profil saqlandi")
    return RedirectResponse("/profile", 303)


def company_template(c, key):
    """Kompaniyaning shu rejim uchun shabloni (asosiy shablon yoki rejimga xos shablonlar jadvali)."""
    from .regimes import template_key
    main_t = db.jload(c["template_json"]) if c["template_json"] else None
    if main_t and template_key(main_t) == key:
        return main_t
    r = db.q("SELECT template_json FROM company_templates WHERE company_id=? AND regime=?", (c["id"], key), one=True)
    return json.loads(r["template_json"]) if r else None


def company_regimes(c):
    from .regimes import template_key
    keys = set()
    if c["template_json"]:
        keys.add(template_key(db.jload(c["template_json"])))
    keys |= {r["regime"] for r in db.q("SELECT regime FROM company_templates WHERE company_id=?", (c["id"],))}
    return keys


@app.get("/decl/new", response_class=HTMLResponse)
def decl_new(request: Request, company: str = "0", regime: str = ""):
    from . import regimes as R
    u = user(request)
    comps = db.q("SELECT * FROM companies WHERE user_id=? ORDER BY name", (u["id"],))
    have = {}                                   # namuna shablonlar endi ishlatilmaydi
    if not regime or regime not in R.BY_KEY:
        return render(request, "decl_regime.html", u, groups=R.GROUPS, regimes=R.REGIMES, have=have, company=company)
    r = R.regime(regime)
    from .extra import company_limit_ok
    from .ais_web import can_ais
    cinfo = []
    for c in comps:
        rows = db.q("SELECT kind, code44 FROM company_docs WHERE company_id=?", (c["id"],))
        from .ais_web import req_missing
        has_t = False                           # faqat rekvizitlar (namuna XML yo'q)
        cinfo.append({"id": c["id"], "name": c["name"], "tmpl": has_t, "miss": [] if has_t else req_missing(c),
                      "miss_ru": [] if has_t else req_missing(c, "ru"),
                      "kinds": sorted({d["kind"] for d in rows}),
                      "codes": sorted({(d["code44"] or "").split()[0] for d in rows if d["code44"]})})
    from .growth import inbox_recent
    return render(request, "decl_new.html", u, r=r, comps=cinfo, sel=company, today=date.today().isoformat(),
                  inbox=[x for x in inbox_recent(u["id"]) if not x["used_job"]],
                  fv=request.session.pop("decl_form", {}), can_new=company_limit_ok(u),
                  checklist_uz=R.checklist_text(regime, "uz"), checklist_ru=R.checklist_text(regime, "ru"),
                  kmod=R.kodeks_articles(regime), ais=can_ais(u))


def apply_main(decl, number, ddate, rate_usd, rate_eur, rate_other):
    decl["number"] = number.strip()
    if decl.get("decl_kind") != "ПНД":
        decl["date"] = ddate
        decl["rate_usd"] = float(rate_usd)
        if rate_eur:
            decl["rate_eur"] = float(rate_eur)
        cur = str(decl.get("currency") or "840")
        decl["rate"] = {"840": decl["rate_usd"], "978": decl.get("rate_eur")}.get(cur) or (float(rate_other) if rate_other else None)
        if not decl["rate"]:
            decl["rate"] = rate_for(cur, ddate)
        decl["_rate_cur"] = cur
    return decl


def rate_for(cur, day):
    """Valyuta kursi (1 birlik uchun so'm): MB (cbu.uz), bo'lmasa AIS ma'lumotnomasi."""
    cur = str(cur or "")
    if not cur or not day:
        return None
    if cur == "860":
        return 1.0
    v = (rates.get(str(day)[:10]) or {}).get(cur)
    if not v:
        try:
            from .aisdb import kurs
            v = kurs(day, cur)
        except Exception:
            v = None
    return float(v) if v else None


REQ_BUILD = [  # (tekshiruv, uz, ru) — XML yasashdan oldin majburiy
    (lambda d: d.get("number"), "YBD raqami", "номер ГТД"),
    (lambda d: d.get("date"), "sana", "дата"),
    (lambda d: d.get("post"), "bojxona posti (A/7-grafa)", "таможенный пост (графа A/7)"),
    (lambda d: d.get("currency"), "22-grafa valyuta", "графа 22: валюта"),
    (lambda d: d.get("rate"), "23-grafa kurs", "графа 23: курс"),
    (lambda d: d.get("items"), "tovarlar", "товары"),
]
REQ_BUILD_TRADE = [  # savdo grafalari ochiq rejimlar uchun (20-grafa bo'lsa)
    (lambda d: _blk(d, "exporter").get("name"), "2-grafa jo'natuvchi", "графа 2: отправитель"),
    (lambda d: _blk(d, "delivery").get("incoterm"), "20-grafa yetkazish sharti", "графа 20: условия поставки"),
]


def _blk(d, k):
    v = d.get(k)
    return v if isinstance(v, dict) else ({"name": v} if isinstance(v, str) and k == "exporter" else {})


def missing_for_build(decl):
    miss = [(uz, ru) for f, uz, ru in REQ_BUILD if not f(decl)]
    if decl.get("decl_kind") != "ПНД" and _blk(decl, "delivery").get("P241T1"):
        miss += [(uz, ru) for f, uz, ru in REQ_BUILD_TRADE if not f(decl)]
    items = decl.get("items")
    if not isinstance(items, list):
        return miss + ([] if not items else [("tovarlar ro'yxati", "список товаров")])
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            miss.append((f"{i + 1}-tovar ma'lumoti", f"данные товара {i + 1}"))
            continue
        if not re.fullmatch(r"\d{10}", str(it.get("hs") or "")):
            miss.append((f"{i + 1}-tovar TN VED kodi", f"код ТН ВЭД товара {i + 1}"))
    return miss


@app.post("/decl/new")
async def decl_create(request: Request):
    from . import regimes as R
    u = user(request)
    form = await request.form()
    g = lambda k: str(form.get(k) or "").strip()
    key = g("regime")
    r = R.regime(key)
    if not r:
        return RedirectResponse("/decl/new", 303)
    company_id, number, ddate = g("company_id"), g("number"), g("ddate")
    rate_usd, rate_eur, rate_other, note = g("rate_usd"), g("rate_eur"), g("rate_other"), g("note")
    fields = {f["key"]: g("f_" + f["key"]) for f in r["fields"]}
    idn_raw = g("idn")
    keep = {"number": number, "ddate": ddate, "rate_usd": rate_usd, "rate_eur": rate_eur, "rate_other": rate_other, "idn": idn_raw,
            "note": note, "new_name": g("new_name"), "new_inn": g("new_inn"), **{"f_" + k: v for k, v in fields.items()}}
    back = f"/decl/new?regime={key}&company="

    def fail(msg, comp=""):
        flash(request, msg, "err")
        request.session["decl_form"] = keep
        return RedirectResponse(back + str(comp or company_id), 303)

    if number:                                  # 54-grafa 5-band: tartib raqami — 6 xona (yo'riqnoma 5-bob, 25-band)
        nd_ = re.sub(r"\D", "", number)
        if not nd_ or len(nd_) > 6:
            return fail("YBD raqami 6 xonali son bo'lishi kerak (masalan 000167) / Номер ГТД — 6 цифр (например 000167)")
        number = keep["number"] = nd_.zfill(6)
    idn = None
    if idn_raw:                                 # C grafa 1: kontrakt IDN (YEIAT) — 5 guruh raqam
        from .rules2773 import IDN_RE
        _d27 = re.sub(r"\D", "", idn_raw)
        if len(_d27) == 27:                     # E-Contract'dan bitta qator qilib nusxalangan IDN
            idn_raw = f"{_d27[:9]} {_d27[9:18]} {_d27[18:20]} {_d27[20:22]} {_d27[22:]}"
        m_ = IDN_RE.match(re.sub(r"[^\d]+", " ", idn_raw))
        if not m_:
            return fail("IDN 5 guruh raqamdan iborat bo'lishi kerak: «203556638 312916348 26 02 00001» / "
                        "IDN — 5 групп цифр: «203556638 312916348 26 02 00001»")
        idn = {"bank_inn": m_.group(1), "payer_inn": m_.group(2), "P97T1": m_.group(3), "P98T1": m_.group(4),
               "number": m_.group(5)}
    if key == "IM40PND":
        if not number:
            return fail("YBD raqamini kiriting (sana va kurs НД dan olinadi)")
    elif not number or not ddate or not rate_usd:
        return fail("YBD raqami, sana va USD kursini kiriting")
    if not check_limit(request, u):
        request.session["decl_form"] = keep
        return RedirectResponse(back + company_id, 303)
    # 1) kompaniya — avval rekvizitlari to'ldirilgan bo'lishi shart; shablon: saqlangan yoki rekvizitlardan
    if not company_id.isdigit():
        return fail("Kompaniyani tanlang. Yangi kompaniya bo'lsa — avval «Kompaniyalar» bo'limida yarating va rekvizitlarini to'ldiring")
    c = own_company(u, int(company_id))
    from .ais_web import auto_template, req_missing
    tmpl = None                                 # oldingi deklaratsiya/XML shablon sifatida ishlatilmaydi
    if not tmpl:
        miss = req_missing(c)
        if miss:
            return fail(f"«{c['name']}» rekvizitlari to'liq emas: {', '.join(miss)}. Kompaniya sahifasida to'ldiring. / "
                        f"Реквизиты «{c['name']}» не заполнены: {', '.join(req_missing(c, 'ru'))}. Заполните на странице компании.")
        tmpl, src = auto_template(u, c, key)
        if not tmpl:
            return fail(f"Shablon tuzib bo'lmadi ({src}). Kompaniya sahifasida rekvizitlarni tekshiring. / "
                        f"Не удалось составить шаблон ({src}). Проверьте реквизиты на странице компании.")
    # 2) hujjatlar — bitta maydondan (ro'yxat faqat eslatma)
    cdocs = db.q("SELECT * FROM company_docs WHERE company_id=?", (c["id"],))
    jid = db.ex("INSERT INTO jobs(user_id,company_id,module,status,created,regime) VALUES(?,?,?,?,?,?)",
                (u["id"], c["id"], "decl", "jarayonda", db.now(), key))
    try:
        folder = os.path.join(db.UPLOADS, f"u{u['id']}", f"j{jid}")
        saved = await save_uploads([f for f in form.getlist("files") if getattr(f, "filename", "")], folder)
        inbox_ids = [int(x) for x in form.getlist("inbox_ids") if str(x).isdigit()]
        if inbox_ids:                                   # «Kiruvchi hujjatlar»dan (Telegram / mijoz havolasi)
            from .growth import inbox_files, inbox_mark
            import shutil
            for fi in inbox_files(u["id"], inbox_ids):
                safe_ = re.sub(r"[^\w.\-]+", "_", fi["name"])
                dst = os.path.join(folder, f"{secrets.token_hex(4)}_{safe_}")
                shutil.copy2(fi["path"], dst)
                saved.append({"name": fi["name"], "path": dst})
            inbox_mark(inbox_ids, jid)
        if not saved:
            raise ValueError("Hujjat yuklanmadi")
    except ValueError as e:
        db.ex("UPDATE jobs SET status='xato', error=? WHERE id=?", (str(e), jid))
        return fail(f"Xato: {e}", c["id"])
    db.ex("UPDATE jobs SET files_json=? WHERE id=?", (json.dumps(saved, ensure_ascii=False), jid))
    request.session["decl_form"] = keep          # xato bo'lsa «Qayta urinish»da forma to'ldirilgan holda ochiladi

    def work():
            parts = [f"BOJXONA REJIMI: {r['dir']} {r['code']} — {r['uz']} ({r['ru']}). "
                     f"BYDni 2773-son yo'riqnomaning {r['bob']}-bobi ({r['bands']}-bandlar) bo'yicha to'ldiring; "
                     f"deklarant to'ldiradigan grafalar: {r['grafas']}. "
                     "Yuklangan fayllar turini o'zingiz aniqlang; shu rejimda kutiladigan hujjatlar (44-grafa kodlari): "
                     + "; ".join(f"{d['code']} {d['uz']}" for d in r["docs"]) + "."]
            from . import rules2773 as _r27
            _rl = _r27.role(key)
            parts.append({"8": "Kompaniya (mijoz) — 8-grafa (qabul qiluvchi); 2-grafa — chet ellik jo'natuvchi, hujjatlardan.",
                          "2": "Kompaniya (mijoz) — 2-grafa (eksportyor) va 9-grafa; 8-grafa (consignee) — chet ellik xaridor "
                               "hujjatlardan, 17-grafa (dest_country) — borish mamlakati.",
                          "9": "Kompaniya (mijoz) — 9-grafa (tashuvchi); 2 va 8-grafalar — transport hujjatidagi jo'natuvchi "
                               "va qabul qiluvchi, 15/17 — jo'natish va borish mamlakatlari."}[_rl]
                         + " Ustuvorlik: yo'riqnoma bobi va Kodeks → yangi hujjatlar → kompaniya hujjatlari → shablon "
                           "(faqat doimiy ma'lumot va tavsif uslubi). Bobda sanalmagan grafani to'ldirmang.")
            for f in r["fields"]:
                if fields.get(f["key"]):
                    parts.append(f"{f['uz']}: {fields[f['key']]}")
            try:                                   # AIS Deklarant rejim jadvali: qaysi grafalar yopiq
                from .aisdb import open_map
                om, _m = open_map(tmpl.get("regime"), tmpl.get("procedure"))
                if om:
                    closed = [k[2:] for k, v in om.items() if not v and k.startswith("Gr")]
                    parts.append("AIS Deklarant bo'yicha bu rejimda YOPIQ grafalar (to'ldirilmaydi, qiymat bermang): "
                                 + ", ".join(closed) + ("; DTS (bojxona qiymati deklaratsiyasi) yo'q." if not om.get("DTS", True) else "."))
            except Exception:
                pass
            if tmpl.get("_from") == "skeleton":
                parts.append("Shablon namunasiz (faqat kompaniya rekvizitlari va rejim qoidalari). Tovarlar, jo'natuvchi, "
                             "transport, hujjatlar — to'liq yangi hujjatlardan oling; 31-grafa tavsifini ruscha, AIS uslubida yozing.")
            rules = R.rules_text(key)
            if rules:
                parts.append(rules)
            if note:
                parts.append("Deklarant izohi: " + note)
            try:                                   # deklarantning tovarlar bazasi (avval tasdiqlangan kodlar)
                from .growth import goods_prompt
                gp = goods_prompt(u, c["id"])
                if gp:
                    parts.append(gp)
            except Exception:
                pass
            if key == "IM40PND":
                from . import pnd
                t2 = json.loads(json.dumps(tmpl))
                apply_profile(t2, u)
                nd = pnd.read_nd(saved, u["id"], jid, note)
                decl, warns = pnd.build(nd, c, u, t2, note)
                decl["number"] = number
                out = {"warnings": warns, "confidence": nd.get("confidence"), "_model": nd.get("_model"), "nd": nd,
                       "sources": {"*": "НД"}}
            else:
                from . import rules2773
                role = rules2773.role(key)
                t_n = ai.neutralize(tmpl)          # namunadan faqat kompaniyaning doimiy ma'lumotlari
                out = ai.extract(t_n, cdocs, saved, u["id"], jid, "\n\n".join(parts), role=role)
                decl = ai.merge(t_n, out.get("patch") or {}, role=role)
                clean = lambda v: re.sub(r"\s", "", v or "").replace(",", ".")
                decl = apply_main(decl, number, ddate, clean(rate_usd), clean(rate_eur), clean(rate_other))
                # 24-grafa o'ng qismi: AI taxmin qilgan hisob-kitob valyutasi invoys/kontrakt valyutasidan farq qilsa — invoys valyutasi
                _s62 = str((out.get("sources") or {}).get("P62T1") or "").lower()
                if decl.get("P62T1") and decl.get("currency") and str(decl["P62T1"]) != str(decl["currency"]) \
                        and re.search(r"taxmin|предпол|guess|assum|возможно|ehtimol", _s62):
                    out.setdefault("warnings", []).append({
                        "uz": f"24-grafa: hisob-kitob valyutasi {decl['P62T1']} taxmin edi — invoys/kontrakt valyutasi "
                              f"{decl['currency']} qo'yildi; kontraktda boshqa valyuta aniq yozilgan bo'lsa o'zgartiring",
                        "ru": f"Графа 24: валюта расчёта {decl['P62T1']} была предположением — указана валюта счёта/контракта "
                              f"{decl['currency']}; если в контракте прямо указана другая валюта, измените"})
                    decl["P62T1"] = decl["currency"]
            decl["_regime"] = key
            if idn:                                 # foydalanuvchi yozgan IDN — hujjatdagidan ustun
                decl["payment_doc"] = dict(decl.get("payment_doc") if isinstance(decl.get("payment_doc"), dict) else {}, **idn)
            apply_profile(decl, u)
            from .ais_web import broker_contract_text
            bct = broker_contract_text(c) if c else None
            if bct:                                 # 54-grafa 4-band: kompaniya bilan broker shartnomasi
                decl.setdefault("declarant", {})["contract"] = bct
            from . import mxik
            mx_notes = mxik.fill_decl(decl, u["id"], jid)
            if mx_notes:
                out.setdefault("warnings", []).extend(mx_notes)
            from .aisdb import regime_rules, strip_closed
            rr = regime_rules(strip_closed(decl), tmpl, {k: v for k, v in fields.items() if v})
            if rr:
                out.setdefault("warnings", []).extend(rr)
            db.ex("UPDATE jobs SET status='tekshirish', files_json=?, ai_json=?, decl_json=?, decl0=? WHERE id=?",
                  (json.dumps(saved, ensure_ascii=False), json.dumps(out, ensure_ascii=False),
                   json.dumps(decl, ensure_ascii=False), json.dumps(decl, ensure_ascii=False), jid))

    from . import bg
    bg.start(jid, work, user_errors=(ai.AIError, ValueError, KeyError))
    return RedirectResponse(f"/decl/{jid}", 303)


def build_all(decl):
    decl = copy.deepcopy(decl)
    try:
        from .aisdb import strip_closed, regime_rules
        strip_closed(decl)
        regime_rules(decl)
    except Exception:
        pass
    xml = build_xml(copy.deepcopy(decl))
    calc = compute(copy.deepcopy(decl))
    for it in calc["items"]:
        box31(calc, it)
    msgs = validate(calc)
    try:
        from .aisdb import grafa_check
        msgs += grafa_check(calc)
    except Exception:
        pass
    try:                                       # 2773-son yo'riqnoma: rejim bobi bo'yicha majburiy grafa/hujjatlar
        from . import rules2773
        if rules2773.key_of(decl) not in ("IM40", "IM40PND"):
            msgs += rules2773.check(decl)
    except Exception:
        pass
    if decl.get("decl_kind") == "ПНД":
        from .pnd import compare_payments
        msgs += compare_payments(decl, calc)
    now_total = deferred = D(0)
    rows = []
    for it in calc["items"]:
        for p in it["_payments"]:
            later = (p["type"] == "29" and calc.get("vat_deferred")) or \
                (calc.get("pay_method") == "УН" and p["type"] in ("20", "21", "27", "29"))   # shartli hisoblash
            rows.append({"item": it["no"], "type": p["type"],
                         "name": {"10": "Yig'im", "20": "Boj", "27": "Aksiz", "29": "QQS"}.get(p["type"], p["type"]),
                         "base": p["base"], "sum": p["sum"], "later": bool(later)})
            if later:
                deferred += p["sum"]
            else:
                now_total += p["sum"]
    return xml, calc, msgs, {"rows": rows, "now": now_total, "deferred": deferred, "until": calc.get("_vat_until"),
                             "un": calc.get("pay_method") == "УН"}


@app.get("/decl/{jid}", response_class=HTMLResponse)
def decl_review(request: Request, jid: int):
    u = user(request)
    j = own_job(u, jid, "decl")
    w = wait_page(request, u, j, f"/decl/new?regime={j['regime'] or ''}&company={j['company_id'] or ''}",
                  L_("Deklaratsiya", "Декларация"), need_key="decl_json")
    if w:
        return w
    request.session.pop("decl_form", None)
    decl = db.jload(j["decl_json"], {})
    aiout = db.jload(j["ai_json"], {})
    c = db.q("SELECT * FROM companies WHERE id=?", (j["company_id"],), one=True)
    result = db.jload(j["result_json"])
    try:
        from .aisdb import grafa_check
        gchk = grafa_check(decl)
    except Exception:
        gchk = []
    basis = None
    try:                                         # yo'riqnoma asosi: bob, bandlar, Kodeks moddalari, to'ldiriladigan grafalar
        from . import rules2773, regimes as R
        rk = rules2773.key_of(decl) or j["regime"]
        rr = R.BY_KEY.get(rk)
        if rr:
            if rk not in ("IM40", "IM40PND"):
                gchk = list(gchk) + rules2773.check(decl)
            a_, b_ = R.KODEKS_REJIM.get(rk, (None, None))
            bob = rr["bob"]
            basis = {"bob": bob, "bands": rr["bands"], "title": (R.BOBLAR.get(bob) or {}).get("title", ""),
                     "title_ru": (R.BOBLAR_RU.get(bob) or {}).get("title", ""), "kod": f"{a_}–{b_}" if a_ else "", "kod_a": a_,
                     "grafas": R.grafas(rr), "role": rules2773.role(rk)}
    except Exception:
        pass
    gcalc, gclosed = None, []
    try:                                         # BYD ko'rinishi: hisoblanadigan grafalar (12, 22, 31, 45, 46)
        from gtd.build import compute, box31
        cd = compute(copy.deepcopy(decl))
        gcalc = {"total_cv": str(cd.get("_total_cv") or ""), "total_inv": str(cd.get("_total_inv") or ""),
                 "stat": str(sum(it.get("_stat") or 0 for it in cd["items"])),
                 "rows": [{"cv": str(it.get("_cv_sum") or ""), "stat": str(it.get("_stat") or ""),
                            "box31": box31(cd, dict(it))} for it in cd["items"]]}
    except Exception:
        gcalc = None
    try:                                         # yo'riqnoma/AIS bo'yicha bu rejimda to'ldirilmaydigan grafalar
        from . import rules2773
        from .aisdb import open_map
        rk = rules2773.key_of(decl) or j["regime"]
        fs = rules2773.fill_set(rk)
        om, _ = open_map(decl.get("regime"), decl.get("procedure"))
        om = om or {}
        for g_ in ("2", "8", "9", "11", "12", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23", "24", "25", "26",
                   "28", "29", "30", "40", "44", "47", "49", "50", "C", "54"):
            if (fs and g_ not in fs and not any(x.startswith(g_) for x in fs)) or om.get("Gr" + g_) is False \
                    or (om.get("Gr" + g_ + "a") is False and om.get("Gr" + g_ + "b") is False):
                gclosed.append(g_)
    except Exception:
        gclosed = []
    from gtd.refs import PAYMENT_FORM
    try:
        from .growth import review_extras
        gx = review_extras(u, j, decl)
    except Exception:
        gx = {}
    gmark = {}
    try:                                         # BYD kataklarida xato/diqqat/tuzatilgan belgisi
        from gtd.build import compute as _cmp
        from gtd.validate import validate as _val
        vm = _val(_cmp(copy.deepcopy(decl)))
    except Exception:
        vm = []
    try:
        from .growth import edits_of
        ed = edits_of(json.loads(j["decl0"]), decl)["grafas"] if j["decl0"] else []
    except Exception:
        ed = []
    gmark = grafa_marks(list(vm) + list(gchk or []), ed)
    return render(request, "decl_review.html", u, j=j, c=c, decl=decl, aiout=aiout, result=result, gchk=gchk, basis=basis,
                  gcalc=gcalc, gclosed=gclosed, gx=gx, gmark=gmark,
                  pay_forms=sorted(PAYMENT_FORM.items()),
                  decl_text=json.dumps(decl, ensure_ascii=False, indent=2),
                  files=db.jload(j["files_json"], []))


def apply_sources(decl, form):
    """«Qiymatlar manbasi» kartasida deklarant qo'lda o'zgartirgan maydonlar."""
    g = lambda k: (form.get(k) or "").strip()
    ex = decl.setdefault("exporter", {})
    for k in ("name", "address", "on_behalf"):
        ex[k] = g(f"s_exp_{k}") or None
    decl["trade_country"] = g("s_trade_country") or decl.get("trade_country")
    decl["dispatch_country"] = g("s_dispatch_country") or decl.get("dispatch_country")
    dl = decl.setdefault("delivery", {})
    dl["incoterm"], dl["place"] = g("s_incoterm") or dl.get("incoterm"), g("s_place") or dl.get("place")
    tp = decl.setdefault("transport", {})
    tp.setdefault("departure", {}).update(number=g("s_dep_no") or None, country=g("s_dep_cty") or None)
    tp.setdefault("border", {}).update(number=g("s_bor_no") or None, country=g("s_bor_cty") or None)
    decl["currency"] = g("s_currency") or decl.get("currency")
    decl["border_post"] = g("s_border_post") or decl.get("border_post")
    if g("s_prev_no"):
        pv = decl.setdefault("previous_doc", {}) or {}
        old_cr = pv.get("crossed")
        pv.update(post=g("s_prev_post"), date=g("s_prev_date"), number=g("s_prev_no"), crossed=g("s_prev_crossed") or None)
        if pv.get("crossed") and pv["crossed"] != old_cr:
            pv["crossed_manual"] = True                    # qo'lda kiritilgan kirish sanasi — qoidalar o'zgartirmaydi
        decl["previous_doc"] = pv

    invs = []
    for line in (form.get("s_invoices") or "").splitlines():
        parts = [x.strip() for x in line.split("|")]
        if parts and parts[0]:
            invs.append({"number": parts[0], "date": parts[1] if len(parts) > 1 else None})
    if invs:
        decl["invoice"] = invs
    if g("s_ctr_no"):
        decl["contract"] = {"number": g("s_ctr_no"), "date": g("s_ctr_date") or None}
    # BYD ko'rinishidagi qo'shimcha grafalar: forma maydoni bor bo'lsa — qiymat (bo'sh bo'lsa tozalanadi)
    def put(obj, key, fk, digits=False):
        if fk in form:
            v = g(fk)
            obj[key] = (re.sub(r"\D", "", v) if digits else v) or None
    def blk(name):
        if not isinstance(decl.get(name), dict):
            decl[name] = {}
        return decl[name]
    for k, fk, dg in (("name", "s_cons_name", 0), ("address", "s_cons_address", 0), ("inn", "s_cons_inn", 1),
                      ("soato", "s_cons_soato", 1), ("phone", "s_cons_phone", 0), ("okpo", "s_cons_okpo", 1)):
        put(blk("consignee"), k, fk, dg)
    for k, fk, dg in (("name", "s_fin_name", 0), ("address", "s_fin_address", 0), ("inn", "s_fin_inn", 1), ("okpo", "s_fin_okpo", 1)):
        put(blk("financial"), k, fk, dg)
    for k, fk, dg in (("name", "s_bank_name", 0), ("bank_inn", "s_bank_inn", 1), ("holder_inn", "s_bank_holder", 1)):
        put(blk("bank"), k, fk, dg)
    for k, fk, dg in (("license", "s_insp_license", 0), ("license_date", "s_insp_date", 0), ("soato", "s_insp_soato", 1),
                      ("address", "s_insp_address", 0)):
        put(blk("inspection"), k, fk, dg)
    if "s_wh_license" in form:
        decl["warehouse"] = {"license": g("s_wh_license"), "license_date": g("s_wh_date") or None} if g("s_wh_license") else None
    rs_ = blk("responsible")
    if "s_resp_text" in form and g("s_resp_text") != (rs_.get("text") or ""):
        for k in ("name", "position", "phone"):             # qo'lda yozilgan matn ustun — AI'ning bo'laklari tashlanadi
            rs_.pop(k, None)
    for k, fk, dg in (("text", "s_resp_text", 0), ("poa_text", "s_resp_poa", 0), ("pinfl", "s_resp_pinfl", 1)):
        put(rs_, k, fk, dg)
    for k, fk in (("dest_country", "s_dest_country"), ("P61T1", "s_p61"), ("P62T1", "s_p62")):
        put(decl, k, fk, True)
    if "s_container" in form:
        nc = "1" if g("s_container") == "1" else "0"
        if nc != str(decl.get("container") or "0"):
            decl["container_manual"] = True                 # qo'lda tanlangan — qoidalar qayta o'zgartirmaydi
        decl["container"] = nc
    put(dl, "code", "s_code", True)
    put(dl, "P241T1", "s_p241", True)
    put(tp, "border_mode", "s_bmode", True)
    put(tp, "inland_mode", "s_imode", True)
    if "s_idn" in form:                                    # C grafa: IDN — 5 guruh raqam
        v = re.sub(r"[^\d]+", " ", g("s_idn")).strip()
        if not v:
            decl["payment_doc"] = None
        else:
            from .rules2773 import IDN_RE
            m = IDN_RE.match(v)
            if not m:
                raise ValueError("IDN 5 guruh raqam bo'lishi kerak («203556638 312916348 26 02 00001») / "
                                 "IDN — 5 групп цифр")
            decl["payment_doc"] = {"bank_inn": m.group(1), "payer_inn": m.group(2), "P97T1": m.group(3),
                                   "P98T1": m.group(4), "number": m.group(5)}
    if g("s_prev_crossed") and not g("s_prev_no"):         # C grafa kirish sanasi (tranzitsiz) — P104T1
        blk("payment_doc")["date"] = g("s_prev_crossed")
    docs_text = form.get("s_docs")
    if docs_text is not None and docs_text.strip():
        old = {(d.get("code"), d.get("number")): d for d in decl.get("documents") or []}
        docs = []
        for line in docs_text.splitlines():
            parts = [x.strip() for x in line.split("|")]
            if not parts or not parts[0]:
                continue
            code, number = parts[0], (parts[1] if len(parts) > 1 else "") or None
            d = dict(old.get((code, number)) or {})
            d.update(code=code, number=number, date=(parts[2] if len(parts) > 2 else "") or None)
            if len(parts) > 3:
                d["note"] = parts[3] or None
            docs.append(d)
        decl["documents"] = docs


def to_num(s):
    s = re.sub(r"\s", "", s or "").replace(",", ".")
    return float(s) if s else None


@app.post("/decl/{jid}/build")
async def decl_build(request: Request, jid: int):
    u = user(request)
    j = own_job(u, jid, "decl")
    form = await request.form()
    try:
        decl = json.loads(form.get("decl_text") or "{}")
        if not isinstance(decl, dict) or not isinstance(decl.get("items", []), list):
            raise ValueError("deklaratsiya matni buzilgan")
        for k in ("number", "date"):
            if form.get(k):
                decl[k] = form.get(k).strip()
        if form.get("number"):
            nd_ = re.sub(r"\D", "", form.get("number"))
            if not nd_ or len(nd_) > 6:
                raise ValueError("YBD raqami 6 xonali son bo'lishi kerak / номер ГТД — 6 цифр")
            decl["number"] = nd_.zfill(6)
        if str(form.get("post") or "").strip():
            decl["post"] = re.sub(r"\D", "", form.get("post"))[:5] or decl.get("post")
        if "decl_contract" in form:                          # 54-grafa: broker bilan shartnoma
            if not isinstance(decl.get("declarant"), dict):
                decl["declarant"] = {}
            decl["declarant"]["contract"] = str(form.get("decl_contract") or "").strip()[:60] or None
        old_rate = decl.get("rate")
        for k in ("rate", "rate_usd", "rate_eur"):
            if form.get(k):
                decl[k] = to_num(form.get(k))
        if form.get("edit_src"):
            apply_sources(decl, form)
        if form.get("s_p53"):
            decl.setdefault("delivery", {})["P53T1"] = form.get("s_p53").strip()
        cur = str(decl.get("currency") or "")
        rate_cur = decl.get("_rate_cur") or ("840" if old_rate and old_rate == decl.get("rate_usd") else cur)
        user_changed = decl.get("rate") != old_rate
        if cur and decl.get("decl_kind") != "ПНД" and cur != rate_cur and not user_changed:
            decl["rate"] = {"840": decl.get("rate_usd"), "978": decl.get("rate_eur")}.get(cur) or rate_for(cur, decl.get("date"))
            if not decl["rate"]:
                raise ValueError(f"{cur} valyutasi kursi topilmadi — «Kurs» maydoniga qo'lda kiriting / "
                                 f"Курс валюты {cur} не найден — введите его в поле «Курс»")
        if cur:
            decl["_rate_cur"] = cur
        for tc in decl.get("transport_costs") or []:      # boshqa valyutadagi xarajatlar uchun kurs
            tcur = str((tc or {}).get("currency") or "") if isinstance(tc, dict) else ""
            if tcur and tcur not in (cur, "840", "978", "860") and not (decl.get("rates") or {}).get(tcur):
                r = rate_for(tcur, decl.get("date"))
                if r:
                    decl.setdefault("rates", {})[tcur] = r
        items = decl.get("items") or []
        n0 = len(items)
        for i in range(n0, n0 + 30):                      # foydalanuvchi qo'shgan yangi tovarlar
            if str(form.get(f"it{i}_description") or "").strip() or str(form.get(f"it{i}_hs") or "").strip():
                base = {k: v for k, v in (items[-1] if items else {}).items()
                        if k in ("origin", "brand", "qty_unit", "P16T2", "P17T2", "P30T2", "pkg_type", "vat_rate", "currency")}
                items.append(dict(base, no=len(items) + 1))
        decl["items"] = items
        for i, it in enumerate(items):
            for f in ("hs", "description", "mxik"):
                v = form.get(f"it{i}_{f}")
                if v is not None:
                    it[f] = v.strip() or None
            for f in ("duty_rate", "gross", "net", "invoice_value"):
                v = form.get(f"it{i}_{f}")
                if v not in (None, ""):
                    it[f] = to_num(v)
        dels = {i for i in range(len(items)) if form.get(f"it{i}_del")}
        if dels:
            if len(dels) >= len(items):
                raise ValueError("Kamida bitta tovar qolishi kerak / Должен остаться хотя бы один товар")
            decl["items"] = [it for i, it in enumerate(items) if i not in dels]
            for c_ in decl.get("transport_costs") or []:      # o'chirilgan tovar xarajatlari ham olib tashlanadi
                if isinstance(c_, dict) and isinstance(c_.get("item"), int) and c_["item"] - 1 in dels:
                    c_["_drop"] = True
            old_no = {id(it): it.get("no") for it in decl["items"]}
            remap = {}
            for k, it in enumerate(decl["items"]):
                remap[old_no[id(it)]] = k + 1
                it["no"] = k + 1
            decl["transport_costs"] = [dict(c_, item=remap.get(c_.get("item"), c_.get("item")))
                                       for c_ in decl.get("transport_costs") or [] if isinstance(c_, dict) and not c_.get("_drop")]
            decl.pop("_mxik_auto", None)
    except (ValueError, TypeError, AttributeError, json.JSONDecodeError) as e:
        flash(request, f"Ma'lumotda xato: {e}", "err")
        return RedirectResponse(f"/decl/{jid}", 303)
    if j["company_id"] and (not decl.get("post") or not (decl.get("declarant") or {}).get("contract")):
        try:                                                # post / 54-grafa shartnomasi yo'q — kompaniyadan
            from .ais_web import company_req, broker_contract_text
            cc = db.q("SELECT * FROM companies WHERE id=?", (j["company_id"],), one=True)
            if cc and not decl.get("post"):
                decl["post"] = (company_req(cc)[0] or {}).get("post") or None
            bct = broker_contract_text(cc) if cc else None
            if bct and isinstance(decl.get("declarant", {}), dict) and not (decl.get("declarant") or {}).get("contract"):
                decl.setdefault("declarant", {})["contract"] = bct
        except Exception:
            pass
    try:                                                    # rejim amaliyoti (ИМ 74: 9/50-grafa, 301, DTS; transport, konteyner)
        from .aisdb import regime_rules, strip_closed
        rr = regime_rules(strip_closed(decl))
        if rr:                                              # tekshiruv sahifasidagi ogohlantirishlarga qo'shiladi
            ao = db.jload(j["ai_json"], {})
            have = {w.get("uz") for w in ao.get("warnings") or [] if isinstance(w, dict)}
            ao["warnings"] = (ao.get("warnings") or []) + [n_ for n_ in rr if n_["uz"] not in have]
            db.ex("UPDATE jobs SET ai_json=? WHERE id=?", (json.dumps(ao, ensure_ascii=False), jid))
    except Exception:
        pass
    db.ex("UPDATE jobs SET decl_json=? WHERE id=?", (json.dumps(decl, ensure_ascii=False), jid))
    miss = missing_for_build(decl)
    if not form.get("confirmed"):
        if miss:
            flash(request, "Saqlandi. XML uchun yana to'ldiring: " + ", ".join(m[0] for m in miss)
                  + " / Сохранено. Для XML ещё заполните: " + ", ".join(m[1] for m in miss), "ok")
        else:
            flash(request, "Saqlandi. XML olish uchun «Tekshirdim» belgisini qo'ying.", "ok")
        return RedirectResponse(f"/decl/{jid}", 303)
    if miss:
        flash(request, "XML yasash uchun to'ldiring: " + ", ".join(m[0] for m in miss) + " / Для создания XML заполните: "
              + ", ".join(m[1] for m in miss), "err")
        return RedirectResponse(f"/decl/{jid}", 303)
    try:
        xml, calc, msgs, pay = build_all(decl)
    except Exception as e:
        if isinstance(e, ValueError):
            msg = str(e)
        else:                                   # kutilmagan xato — jurnalga yoziladi, mijozga tushunarli xabar
            import traceback
            try:
                with open(os.path.join(db.DATA, "errors.log"), "a", encoding="utf-8") as f:
                    f.write(f"\n=== {datetime.now():%Y-%m-%d %H:%M:%S} XML build job {jid} user {u['login']}\n")
                    f.write("".join(traceback.format_exception(type(e), e, e.__traceback__)))
            except Exception:
                pass
            msg = (f"ma'lumot shaklida kutilmagan holat — administratorga yozildi, «Yordam markazi» orqali xabar bering "
                   f"(kod {type(e).__name__}) / в данных неожиданная структура — записано для администратора, "
                   f"сообщите через «Центр помощи» (код {type(e).__name__})")
        flash(request, f"XML yasalmadi: {msg}", "err")
        return RedirectResponse(f"/decl/{jid}", 303)
    d = decl["date"]
    blank = decl.get("blank") if decl.get("decl_kind") == "ПНД" and decl.get("blank") else "ED"
    fname = f"GTD_{decl.get('procedure') or '40'}_{blank}_{d[8:10]}_{d[5:7]}_{d[0:4]}_{decl['number']}.xml"
    folder = os.path.join(db.OUTPUTS, f"u{u['id']}")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"j{jid}_{fname}")
    open(path, "w", encoding="utf-8", newline="").write(xml)
    result = {"fname": fname, "msgs": msgs, "pay": pay}
    try:
        from .growth import after_build
        result = after_build(u, j, decl, result)
    except Exception:
        pass
    db.ex("UPDATE jobs SET status='tayyor', xml_path=?, result_json=? WHERE id=?",
          (path, json.dumps(result, ensure_ascii=False, default=str), jid))
    # reestr
    db.ex("DELETE FROM reestr WHERE job_id=?", (jid,))
    rate, usd = D(str(calc["rate"])), D(str(calc.get("rate_usd") or calc["rate"]))
    for it in calc["items"]:
        qty = it.get("qty") or it.get("net") or 1
        price = D(str(it["_cv_cur"])) / D(str(qty))
        db.ex("""INSERT INTO reestr(job_id,hs,regime,descr,price_cur,cur,price_usd,unit,disp,origin,post,date,number,
                 item_no,method,mxik,ais_status,ais_reg,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (jid, it.get("hs"), f"{calc.get('regime', 'ИМ')}{calc.get('procedure', '40')}", it.get("description"),
               float(round(price, 3)), calc.get("currency"), float(round(price * rate / usd, 3)),
               it.get("qty_unit") or "кг", calc.get("dispatch_country"), it.get("origin"), calc.get("post"),
               calc.get("date"), calc.get("number"), it.get("no"), calc.get("cv_method") or "1", it.get("mxik"),
               j["ais_status"], j["ais_reg"], db.now()))
    flash(request, "XML tayyor")
    return RedirectResponse(f"/decl/{jid}", 303)


def L_(uz, ru):
    return {"uz": uz, "ru": ru}


def wait_page(request, u, j, back, title, need_key="result_json"):
    """Ish fonda bajarilayotgan bo'lsa (yoki xato bilan tugagan bo'lsa) — kutish sahifasi; aks holda None."""
    from . import bg
    j = bg.stale_check(j)
    if j["status"] == "jarayonda" or (j["status"] == "xato" and not j[need_key]):
        return render(request, "wait.html", u, j=j, back=back, title_sub=title)
    return None


@app.get("/job/{jid}/status")
def job_status(request: Request, jid: int):
    u = user(request)
    j = db.q("SELECT id, status, created FROM jobs WHERE id=? AND user_id=?", (jid, u["id"]), one=True)
    if not j:
        return JSONResponse({"status": None}, status_code=404)
    from . import bg
    j = bg.stale_check(db.q("SELECT * FROM jobs WHERE id=?", (jid,), one=True))
    return JSONResponse({"status": j["status"], "queue": bg.queue_len()})


@app.post("/job/{jid}/delete")
@app.post("/decl/{jid}/delete")
async def job_delete(request: Request, jid: int):
    """Ishni (deklaratsiya, tekshiruv, TN VED, tranzit) ro'yxatdan olib tashlash. Oylik hisobdan chiqmaydi."""
    u = user(request)
    j = db.q("SELECT * FROM jobs WHERE id=? AND user_id=? AND status!='ochirilgan'", (jid, u["id"]), one=True)
    if j:
        db.ex("UPDATE jobs SET status='ochirilgan' WHERE id=?", (j["id"],))
        db.audit(u, "ishni o'chirdi", f"{j['module']} #{jid}", u["id"])
        flash(request, "O'chirildi")
    form = await request.form()
    nxt = str(form.get("next") or "/kabinet")
    if nxt == "/":
        nxt = "/kabinet"
    return RedirectResponse(nxt if nxt.startswith("/") and not nxt.startswith("//") else "/kabinet", 303)


@app.get("/decl/{jid}/f/{i}")
def decl_file(request: Request, jid: int, i: int):
    """Tekshiruv sahifasidagi manba hujjat paneli uchun: yuklangan faylni brauzerda ochish."""
    u = user(request)
    j = own_job(u, jid, "decl")
    fl = db.jload(j["files_json"], [])
    if not (0 <= i < len(fl)):
        return PlainTextResponse("not found", status_code=404)
    p = os.path.realpath(fl[i]["path"])
    if not p.startswith(os.path.realpath(db.UPLOADS)) or not os.path.isfile(p):
        return PlainTextResponse("not found", status_code=404)
    import mimetypes
    mt = mimetypes.guess_type(fl[i]["name"])[0] or "application/octet-stream"
    inline = mt == "application/pdf" or mt.startswith("image/")
    from urllib.parse import quote
    return FileResponse(p, media_type=mt, headers={"Content-Disposition": ("inline" if inline else "attachment")
                                                   + "; filename*=UTF-8''" + quote(fl[i]["name"]),
                                                   "X-Content-Type-Options": "nosniff"})


@app.get("/decl/{jid}/xml")
def decl_xml(request: Request, jid: int):
    u = user(request)
    j = own_job(u, jid, "decl")
    if not j["xml_path"] or not os.path.exists(j["xml_path"]):
        return RedirectResponse(f"/decl/{jid}", 303)
    name = db.jload(j["result_json"], {}).get("fname", "GTD.xml")
    return FileResponse(j["xml_path"], filename=name, media_type="application/xml")


@app.post("/job/{jid}/ais")
def job_ais(request: Request, jid: int, status: str = Form(...), ais_reg: str = Form(""), ais_date: str = Form("")):
    u = user(request)
    j = db.q("SELECT * FROM jobs WHERE id=? AND user_id=?", (jid, u["id"]), one=True)
    if j and status in ("qabul", "qaytdi", ""):
        reg = re.sub(r"[^0-9A-Za-z/.\-]", "", ais_reg)[:40] or None
        dt = ais_date if re.fullmatch(r"\d{4}-\d{2}-\d{2}", ais_date or "") else None
        if status != "qabul":
            reg = dt = None
        db.ex("UPDATE jobs SET ais_status=?, ais_reg=?, ais_date=? WHERE id=?", (status or None, reg, dt, jid))
        db.ex("UPDATE reestr SET ais_status=?, ais_reg=? WHERE job_id=?", (status or None, reg, jid))
    ref = request.headers.get("referer") or ""
    back = "/" + ref.split("://", 1)[-1].split("/", 1)[1] if "://" in ref and "/" in ref.split("://", 1)[-1] else "/"
    return RedirectResponse(back if back.startswith("/") and not back.startswith("//") else "/", 303)


# ------------------------------------------------------------------ tekshiruv
@app.get("/check/new", response_class=HTMLResponse)
def check_new(request: Request):
    u = user(request)
    comps = db.q("SELECT * FROM companies WHERE user_id=? ORDER BY name", (u["id"],))
    return render(request, "check_new.html", u, comps=comps)


@app.post("/check/new")
async def check_create(request: Request, company_id: int = Form(0), files: list[UploadFile] = File(...)):
    u = user(request)
    if not check_limit(request, u):
        return RedirectResponse("/check/new", 303)
    cdocs = []
    if company_id:
        own_company(u, company_id)
        cdocs = db.q("SELECT * FROM company_docs WHERE company_id=?", (company_id,))
    jid = db.ex("INSERT INTO jobs(user_id,company_id,module,status,created) VALUES(?,?,?,?,?)",
                (u["id"], company_id or None, "check", "jarayonda", db.now()))
    try:
        saved = await save_uploads(files, os.path.join(db.UPLOADS, f"u{u['id']}", f"j{jid}"))
        if not saved:
            raise ValueError("Hujjat yuklanmadi")
    except ValueError as e:
        db.ex("UPDATE jobs SET status='xato', error=? WHERE id=?", (str(e), jid))
        flash(request, f"Xato: {e}", "err")
        return RedirectResponse("/check/new", 303)

    def work():
        out = ai.check(cdocs, saved, u["id"], jid)
        db.ex("UPDATE jobs SET status='tayyor', files_json=?, result_json=? WHERE id=?",
              (json.dumps(saved, ensure_ascii=False), json.dumps(out, ensure_ascii=False), jid))
    from . import bg
    bg.start(jid, work, user_errors=(ai.AIError, ValueError))
    return RedirectResponse(f"/check/{jid}", 303)


@app.get("/check/{jid}", response_class=HTMLResponse)
def check_view(request: Request, jid: int):
    u = user(request)
    j = own_job(u, jid, "check")
    w = wait_page(request, u, j, "/check/new", L_("Hujjatlarni tekshirish", "Проверка документов"))
    if w:
        return w
    rep = db.jload(j["result_json"], {})
    docs = rep.get("docs") or sorted({k for m in rep.get("matches", []) for k in (m.get("values") or {})})
    return render(request, "check_report.html", u, j=j, rep=rep, docs=docs, files=db.jload(j["files_json"], []))


# ------------------------------------------------------------------ admin
@app.get("/admin", response_class=HTMLResponse)
def admin(request: Request):
    u = user(request, admin=True)
    m = datetime.now().strftime("%Y-%m")
    users = db.q("""SELECT us.*,
        (SELECT COUNT(*) FROM jobs j WHERE j.user_id=us.id AND j.created LIKE ? AND j.status!='xato') jobs_m,
        (SELECT COALESCE(SUM(cost_usd),0) FROM usage x WHERE x.user_id=us.id AND x.created LIKE ?) cost_m
        FROM users us ORDER BY us.id""", (m + "%", m + "%"))
    tot = db.q("SELECT COALESCE(SUM(cost_usd),0) s, COALESCE(SUM(in_tok),0) i, COALESCE(SUM(out_tok),0) o FROM usage WHERE created LIKE ?", (m + "%",), one=True)
    by_model = db.q("SELECT model, COUNT(*) n, SUM(cost_usd) s FROM usage WHERE created LIKE ? GROUP BY model", (m + "%",))
    by_mod = db.q("""SELECT j.module, COUNT(DISTINCT j.id) n, COALESCE(SUM(x.cost_usd),0) s FROM jobs j
                     LEFT JOIN usage x ON x.job_id=j.id WHERE j.created LIKE ? AND j.status!='xato' GROUP BY j.module""", (m + "%",))
    nre = db.q("SELECT COUNT(*) n FROM reestr", one=True)["n"]
    pending_pay = db.q("SELECT COUNT(*) n FROM payments WHERE status='kutilmoqda'", one=True)["n"]
    return render(request, "admin.html", u, users=users, tot=tot, by_model=by_model, by_mod=by_mod, nre=nre, pending_pay=pending_pay)


@app.post("/admin/users/new")
def admin_user_new(request: Request, login: str = Form(...), name: str = Form(""), password: str = Form(...),
                   plan: str = Form("Bepul"), monthly_limit: int = Form(5), daily_limit: int = Form(3), phone: str = Form("")):
    user(request, admin=True)
    from .phone import norm_phone
    ph = norm_phone(phone) if phone.strip() else None
    if db.q("SELECT id FROM users WHERE login=? COLLATE NOCASE", (login.strip(),), one=True):
        flash(request, "Bunday login bor", "err")
    elif len(password) < 8:
        flash(request, "Parol kamida 8 belgi bo'lsin", "err")
    elif phone.strip() and not ph:
        flash(request, "Telefon raqami noto'g'ri / Неверный номер телефона", "err")
    elif ph and db.q("SELECT id FROM users WHERE phone=?", (ph,), one=True):
        flash(request, "Bu raqam boshqa akkauntga bog'langan", "err")
    else:
        db.ex("INSERT INTO users(login,name,pass_hash,role,plan,monthly_limit,daily_limit,created,phone,phone_verified) "
              "VALUES(?,?,?,?,?,?,?,?,?,?)",
              (login.strip(), name.strip(), db.hash_pw(password), "user", plan, monthly_limit, daily_limit, db.now(), ph, 1 if ph else 0))
        flash(request, f"Foydalanuvchi yaratildi: {login}")
        db.audit(user(request), "foydalanuvchi yaratdi", login)
    return RedirectResponse("/admin", 303)


@app.post("/admin/users/{uid}")
def admin_user_edit(request: Request, uid: int, plan: str = Form(...), monthly_limit: int = Form(...),
                    daily_limit: int = Form(...), active: str = Form(""), password: str = Form(""),
                    plan_until: str = Form(""), phone: str = Form(None)):
    me = user(request, admin=True)
    if uid == me["id"]:
        active = "1"
    if phone is not None:
        from .phone import norm_phone
        ph = norm_phone(phone) if phone.strip() else None
        if phone.strip() and not ph:
            flash(request, "Telefon raqami noto'g'ri / Неверный номер телефона", "err")
            return RedirectResponse("/admin", 303)
        if ph and db.q("SELECT id FROM users WHERE phone=? AND id!=?", (ph, uid), one=True):
            flash(request, "Bu raqam boshqa akkauntga bog'langan", "err")
            return RedirectResponse("/admin", 303)
        old = db.q("SELECT phone FROM users WHERE id=?", (uid,), one=True)
        if old and (old["phone"] or None) != ph:
            db.ex("UPDATE users SET phone=?, phone_verified=? WHERE id=?", (ph, 1 if ph else 0, uid))
    until = plan_until.strip() if re.fullmatch(r"\d{4}-\d{2}-\d{2}", plan_until.strip()) else None
    db.ex("UPDATE users SET plan=?, monthly_limit=?, daily_limit=?, active=?, plan_until=? WHERE id=?",
          (plan, monthly_limit, daily_limit, 1 if active else 0, until, uid))
    if password:
        if len(password) < 8:
            flash(request, "Parol kamida 8 belgi bo'lsin", "err")
            return RedirectResponse("/admin", 303)
        db.ex("UPDATE users SET pass_hash=? WHERE id=?", (db.hash_pw(password), uid))
    db.audit(me, "foydalanuvchini o'zgartirdi", f"#{uid}", uid, f"{plan}, {monthly_limit}/{daily_limit}, {until or 'muddatsiz'}, faol={1 if active else 0}" + (", parol" if password else ""))
    flash(request, "Saqlandi")
    return RedirectResponse("/admin", 303)


@app.get("/admin/reestr", response_class=HTMLResponse)
def admin_reestr(request: Request, hs: str = "", descr: str = "", origin: str = "", post: str = "",
                 d1: str = "", d2: str = "", pmin: str = "", pmax: str = "", ais: str = ""):
    u = user(request, admin=True)
    sql, args = "SELECT * FROM reestr WHERE 1=1", []
    if hs:
        sql += " AND hs LIKE ?"; args.append(hs.replace(" ", "") + "%")
    if descr:
        sql += " AND descr LIKE ?"; args.append(f"%{descr}%")
    if origin:
        sql += " AND origin=?"; args.append(origin)
    if post:
        sql += " AND post=?"; args.append(post)
    if d1:
        sql += " AND date>=?"; args.append(d1)
    if d2:
        sql += " AND date<=?"; args.append(d2)
    if pmin:
        sql += " AND price_usd>=?"; args.append(to_num(pmin))
    if pmax:
        sql += " AND price_usd<=?"; args.append(to_num(pmax))
    if ais:
        sql += " AND COALESCE(ais_status,'')=?"; args.append("" if ais == "-" else ais)
    rows = db.q(sql + " ORDER BY date DESC, id DESC LIMIT 1000", args)
    prices = [r["price_usd"] for r in rows if r["price_usd"] is not None]
    stat = {"n": len(rows), "avg": sum(prices) / len(prices) if prices else None,
            "min": min(prices) if prices else None, "max": max(prices) if prices else None}
    return render(request, "admin_reestr.html", u, rows=rows, stat=stat, f=request.query_params)


@app.get("/admin/settings", response_class=HTMLResponse)
def admin_settings(request: Request):
    u = user(request, admin=True)
    key = db.get_setting("api_key") or ""
    from . import bg as _bg
    return render(request, "admin_settings.html", u, has_key=bool(key), key_tail=key[-4:] if key else "",
                  ai_parallel=_bg.limit(), ai_running=_bg.running(), ai_queue=_bg.queue_len(),
                  model_main=ai.models()[0], model_strong=ai.models()[1], min_conf=ai.models()[2],
                  prices=json.dumps(json.loads(db.get_setting("prices") or "null") or ai.DEFAULT_PRICES, indent=1),
                  tg={"token": bool(db.get_setting("tg_token")), "chat": db.get_setting("tg_chat"),
                      "chat_name": db.get_setting("tg_chat_name") or "", "backup": db.get_setting("tg_backup") == "1",
                      "last": db.get_setting("tg_backup_last") or "",
                      "ev": {k: db.get_setting(f"tg_ev_{k}", "1") == "1" for k in ("ticket", "pay", "limit", "security", "plan")}},
                  gw=_gw_stats(),
                  sq={"key": bool(db.get_setting("soliq_key")), "url": db.get_setting("soliq_url") or ""})


@app.post("/admin/settings")
def admin_settings_save(request: Request, api_key: str = Form(""), model_main: str = Form(...),
                        model_strong: str = Form(...), min_conf: str = Form("0.8"), prices: str = Form(""),
                        ai_parallel: str = Form("")):
    user(request, admin=True)
    if ai_parallel.strip().isdigit():
        db.set_setting("ai_parallel", str(max(1, min(50, int(ai_parallel)))))
    if api_key.strip():
        db.set_setting("api_key", api_key.strip())
    db.set_setting("model_main", model_main.strip())
    db.set_setting("model_strong", model_strong.strip())
    db.set_setting("min_confidence", str(to_num(min_conf) or 0.8))
    try:
        if prices.strip():
            db.set_setting("prices", json.dumps(json.loads(prices)))
    except json.JSONDecodeError:
        flash(request, "Narxlar JSON formatida emas", "err")
        return RedirectResponse("/admin/settings", 303)
    db.audit(user(request), "sozlamalarni o'zgartirdi", "API kalit" if api_key.strip() else "modellar")
    flash(request, "Sozlamalar saqlandi")
    return RedirectResponse("/admin/settings", 303)


from . import more  # noqa: E402,F401  (2-bosqich marshrutlari)
from . import extra  # noqa: E402,F401  (3-bosqich: 2FA, Telegram, obuna)
from . import phone  # noqa: E402,F401  (Telegram Gateway: ro'yxatdan o'tish, telefon tasdiqlash)
from . import soliq  # noqa: E402,F401  (Soliq qo'mitasi: STIR bo'yicha korxona ma'lumoti)
from . import ais_web  # noqa: E402,F401  (AIS Deklarant bazasi: STIR bo'yicha kompaniya, namunasiz shablon)
from . import growth  # noqa: E402,F401  (video, demo, tovarlar bazasi, kiruvchi hujjatlar, paketlar, ochiq sahifalar, firma, taklif)
from . import legal  # noqa: E402,F401  (ommaviy oferta, maxfiylik siyosati, qabul qilish)
from . import cfstats  # noqa: E402,F401  (Cloudflare: saytga kirganlar statistikasi)
