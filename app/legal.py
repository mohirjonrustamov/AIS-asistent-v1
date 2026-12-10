"""Ommaviy oferta va maxfiylik siyosati (o'zbek / rus). Ijrochi rekvizitlari Admin → To'lovlar va tariflar sahifasida kiritiladi.

Matnni o'zgartirsangiz VERSION ni oshiring — foydalanuvchilar keyingi kirishda yangi tahrirni qayta qabul qiladi.
"""
from fastapi import Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from . import db
from .main import app, flash, render, user, T

VERSION = "1.0"
DATE = "07.12.2026"
OP_KEYS = (("op_name", "Ijrochining nomi (MChJ / YaTT)", "Наименование исполнителя (ООО / ИП)"),
           ("op_inn", "STIR", "ИНН"),
           ("op_address", "Yuridik manzil", "Юридический адрес"),
           ("op_bank", "Bank rekvizitlari (h/r, bank, MFO)", "Банковские реквизиты (р/с, банк, МФО)"),
           ("op_phone", "Telefon", "Телефон"),
           ("op_email", "E-pochta", "E-mail"))


def op():
    o = {k: (db.get_setting(k) or "").strip() for k, _, _ in OP_KEYS}
    o["name"] = o["op_name"] or "AIS asistent (vedasistent.uz)"
    o["site"] = "vedasistent.uz"
    return o


# (uz, ru) juftliklari. {name}, {site} — ijrochi ma'lumotlari bilan almashtiriladi.
OFERTA = [
    ("umumiy", ("Umumiy qoidalar", "Общие положения"), [
        ("Mazkur hujjat {name} (keyingi o'rinlarda — «Ijrochi») tomonidan {site} sayti va unga bog'liq xizmatlar (keyingi o'rinlarda — «Servis») orqali "
         "xizmat ko'rsatish shartlarini belgilovchi ommaviy ofertadir. U O'zbekiston Respublikasi Fuqarolik kodeksining 367-moddasi va "
         "369-moddasining ikkinchi qismiga muvofiq har qanday jismoniy va yuridik shaxsga (keyingi o'rinlarda — «Foydalanuvchi») qaratilgan.",
         "Настоящий документ является публичной офертой {name} (далее — «Исполнитель»), определяющей условия оказания услуг через сайт {site} "
         "и связанные с ним сервисы (далее — «Сервис»). В соответствии со статьёй 367 и частью второй статьи 369 Гражданского кодекса "
         "Республики Узбекистан оферта адресована любому физическому и юридическому лицу (далее — «Пользователь»)."),
        ("Foydalanuvchi Servisda ro'yxatdan o'tishi, «Roziman» belgisini qo'yishi, Servisdan foydalanishi yoki xizmat uchun to'lov qilishi — "
         "ushbu Ofertaning barcha shartlarini to'liq va so'zsiz qabul qilish (aksept) hisoblanadi (Fuqarolik kodeksining 370-moddasi to'rtinchi qismi). "
         "Aksept qilingan paytdan boshlab Ijrochi va Foydalanuvchi o'rtasida shartnoma tuzilgan deb hisoblanadi.",
         "Регистрация Пользователя в Сервисе, проставление отметки «Согласен», использование Сервиса или оплата услуг означают полное и "
         "безоговорочное принятие (акцепт) всех условий настоящей Оферты (часть четвёртая статьи 370 Гражданского кодекса). С момента акцепта "
         "договор между Исполнителем и Пользователем считается заключённым."),
        ("Agar Foydalanuvchi Ofertaning biror sharti bilan rozi bo'lmasa, u Servisdan foydalanmasligi va ro'yxatdan o'tmasligi kerak.",
         "Если Пользователь не согласен с каким-либо условием Оферты, он обязан не регистрироваться и не использовать Сервис."),
        ("Foydalanuvchi o'zining 18 yoshga to'lganini, to'liq muomala layoqatiga ega ekanini, yuridik shaxs nomidan harakat qilsa — tegishli vakolatga "
         "ega ekanini tasdiqlaydi.",
         "Пользователь подтверждает, что достиг 18 лет, обладает полной дееспособностью, а действуя от имени юридического лица — имеет "
         "соответствующие полномочия."),
    ]),
    ("atamalar", ("Atamalar", "Термины"), [
        ("«Servis» — {site} veb-sayti, uning modullari (deklaratsiya tayyorlash, hujjatlarni tekshirish, TN VED kodini tanlash, tranzit, kalkulyator, "
         "qidiruv, qo'llanma va boshqalar), Telegram bot va ular orqali beriladigan natijalar.",
         "«Сервис» — веб-сайт {site}, его модули (подготовка деклараций, проверка документов, подбор кода ТН ВЭД, транзит, калькулятор, поиск, "
         "руководство и др.), Telegram-бот и результаты, предоставляемые через них."),
        ("«Natija» — Servis tomonidan avtomatik yaratilgan har qanday ma'lumot: XML fayl, grafalar qiymatlari, TN VED va MXIK kodlari, to'lovlar hisobi, "
         "tekshiruv xulosalari, ogohlantirishlar, Excel fayllar va boshqalar.",
         "«Результат» — любая информация, автоматически созданная Сервисом: XML-файл, значения граф, коды ТН ВЭД и ИКПУ, расчёт платежей, "
         "выводы проверки, предупреждения, файлы Excel и т.п."),
        ("«Amal» — Servisda bitta to'lovli operatsiya: bitta deklaratsiya tayyorlash, bitta hujjatlar tekshiruvi, bitta TN VED so'rovi yoki bitta tranzit "
         "fayli. «Tarif» — oylik amallar limiti va narxi. «Paket» — muddatsiz qo'shimcha amallar.",
         "«Действие» — одна платная операция в Сервисе: подготовка одной декларации, одна проверка документов, один запрос ТН ВЭД или один "
         "файл транзита. «Тариф» — месячный лимит действий и цена. «Пакет» — бессрочные дополнительные действия."),
        ("«Sun'iy intellekt» (AI) — Natijalarni yaratishda ishlatiladigan uchinchi tomon avtomatik modellari (jumladan Anthropic, AQSh).",
         "«Искусственный интеллект» (ИИ) — автоматические модели третьих лиц, используемые для создания Результатов (в том числе Anthropic, США)."),
    ]),
    ("predmet", ("Oferta predmeti", "Предмет оферты"), [
        ("Ijrochi Foydalanuvchiga Servisdan tanlangan Tarif yoki Paket doirasida foydalanish imkoniyatini (huquqini) beradi, Foydalanuvchi esa "
         "bu imkoniyat uchun haq to'laydi.",
         "Исполнитель предоставляет Пользователю возможность (право) пользоваться Сервисом в рамках выбранного Тарифа или Пакета, а "
         "Пользователь оплачивает эту возможность."),
        ("Servis — deklarantning ishini tezlashtiruvchi YORDAMCHI dastur. U bojxona brokeri, deklarant, bojxona organi, yurist yoki maslahatchi "
         "vazifasini bajarmaydi, bojxona rasmiylashtiruvini Foydalanuvchi nomidan amalga oshirmaydi va hech qanday hujjatni Foydalanuvchi nomidan "
         "imzolamaydi yoki bojxonaga yubormaydi.",
         "Сервис — ВСПОМОГАТЕЛЬНАЯ программа, ускоряющая работу декларанта. Он не выполняет функции таможенного брокера, декларанта, "
         "таможенного органа, юриста или консультанта, не осуществляет таможенное оформление от имени Пользователя и не подписывает и не "
         "направляет в таможню никакие документы от его имени."),
        ("Servis Bojxona qo'mitasi, «GOLD SOFT» yoki boshqa davlat yoki tijorat tashkilotining rasmiy mahsuloti emas va ular bilan bog'liq emas. "
         "AIS, ED1, E-Contract va boshqa tizimlar nomlari faqat moslikni tushuntirish uchun keltiriladi.",
         "Сервис не является официальным продуктом Таможенного комитета, «GOLD SOFT» или иной государственной либо коммерческой организации "
         "и не связан с ними. Названия АИС, ED1, E-Contract и других систем приводятся только для пояснения совместимости."),
        ("Ijrochi Servisning tarkibini, funksiyalarini, dizaynini va ishlash tartibini istalgan vaqtda o'zgartirish, to'ldirish yoki qisqartirish "
         "huquqiga ega.",
         "Исполнитель вправе в любое время изменять, дополнять или сокращать состав, функции, дизайн и порядок работы Сервиса."),
    ]),
    ("ai", ("Natijalarning xususiyati va Foydalanuvchining tekshirish majburiyati", "Характер Результатов и обязанность проверки"), [
        ("Natijalar sun'iy intellekt va avtomatik algoritmlar yordamida yaratiladi va ular TAVSIYA (qoralama) xarakterida bo'ladi. Ular xato, "
         "noaniq, to'liq bo'lmagan yoki eskirgan bo'lishi mumkin. Ijrochi Natijalarning to'g'riligini, to'liqligini, qonunchilikka mosligini va "
         "bojxona organi tomonidan qabul qilinishini KAFOLATLAMAYDI.",
         "Результаты создаются с помощью искусственного интеллекта и автоматических алгоритмов и носят характер РЕКОМЕНДАЦИИ (черновика). "
         "Они могут содержать ошибки, неточности, быть неполными или устаревшими. Исполнитель НЕ ГАРАНТИРУЕТ правильность, полноту, "
         "соответствие законодательству Результатов и их принятие таможенным органом."),
        ("Foydalanuvchi har bir Natijani (shu jumladan TN VED kodi, bojxona qiymati, to'lovlar summasi, kurs, hujjat kodlari va raqamlari, "
         "sanalar, og'irliklar, tavsif, IDN, MXIK) bojxonaga taqdim etishdan oldin asl hujjatlar va amaldagi qonunchilik bilan MUSTAQIL "
         "tekshirishi SHART.",
         "Пользователь ОБЯЗАН самостоятельно проверить каждый Результат (включая код ТН ВЭД, таможенную стоимость, суммы платежей, курс, коды "
         "и номера документов, даты, веса, описание, ИДН, ИКПУ) по оригиналам документов и действующему законодательству до представления в "
         "таможню."),
        ("Bojxona organiga taqdim etilgan deklaratsiyadagi ma'lumotlarning to'g'riligi uchun O'zbekiston Respublikasi Bojxona kodeksiga muvofiq "
         "deklarant va (yoki) bojxona brokeri javob beradi. Natijadan foydalanish, uni o'zgartirish, imzolash va bojxonaga yuborish to'g'risidagi "
         "qaror faqat Foydalanuvchi tomonidan qabul qilinadi va uning yagona javobgarligida bo'ladi.",
         "За достоверность сведений в декларации, представленной в таможенный орган, в соответствии с Таможенным кодексом Республики "
         "Узбекистан отвечают декларант и (или) таможенный брокер. Решение об использовании, изменении, подписании и направлении Результата "
         "в таможню принимает исключительно Пользователь и под свою единоличную ответственность."),
        ("Tekshiruv, ogohlantirish va «xato yo'q» kabi belgilar ham to'liq tekshiruv kafolati emas: Servis barcha xatolarni topishi shart emas.",
         "Проверки, предупреждения и отметки вида «ошибок нет» также не являются гарантией полной проверки: Сервис не обязан выявлять все ошибки."),
        ("Kalkulyator, TN VED qidiruvi, qo'llanma, video darsliklar va boshqa ochiq materiallar faqat ma'lumot uchun beriladi va rasmiy "
         "tushuntirish yoki huquqiy maslahat hisoblanmaydi.",
         "Калькулятор, поиск ТН ВЭД, руководство, видеоуроки и иные открытые материалы предоставляются только для информации и не являются "
         "официальным разъяснением или юридической консультацией."),
    ]),
    ("hisob", ("Ro'yxatdan o'tish va akkaunt", "Регистрация и аккаунт"), [
        ("Foydalanuvchi ro'yxatdan o'tishda haqiqiy ma'lumot beradi va ularni dolzarb holda saqlaydi.",
         "При регистрации Пользователь предоставляет достоверные сведения и поддерживает их в актуальном состоянии."),
        ("Login, parol, telefon va ikki bosqichli himoya kodlarini saqlash Foydalanuvchining majburiyatidir. Akkaunt orqali amalga oshirilgan barcha "
         "harakatlar Foydalanuvchi tomonidan qilingan deb hisoblanadi. Akkauntni uchinchi shaxslarga berish taqiqlanadi (Korporativ tarifdagi "
         "akkauntlar bundan mustasno).",
         "Обязанность по сохранности логина, пароля, телефона и кодов двухфакторной защиты лежит на Пользователе. Все действия, совершённые "
         "через аккаунт, считаются совершёнными Пользователем. Передача аккаунта третьим лицам запрещена (кроме аккаунтов Корпоративного тарифа)."),
        ("Ijrochi qoidabuzarlik, firibgarlik, to'lovni qaytarib olish urinishi, Servisga hujum, avtomatlashtirilgan ommaviy so'rovlar yoki ushbu "
         "Oferta buzilgan hollarda akkauntni ogohlantirmasdan to'xtatib qo'yish yoki o'chirish huquqiga ega. Bunda to'langan summa qaytarilmaydi.",
         "Исполнитель вправе без предупреждения приостановить или удалить аккаунт при нарушениях, мошенничестве, попытке оспорить платёж, "
         "атаке на Сервис, автоматизированных массовых запросах или нарушении настоящей Оферты. Уплаченные суммы при этом не возвращаются."),
    ]),
    ("narx", ("Narxlar, to'lov va qaytarish", "Цены, оплата и возврат"), [
        ("Tariflar, Paketlar va ularning narxlari Servisning «Tarif va obuna» sahifasida e'lon qilinadi. Ijrochi narxlarni bir tomonlama "
         "o'zgartirishi mumkin; yangi narxlar keyingi to'lovdan boshlab qo'llaniladi, allaqachon to'langan davr o'zgarmaydi.",
         "Тарифы, Пакеты и их цены публикуются на странице «Тариф и подписка». Исполнитель вправе в одностороннем порядке изменять цены; "
         "новые цены применяются со следующей оплаты, уже оплаченный период не меняется."),
        ("To'lov Ijrochi ko'rsatgan karta yoki hisob raqamiga o'tkazma orqali amalga oshiriladi. Foydalanuvchi to'lov chekini Servis orqali "
         "yuboradi; Tarif yoki Paket Ijrochi to'lovni tasdiqlagandan keyin yoqiladi. To'lov tizimlari va banklarning komissiyalarini Foydalanuvchi "
         "to'laydi.",
         "Оплата производится переводом на указанную Исполнителем карту или счёт. Пользователь направляет чек через Сервис; Тариф или Пакет "
         "включается после подтверждения оплаты Исполнителем. Комиссии платёжных систем и банков оплачивает Пользователь."),
        ("Oylik Tarif limiti shu oy ichida ishlatilmasa, keyingi oyga o'tmaydi. Paket amallari muddatsiz, lekin boshqa akkauntga o'tkazilmaydi.",
         "Неиспользованный месячный лимит Тарифа не переносится на следующий месяц. Действия Пакета бессрочны, но не передаются на другой аккаунт."),
        ("Amal Natija yaratish boshlangan paytda sarflangan hisoblanadi — Natija Foydalanuvchini qoniqtirmasa, unda xato bo'lsa yoki u "
         "ishlatilmasa ham. Servis texnik nosozlik sababli Natija bera olmasa (xato bilan tugasa), amal hisobga olinmaydi.",
         "Действие считается израсходованным с момента начала создания Результата — даже если Результат не устроил Пользователя, содержит "
         "ошибки или не был использован. Если по технической неисправности Сервис не выдал Результат (завершился с ошибкой), действие не "
         "засчитывается."),
        ("To'langan summalar qaytarilmaydi. Istisno: to'lov tasdiqlangandan keyin 3 kun ichida Ijrochi aybi bilan Servis umuman ishlamagan va "
         "Foydalanuvchi bitta ham amal sarflamagan bo'lsa — yozma murojaat asosida to'lov to'liq qaytariladi.",
         "Уплаченные суммы не возвращаются. Исключение: если в течение 3 дней после подтверждения оплаты Сервис по вине Исполнителя полностью "
         "не работал и Пользователь не израсходовал ни одного действия — по письменному обращению оплата возвращается полностью."),
        ("Bepul sinov amallari bir martalik bo'lib, ular uchun hech qanday kafolat va kompensatsiya berilmaydi.",
         "Бесплатные пробные действия предоставляются однократно, без каких-либо гарантий и компенсаций."),
    ]),
    ("majburiyat", ("Tomonlarning huquq va majburiyatlari", "Права и обязанности сторон"), [
        ("Ijrochi: Servisga imkon qadar uzluksiz kirishni ta'minlashga harakat qiladi; Foydalanuvchi ma'lumotlarini Maxfiylik siyosatiga muvofiq "
         "himoya qiladi; murojaatlarga Servisdagi yordam markazi orqali oqilona muddatda javob beradi.",
         "Исполнитель: стремится обеспечивать по возможности бесперебойный доступ к Сервису; защищает данные Пользователя в соответствии с "
         "Политикой конфиденциальности; отвечает на обращения через центр помощи Сервиса в разумный срок."),
        ("Ijrochi profilaktika, yangilash, xavfsizlik yoki boshqa sabablarga ko'ra Servisni oldindan ogohlantirmasdan vaqtincha to'xtatishi mumkin.",
         "Исполнитель вправе временно приостанавливать Сервис без предварительного уведомления для профилактики, обновления, обеспечения "
         "безопасности или по иным причинам."),
        ("Foydalanuvchi: Servisdan faqat qonuniy maqsadlarda foydalanadi; faqat o'zi yuklash huquqiga ega bo'lgan hujjatlarni yuklaydi; "
         "mijozlarining (yuk egalarining) hujjatlarini yuklashdan oldin ulardan ushbu hujjatlarni qayta ishlash, shu jumladan xorijiy AI "
         "xizmatlariga uzatish uchun zarur roziliklarni oladi.",
         "Пользователь: использует Сервис только в законных целях; загружает только документы, на загрузку которых имеет право; до загрузки "
         "документов своих клиентов (владельцев грузов) получает от них необходимые согласия на их обработку, в том числе на передачу в "
         "зарубежные ИИ-сервисы."),
        ("Foydalanuvchi Servisni nusxalash, dekompilyatsiya qilish, uning ishlashini buzish, xavfsizlik tizimini chetlab o'tish, boshqa "
         "foydalanuvchilar ma'lumotlariga kirishga urinish, Servisdan raqobatdosh mahsulot yaratish uchun foydalanmaslikka majbur.",
         "Пользователь обязуется не копировать и не декомпилировать Сервис, не нарушать его работу, не обходить систему безопасности, не "
         "пытаться получить доступ к данным других пользователей и не использовать Сервис для создания конкурирующего продукта."),
    ]),
    ("javobgarlik", ("Javobgarlikni cheklash", "Ограничение ответственности"), [
        ("Servis «QANDAY BO'LSA SHUNDAY» (as is) va «MAVJUD BO'LGAN HOLDA» (as available) taqdim etiladi. Ijrochi Servisning Foydalanuvchi "
         "maqsadlariga mosligi, uzluksizligi, xatosizligi va kutilgan natija berishi to'g'risida hech qanday aniq yoki nazarda tutilgan kafolat "
         "bermaydi.",
         "Сервис предоставляется «КАК ЕСТЬ» (as is) и «ПО МЕРЕ ДОСТУПНОСТИ» (as available). Исполнитель не даёт никаких явных или "
         "подразумеваемых гарантий соответствия Сервиса целям Пользователя, его бесперебойности, безошибочности и достижения ожидаемого результата."),
        ("Qonunchilik ruxsat bergan eng yuqori darajada Ijrochi quyidagilar uchun JAVOB BERMAYDI: bojxona organi tomonidan deklaratsiyani rad "
         "etish, qaytarish yoki tuzatish talab qilinishi; jarimalar, penyalar, qo'shimcha undirilgan bojxona to'lovlari, ma'muriy va boshqa "
         "javobgarlik choralari; tovarni chiqarishdagi kechikish, saqlash va turib qolish xarajatlari; boy berilgan foyda, mijozlarni yo'qotish, "
         "obro'ga yetkazilgan zarar va har qanday bilvosita yoki tasodifiy zarar — ular Natijalardan foydalanish natijasida yuzaga kelgan bo'lsa ham.",
         "В максимальной степени, допускаемой законодательством, Исполнитель НЕ НЕСЁТ ответственности за: отказ, возврат или требование "
         "корректировки декларации таможенным органом; штрафы, пени, доначисленные таможенные платежи, административную и иную "
         "ответственность; задержку выпуска товаров, расходы на хранение и простой; упущенную выгоду, потерю клиентов, вред деловой репутации "
         "и любые косвенные или случайные убытки — даже если они возникли в результате использования Результатов."),
        ("Ijrochi uchinchi tomon tizimlari va xizmatlarining (AIS, ED1, E-Contract, Bojxona qo'mitasi saytlari, Markaziy bank kurslari, "
         "tasnif.soliq.uz, AI provayderlari, to'lov tizimlari, banklar, Telegram, internet va aloqa provayderlari, elektr ta'minoti) ishlashi, "
         "o'zgarishi, ma'lumotlarining to'g'riligi va mavjud emasligi uchun javob bermaydi.",
         "Исполнитель не отвечает за работу, изменения, достоверность данных и недоступность систем и сервисов третьих лиц (АИС, ED1, "
         "E-Contract, сайты Таможенного комитета, курсы Центрального банка, tasnif.soliq.uz, ИИ-провайдеры, платёжные системы, банки, Telegram, "
         "интернет- и телеком-провайдеры, электроснабжение)."),
        ("Qonunchilikda boshqacha belgilanmagan bo'lsa, har qanday holatda ham Ijrochining Foydalanuvchi oldidagi umumiy javobgarligi "
         "Foydalanuvchi da'vo asosiga sabab bo'lgan holatdan oldingi 1 (bir) oy ichida Ijrochiga haqiqatda to'lagan summadan oshmaydi.",
         "Если иное не установлено законодательством, в любом случае совокупная ответственность Исполнителя перед Пользователем не превышает "
         "суммы, фактически уплаченной Пользователем Исполнителю за 1 (один) месяц, предшествующий событию, послужившему основанием претензии."),
        ("Foydalanuvchi uchinchi shaxslarning (shu jumladan o'z mijozlari va davlat organlarining) Foydalanuvchi Servisdan foydalanishi yoki "
         "ushbu Ofertani buzishi bilan bog'liq da'volari bo'yicha Ijrochini himoya qilish va unga yetkazilgan zararni to'liq qoplash majburiyatini "
         "oladi.",
         "Пользователь обязуется защищать Исполнителя и полностью возместить ему ущерб по претензиям третьих лиц (в том числе своих клиентов и "
         "государственных органов), связанным с использованием Пользователем Сервиса или нарушением им настоящей Оферты."),
        ("Ushbu bo'limdagi cheklovlar O'zbekiston Respublikasi qonunchiligida javobgarlikni cheklash taqiqlangan hollarda (masalan, qasddan "
         "qilingan harakatlar uchun) qo'llanilmaydi va faqat shu doirada amal qiladi.",
         "Ограничения настоящего раздела не применяются в случаях, когда ограничение ответственности запрещено законодательством Республики "
         "Узбекистан (например, за умышленные действия), и действуют лишь в допустимых пределах."),
    ]),
    ("fors", ("Fors-major", "Форс-мажор"), [
        ("Tomonlar yengib bo'lmaydigan kuch holatlari — tabiiy ofatlar, yong'in, elektr ta'minoti va aloqaning uzilishi, davlat organlarining "
         "qarorlari, qonunchilik o'zgarishi, uchinchi tomon xizmatlarining to'xtashi, kiberhujumlar va boshqa favqulodda holatlar natijasida "
         "majburiyatlarni bajarmaganlik uchun javob bermaydi.",
         "Стороны освобождаются от ответственности за неисполнение обязательств вследствие обстоятельств непреодолимой силы — стихийных "
         "бедствий, пожара, перебоев электроснабжения и связи, решений государственных органов, изменения законодательства, прекращения работы "
         "сервисов третьих лиц, кибератак и иных чрезвычайных обстоятельств."),
    ]),
    ("intellekt", ("Intellektual mulk", "Интеллектуальная собственность"), [
        ("Servis, uning dasturiy kodi, dizayni, matnlari, qoidalar bazasi, darsliklar va logotip Ijrochiga tegishli. Foydalanuvchiga faqat "
         "Servisdan shaxsiy ish faoliyatida foydalanish uchun cheklangan, mutlaq bo'lmagan, boshqaga o'tkazib bo'lmaydigan huquq beriladi.",
         "Сервис, его программный код, дизайн, тексты, база правил, уроки и логотип принадлежат Исполнителю. Пользователю предоставляется лишь "
         "ограниченное, неисключительное, непередаваемое право использования Сервиса в собственной профессиональной деятельности."),
        ("Foydalanuvchi yuklagan hujjatlar va o'zi tayyorlagan deklaratsiyalar Foydalanuvchiga tegishli bo'lib qoladi. Foydalanuvchi Ijrochiga ularni "
         "Servis ishlashi uchun zarur hajmda qayta ishlash huquqini beradi. Ijrochi shaxsni aniqlab bo'lmaydigan (anonim) statistikadan Servisni "
         "yaxshilash uchun foydalanishi mumkin.",
         "Загруженные Пользователем документы и подготовленные им декларации остаются его собственностью. Пользователь предоставляет Исполнителю "
         "право обрабатывать их в объёме, необходимом для работы Сервиса. Исполнитель вправе использовать обезличенную статистику для улучшения "
         "Сервиса."),
    ]),
    ("malumot", ("Shaxsiy ma'lumotlar", "Персональные данные"), [
        ("Shaxsiy ma'lumotlarni qayta ishlash tartibi alohida «Maxfiylik siyosati» bilan belgilanadi va u ushbu Ofertaning ajralmas qismidir. "
         "Ofertani qabul qilish orqali Foydalanuvchi Maxfiylik siyosatida ko'rsatilgan qayta ishlashga, shu jumladan hujjatlarni tahlil uchun "
         "xorijiy AI provayderlarining serverlariga transchegaraviy uzatishga rozilik beradi.",
         "Порядок обработки персональных данных определяется отдельной «Политикой конфиденциальности», являющейся неотъемлемой частью Оферты. "
         "Принимая Оферту, Пользователь даёт согласие на обработку, указанную в Политике, включая трансграничную передачу документов на серверы "
         "зарубежных ИИ-провайдеров для анализа."),
    ]),
    ("nizolar", ("Nizolarni hal qilish va qo'llaniladigan huquq", "Разрешение споров и применимое право"), [
        ("Ushbu Ofertaga O'zbekiston Respublikasi qonunchiligi qo'llaniladi.",
         "К настоящей Оферте применяется законодательство Республики Узбекистан."),
        ("Nizolar avvalo muzokaralar yo'li bilan hal qilinadi. Da'vo yozma ravishda (Servisdagi yordam markazi yoki e-pochta orqali) yuboriladi va "
         "30 kalendar kun ichida ko'rib chiqiladi. Kelishuvga erishilmasa, nizo Ijrochi joylashgan yerdagi vakolatli sudda ko'riladi.",
         "Споры разрешаются прежде всего путём переговоров. Претензия направляется письменно (через центр помощи Сервиса или e-mail) и "
         "рассматривается в течение 30 календарных дней. При недостижении согласия спор рассматривается компетентным судом по месту нахождения "
         "Исполнителя."),
    ]),
    ("ozgarish", ("Ofertani o'zgartirish va amal qilish muddati", "Изменение и срок действия оферты"), [
        ("Ijrochi Ofertani bir tomonlama o'zgartirishi mumkin. Yangi tahrir Servisda e'lon qilingan paytdan kuchga kiradi. Foydalanuvchi keyingi "
         "kirishda yangi tahrirni qabul qilishi so'raladi; Servisdan foydalanishni davom ettirish — yangi tahrirni qabul qilish hisoblanadi.",
         "Исполнитель вправе в одностороннем порядке изменять Оферту. Новая редакция вступает в силу с момента публикации в Сервисе. При "
         "следующем входе Пользователю будет предложено принять новую редакцию; продолжение использования Сервиса означает её принятие."),
        ("Oferta Foydalanuvchi akkaunti o'chirilguncha amal qiladi. Foydalanuvchi akkauntni istalgan vaqtda o'chirishni so'rashi mumkin; bunda "
         "ishlatilmagan amallar va to'lovlar qaytarilmaydi.",
         "Оферта действует до удаления аккаунта Пользователя. Пользователь вправе в любое время запросить удаление аккаунта; при этом "
         "неиспользованные действия и платежи не возвращаются."),
        ("Ofertaning biror qoidasi haqiqiy emas deb topilsa, bu qolgan qoidalarning haqiqiyligiga ta'sir qilmaydi.",
         "Признание какого-либо положения Оферты недействительным не влияет на действительность остальных положений."),
    ]),
]

MAXFIYLIK = [
    ("kim", ("Kim ma'lumotlarni qayta ishlaydi", "Кто обрабатывает данные"), [
        ("Shaxsiy ma'lumotlar operatori — {name} («Ijrochi»). Siyosat O'zbekiston Respublikasining «Shaxsga doir ma'lumotlar to'g'risida»gi "
         "2019-yil 2-iyuldagi O'RQ-547-son Qonuni va unga kiritilgan o'zgartishlarga muvofiq tuzilgan.",
         "Оператор персональных данных — {name} («Исполнитель»). Политика составлена в соответствии с Законом Республики Узбекистан «О "
         "персональных данных» № ЗРУ-547 от 2 июля 2019 года с последующими изменениями."),
    ]),
    ("qanday", ("Qanday ma'lumotlar yig'iladi", "Какие данные собираются"), [
        ("Ro'yxatdan o'tish ma'lumotlari: ism, login, telefon raqami, tashkilot nomi, parol (faqat shifrlangan xesh ko'rinishida).",
         "Данные регистрации: имя, логин, номер телефона, название организации, пароль (только в виде зашифрованного хеша)."),
        ("Ish ma'lumotlari: siz yuklagan hujjatlar (invoys, CMR, kontrakt, sertifikat va boshqalar), kompaniya rekvizitlari, deklaratsiyalar va "
         "ularning natijalari, tovarlar bazasi.",
         "Рабочие данные: загруженные вами документы (инвойс, CMR, контракт, сертификат и др.), реквизиты компаний, декларации и их результаты, "
         "база товаров."),
        ("To'lov ma'lumotlari: to'lov summasi, usuli, siz yuklagan chek rasmi. Karta raqamingiz va CVV kodingiz Servisda SAQLANMAYDI.",
         "Платёжные данные: сумма, способ оплаты, загруженное вами изображение чека. Номер вашей карты и CVV-код в Сервисе НЕ ХРАНЯТСЯ."),
        ("Texnik ma'lumotlar: IP-manzil, brauzer turi, kirish vaqti, xavfsizlik jurnali, sessiya cookie fayli.",
         "Технические данные: IP-адрес, тип браузера, время входа, журнал безопасности, сессионный cookie-файл."),
    ]),
    ("maqsad", ("Maqsadlar", "Цели"), [
        ("Servisni ko'rsatish (hujjatlarni o'qish, deklaratsiya tayyorlash, tekshirish); akkauntni himoya qilish; to'lovlarni hisobga olish; "
         "yordam ko'rsatish; Servis xatolarini tuzatish va sifatini oshirish; qonunchilik talablarini bajarish.",
         "Оказание услуг Сервиса (чтение документов, подготовка и проверка деклараций); защита аккаунта; учёт платежей; поддержка; исправление "
         "ошибок и повышение качества Сервиса; выполнение требований законодательства."),
    ]),
    ("ai", ("Sun'iy intellekt va transchegaraviy uzatish", "Искусственный интеллект и трансграничная передача"), [
        ("Hujjatlarni tahlil qilish uchun ularning mazmuni (matn va tasvirlar) xorijiy AI provayderi — Anthropic PBC (AQSh) serverlariga "
         "shifrlangan kanal orqali yuboriladi. Provayder ma'lumotlarni faqat so'rovni bajarish uchun qayta ishlaydi.",
         "Для анализа документов их содержимое (текст и изображения) передаётся по защищённому каналу на серверы зарубежного ИИ-провайдера — "
         "Anthropic PBC (США). Провайдер обрабатывает данные только для выполнения запроса."),
        ("MXIK kodini tanlash uchun tovar nomi va TN VED kodi tasnif.soliq.uz ga, valyuta kursi uchun sana cbu.uz ga yuboriladi.",
         "Для подбора ИКПУ наименование товара и код ТН ВЭД направляются на tasnif.soliq.uz, для курса валют дата — на cbu.uz."),
        ("Ofertani qabul qilish va ro'yxatdan o'tishda belgi qo'yish orqali Foydalanuvchi ushbu transchegaraviy uzatishga rozilik beradi va o'z "
         "mijozlaridan (hujjatlardagi shaxslardan) shunday rozilik olinganini tasdiqlaydi.",
         "Принимая Оферту и проставляя отметку при регистрации, Пользователь даёт согласие на такую трансграничную передачу и подтверждает, что "
         "получил аналогичное согласие от своих клиентов (лиц, указанных в документах)."),
    ]),
    ("berish", ("Uchinchi shaxslarga berish", "Передача третьим лицам"), [
        ("Ijrochi ma'lumotlaringizni sotmaydi va reklama uchun bermaydi. Ma'lumotlar faqat: yuqorida ko'rsatilgan xizmat provayderlariga; "
         "qonunda nazarda tutilgan hollarda vakolatli davlat organlarining so'roviga ko'ra; sizning aniq roziligingiz bilan beriladi.",
         "Исполнитель не продаёт ваши данные и не передаёт их для рекламы. Данные передаются только: указанным выше поставщикам услуг; "
         "уполномоченным государственным органам по их запросу в случаях, предусмотренных законом; с вашего явного согласия."),
        ("Yordam markazidagi mutaxassis hujjatlaringizni faqat siz bergan ruxsat bilan va cheklangan muddatda ko'radi; har bir ko'rish jurnalga "
         "yoziladi.",
         "Специалист центра помощи видит ваши документы только с вашего разрешения и в течение ограниченного срока; каждый просмотр "
         "фиксируется в журнале."),
    ]),
    ("himoya", ("Himoya choralari", "Меры защиты"), [
        ("HTTPS shifrlash, parollarni xeshlash, ikki bosqichli himoya, kirish urinishlarini cheklash, har bir foydalanuvchi ma'lumotlarini "
         "ajratish, xavfsizlik jurnali va zaxira nusxalar qo'llaniladi. Shunga qaramay, internet orqali uzatishning to'liq xavfsizligini hech kim "
         "kafolatlay olmaydi; Ijrochi uchinchi shaxslarning noqonuniy harakatlari uchun javob bermaydi.",
         "Применяются шифрование HTTPS, хеширование паролей, двухфакторная защита, ограничение попыток входа, изоляция данных каждого "
         "пользователя, журнал безопасности и резервные копии. Тем не менее никто не может гарантировать абсолютную безопасность передачи через "
         "интернет; Исполнитель не отвечает за неправомерные действия третьих лиц."),
    ]),
    ("muddat", ("Saqlash muddati", "Срок хранения"), [
        ("Ma'lumotlar akkaunt faol bo'lgan davrda saqlanadi. Akkaunt o'chirilgach, ular 30 kun ichida o'chiriladi, qonunchilik bo'yicha saqlanishi "
         "shart bo'lgan to'lov yozuvlari va zaxira nusxalar bundan mustasno (ular belgilangan muddat o'tgach o'chiriladi).",
         "Данные хранятся в течение срока действия аккаунта. После удаления аккаунта они удаляются в течение 30 дней, за исключением платёжных "
         "записей и резервных копий, хранение которых обязательно по законодательству (удаляются по истечении установленного срока)."),
    ]),
    ("huquq", ("Sizning huquqlaringiz", "Ваши права"), [
        ("Siz o'z ma'lumotlaringiz haqida ma'lumot olish, ularni tuzatish, o'chirish, qayta ishlashni cheklash va rozilikni qaytarib olish huquqiga "
         "egasiz. Rozilik qaytarib olinsa, Servisdan foydalanish imkoni bo'lmasligi mumkin. Murojaat — yordam markazi yoki e-pochta orqali.",
         "Вы вправе получать сведения о своих данных, исправлять и удалять их, ограничивать обработку и отозвать согласие. При отзыве согласия "
         "использование Сервиса может стать невозможным. Обращения — через центр помощи или e-mail."),
    ]),
    ("cookie", ("Cookie fayllari", "Файлы cookie"), [
        ("Servis faqat tizimga kirishni saqlash uchun zarur bo'lgan sessiya cookie faylidan va til tanlovini eslab qolish uchun brauzer xotirasidan "
         "foydalanadi. Reklama va kuzatuv cookie'lari ishlatilmaydi.",
         "Сервис использует только сессионный cookie, необходимый для входа, и память браузера для запоминания языка. Рекламные и трекинговые "
         "cookie не используются."),
    ]),
    ("ozgarish", ("Siyosatni o'zgartirish", "Изменение политики"), [
        ("Ijrochi Siyosatni o'zgartirishi mumkin; yangi tahrir Servisda e'lon qilingan paytdan kuchga kiradi.",
         "Исполнитель вправе изменять Политику; новая редакция вступает в силу с момента публикации в Сервисе."),
    ]),
]


def _doc(sections, o):
    out = []
    for i, (slug, (tu, tr), items) in enumerate(sections, 1):
        out.append({"n": i, "slug": slug, "uz": tu, "ru": tr,
                    "paras": [(a.format(**o), b.format(**o)) for a, b in items]})
    return out


def _page(request, kind):
    o = op()
    u = None
    try:
        u = user(request)
    except Exception:
        u = None
    return T.TemplateResponse(request, "legal.html", {
        "kind": kind, "doc": _doc(OFERTA if kind == "oferta" else MAXFIYLIK, o), "op": o, "op_keys": OP_KEYS,
        "version": VERSION, "date": DATE, "logged": bool(u)})


@app.get("/oferta", response_class=HTMLResponse)
def oferta_page(request: Request):
    return _page(request, "oferta")


@app.get("/maxfiylik", response_class=HTMLResponse)
def privacy_page(request: Request):
    return _page(request, "maxfiylik")


@app.get("/oferta/qabul", response_class=HTMLResponse)
def oferta_accept_page(request: Request):
    u = user(request)
    return render(request, "oferta_accept.html", u, version=VERSION, date=DATE)


@app.post("/oferta/qabul")
def oferta_accept(request: Request, agree: str = Form("")):
    u = user(request)
    if not agree:
        flash(request, "Davom etish uchun shartlarni qabul qiling / Чтобы продолжить, примите условия", "err")
        return RedirectResponse("/oferta/qabul", 303)
    accept(u["id"], request)
    return RedirectResponse("/kabinet", 303)


def accept(uid, request=None):
    db.ex("UPDATE users SET oferta_ver=?, oferta_at=? WHERE id=?", (VERSION, db.now(), uid))
    try:
        from .main import _ip
        db.audit(None, "ofertani qabul qildi", f"v{VERSION}", uid, _ip(request) if request else None)
    except Exception:
        pass


def needs_accept(u):
    try:
        return u["role"] != "admin" and (u["oferta_ver"] or "") != VERSION
    except (IndexError, KeyError):
        return False
