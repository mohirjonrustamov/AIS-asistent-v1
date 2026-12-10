/* tilni sahifa skriptlaridan OLDIN o'rnatamiz — inline skriptlar to'g'ri tilni ko'rsin */
try { var _l0 = localStorage.getItem('lang'); if (_l0) document.documentElement.lang = _l0 === 'ru' ? 'ru' : 'uz'; } catch (e) {}
/* «o'zbekcha / по-русски» ko'rinishidagi xabardan joriy tildagi qismini oladi */
window.bi = function (s) {
  s = String(s || ''); var i = s.indexOf(' / ');
  if (i < 0) return s;
  return document.documentElement.lang === 'ru' ? s.slice(i + 3) : s.slice(0, i);
};
// UZ/RU: sahifa qayta yuklanmasdan bir zumda almashadi. Asl matn — o'zbekcha (HTML ichida).
const RU = {
  "nav.home": "Главная", "nav.companies": "Компании", "nav.modules": "Модули", "nav.check": "Проверка",
  "nav.decl": "Декларация XML", "nav.admin": "Админ", "nav.reestr": "Реестр", "nav.settings": "Настройки", "nav.ais": "База АИС", "decl.noteph": "например: груз пришёл двумя машинами",
  "nav.users": "Пользователи и расходы", "nav.logout": "Выход", "nav.client": "← Вид клиента",
  "plan.left": "использовано в этом месяце",
  "home.title": "Главная", "home.hello": "Добро пожаловать", "home.new": "Новая декларация", "home.check": "Проверить документы",
  "home.recent": "Последние работы", "home.empty": "Пока ничего нет. Начните с создания компании.",
  "c.no": "№ ГТД", "c.company": "Компания", "c.module": "Модуль", "c.date": "Дата", "c.state": "Статус", "c.ais": "АИС",
  "st.tayyor": "Готово", "st.tekshirish": "На проверке", "st.xato": "Ошибка", "st.jarayonda": "В процессе",
  "ais.qabul": "Принята", "ais.qaytdi": "Возврат", "ais.none": "—",
  "comp.title": "Компании", "comp.new": "Новая компания", "comp.name": "Название", "comp.inn": "ИНН",
  "comp.xml": "Прошлая XML этой компании (шаблон)", "comp.create": "Создать", "comp.decls": "деклараций",
  "comp.notemplate": "нет шаблона",
  "cell.title": "Карточка компании", "cell.tmpl": "Шаблон", "cell.tmpl_hint": "Реквизиты, банк, ответственное лицо и правила берутся из последней принятой XML этой компании.",
  "cell.tmpl_up": "Загрузить XML-шаблон", "cell.tmpl_edit": "Редактировать шаблон (JSON)", "cell.save": "Сохранить",
  "cell.docs": "Долгосрочные документы", "cell.docs_hint": "Контракты, спецификации, сертификаты — загружаются один раз и используются в каждой декларации.",
  "cell.kind": "Тип", "cell.doctitle": "Название", "cell.upload": "Загрузить", "cell.del": "Удалить",
  "cell.history": "История деклараций", "cell.req": "Реквизиты из шаблона", "cell.notes": "Заметки",
  "k.contract": "Контракт", "k.spec": "Спецификация", "k.cert": "Сертификат", "k.poa": "Доверенность", "k.other": "Другое",
  "decl.title": "Новая декларация", "decl.company": "Компания", "decl.number": "№ ГТД", "decl.date": "Дата",
  "decl.usd": "Курс USD (АИС)", "decl.eur": "Курс EUR (АИС)", "decl.other": "Курс другой валюты",
  "decl.files": "Документы груза: INV, PL, CMR, транзит (PDF, фото, Excel)", "decl.note": "Комментарий для ИИ (необязательно)",
  "decl.go": "Подготовить", "decl.wait": "ИИ читает документы… обычно 20–60 секунд",
  "decl.needtmpl": "Сначала загрузите XML-шаблон в карточку компании.",
  "c44.ph": "301, 220, контракт, инвойс…", "bank.ph": "название, МФО или ИНН банка", "qonun.ph": "например: таможенная стоимость, временное хранение, графа 44", "msg.XATO": "ОШИБКА", "msg.DIQQAT": "ВНИМАНИЕ", "msg.grafa": "графа", "msg.none": "Ошибок нет",
  "rev.title": "Проверка декларации", "rev.main": "Основные данные", "rev.items": "Товары", "rev.src": "Источники значений",
  "rev.warn": "Требует внимания", "rev.files": "Загруженные документы", "rev.json": "Полные данные (для опытных)",
  "rev.ok": "Я проверил все графы, данные верны", "rev.save": "Сохранить", "rev.build": "Создать XML",
  "rev.pay": "Расчёт платежей", "rev.now": "К оплате сейчас", "rev.later": "Отсрочено (ОП)", "rev.dl": "Скачать XML",
  "rev.msgs": "Проверка генератора", "rev.ais": "Результат в АИС", "rev.model": "Модель",
  "chk.title": "Проверка документов", "chk.company": "Компания (необязательно — подключит её контракты)",
  "chk.files": "Все документы груза", "chk.go": "Проверить", "chk.match": "Таблица сравнения",
  "chk.mis": "Расхождения", "chk.miss": "Не хватает", "chk.sum": "Итог", "chk.none": "без компании",
  "adm.title": "Админ-панель", "adm.users": "Пользователи", "adm.cost": "Расход API за месяц", "adm.newuser": "Новый пользователь",
  "adm.login": "Логин", "adm.name": "Имя", "adm.pw": "Пароль", "adm.plan": "Тариф", "adm.ml": "Лимит/мес", "adm.dl": "Лимит/день",
  "adm.active": "Активен", "adm.jobs": "Работ в месяц", "adm.save": "Сохранить", "adm.create": "Создать",
  "adm.bymodel": "По моделям", "adm.bymod": "По модулям", "adm.newpw": "Новый пароль",
  "re.title": "Реестр таможенной стоимости", "re.hint": "Только для администратора · без названий фирм",
  "re.search": "Искать", "re.found": "Найдено", "re.avg": "Средняя цена $", "re.range": "Мин – макс",
  "set.title": "Настройки", "set.key": "Ключ Anthropic API", "set.main": "Основная модель", "set.strong": "Модель для сложных случаев",
  "set.conf": "Порог уверенности", "set.prices": "Цены моделей ($ за 1 млн токенов: вход, выход)", "set.save": "Сохранить",
  "login.title": "Вход", "login.btn": "Войти", "setup.title": "Первый запуск: создайте администратора", "setup.btn": "Создать",
  "r.cons": "Получатель (8)", "r.fin": "Финансовый ответственный (9)", "r.broker": "Брокер (14)", "r.resp": "Ответственное лицо (54)",
  "r.decl": "Декларант", "r.post": "Пост / место досмотра", "r.rules": "Правила", "r.cont": "контейнер", "r.vat": "НДС ОП (отсрочка)",
  "f.exp": "2 · Отправитель", "f.cty": "11 / 15 · Страны", "f.del": "20 · Условия поставки", "f.tr": "18 / 21 · Транспорт",
  "f.cur": "22 · Валюта", "f.bp": "29 · Пограничный пост", "f.prev": "40 · Предшествующий документ", "f.inv": "Инвойс", "f.ctr": "Контракт",
  "f.docs": "44 · Документы", "f.desc": "31 · Описание", "f.hs": "33 · Код", "f.gross": "Брутто", "f.net": "Нетто", "f.val": "Стоимость", "f.duty": "Пошлина %",
  "f.manual": "После импорта в АИС вручную: графы 18/21 «Вид транспорта» → 30 АВТО; детализация графы 31; в графе 40 отметка «Транзитная декларация».",
  "rev.editsrc": "Разрешить изменение", "rev.conf": "уверенность", "f.trade": "торг.", "f.disp": "отправл.", "f.crossed": "граница",
  "f.docshint": "В каждой строке: код | номер | дата | примечание",
  "nav.tnved": "Код ТН ВЭД", "nav.tranzit": "Транзит Excel", "nav.help": "Центр помощи", "nav.plans": "Тариф и подписка",
  "nav.tickets": "Обращения", "nav.audit": "Журнал", "nav.kb": "База знаний", "home.warn": "Предупреждения",
  "tn.title": "Определение кода ТН ВЭД", "tn.nokb": "База знаний ТН ВЭД ещё не загружена. Админ → База знаний.",
  "tn.desc": "Описание товара: что это, материал, назначение, размеры, состояние", "tn.ph": "например: гранулы полиэтилена высокой плотности, первичные, в мешках по 25 кг",
  "tn.files": "Фото или инвойс (необязательно; при нескольких товарах — код для каждого)", "tn.go": "Определить код",
  "tn.desc2": "Описание", "tn.q": "Уточняющие вопросы", "tn.conf": "Уверенность", "tn.ver": "есть в базе ✓", "tn.nover": "не найден в базе — проверьте",
  "tn.why": "Обоснование", "tn.rej": "Отклонённые варианты", "tn.heads": "Рассмотренные позиции",
  "tn.note": "Окончательная классификация — за Таможенным комитетом. В сложных случаях рекомендуется предварительное решение.",
  "tz.nott": "Шаблон транзита (2.xlsx) ещё не загружен. Админ → База знаний.", "tz.files": "Документы груза: INV, PL, CMR (PDF, фото, Excel)",
  "tz.rules": "Одинаковые наименования не объединяются · названия как в документе, без перевода", "tz.go": "Подготовить Excel",
  "tz.sheet": "Лист «Информация о товара»", "tz.dl": "Скачать Excel", "tz.hint": "Пустые строки — для дополнительных товаров. Коды: страна СП1, упаковка СП2, единица СП3, валюта СП4.",
  "hp.sub": "Есть вопрос — напишите, специалист ответит", "hp.new": "Новое обращение", "hp.subject": "Тема", "hp.job": "По какой работе",
  "hp.nojob": "общий вопрос", "hp.text": "Сообщение", "hp.file": "Файл или скриншот",
  "hp.grant": "Разрешаю специалисту просматривать документы выбранной работы 24 часа. Каждый просмотр записывается в журнал.",
  "hp.send": "Отправить", "hp.mine": "Мои обращения", "hp.none": "Обращений пока нет.", "hp.reply": "Напишите ответ…",
  "hp.internal": "Внутренняя заметка (клиент не видит)", "hp.internal2": "Внутренняя заметка", "hp.access": "Доступ к документам",
  "hp.granted": "Доступ разрешён", "hp.nogrant": "Доступ не разрешён", "hp.view": "Просмотреть документы", "hp.revoke": "Отозвать доступ",
  "hp.give": "Разрешить на 24 часа", "hp.nojob2": "Обращение не привязано к работе",
  "ts.yangi": "новое", "ts.jarayonda": "в работе", "ts.javob_berildi": "есть ответ", "ts.yopilgan": "закрыто",
  "pl.sub": "Отдельная подписка для каждого декларанта · ежемесячно", "pl.note": "Цены и лимиты ориентировочные — будут определены после расчёта расходов API.",
  "pl.cur": "Текущий тариф", "pl.contact": "Связаться", "aj.note": "Этот просмотр записан в журнал клиента. Используйте документы только для решения обращения.",
  "au.sub": "Нельзя удалить · клиенты видят записи о своих данных",
  "cell.until": "до", "cell.num": "Номер", "cell.amount": "Сумма (контракт)", "cell.cur": "Валюта", "cell.valid": "Срок действия",
  "pm.card": "Карта (Uzcard/Humo)", "pm.bank": "Банковский перевод (договор)", "pl.noteph": "Номер чека / комментарий", "nav.billing": "Оплаты и тарифы", "nav.account": "Безопасность",
  "nav.law": "Законодательство", "rg.search": "Поиск: 40, экспорт, склад…", "decl.newc": "＋ Новая компания…", "decl.addtmpl": "📄 Добавить XML компании без шаблона…", "o.all": "Все", "o.unk": "Неизвестно",
  "src.taxmin": "предположение", "src.tranzit": "транзит", "src.shablon": "шаблон", "src.kontrakt": "контракт", "src.sertifikat": "сертификат",
  "src.yacheyka": "карточка", "src.invoys": "инвойс", "src.qadoq": "упаковочный лист", "src.qo'lda": "вручную",
  "nav.decl_": "", "foot": "AIS asistent — независимый сервис. Не является официальным продуктом GoldSoft или Таможенного комитета."
};
(function () {
  function apply(lang) {
    document.documentElement.lang = lang === "ru" ? "ru" : "uz";
    document.querySelectorAll("[data-i18n]").forEach(function (el) {
      if (el.dataset.uz === undefined) el.dataset.uz = el.textContent;
      var k = el.dataset.i18n;
      el.textContent = lang === "ru" && RU[k] ? RU[k] : el.dataset.uz;
    });
    document.querySelectorAll("[data-i18n-ph]").forEach(function (el) {
      if (el.dataset.uzph === undefined) el.dataset.uzph = el.placeholder;
      var k = el.dataset.i18nPh;
      el.placeholder = lang === "ru" && RU[k] ? RU[k] : el.dataset.uzph;
    });
    document.querySelectorAll("[data-ru]").forEach(function (el) {
      if (el.dataset.uzt === undefined) el.dataset.uzt = el.textContent;
      el.textContent = lang === "ru" ? el.dataset.ru : el.dataset.uzt;
    });
    document.querySelectorAll("optgroup[data-ru-label]").forEach(function (el) {
      if (el.dataset.uzl === undefined) el.dataset.uzl = el.label;
      el.label = lang === "ru" ? el.dataset.ruLabel : el.dataset.uzl;
    });
    document.querySelectorAll(".lang button").forEach(function (b) { b.classList.toggle("on", b.dataset.lang === lang); });
    try { localStorage.setItem("lang", lang); } catch (e) {}
  }
  window.setLang = apply;
  var saved = "uz";
  try { saved = localStorage.getItem("lang") || "uz"; } catch (e) {}
  document.addEventListener("DOMContentLoaded", function () {
    apply(saved);
    document.querySelectorAll("form[data-wait]").forEach(function (f) {
      f.addEventListener("submit", function () { document.getElementById("loading").classList.add("on"); });
    });
  });
})();
