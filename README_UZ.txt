AIS asistent — o'rnatish yo'riqnomasi (1-versiya, sinov)
=========================================================

1. PYTHON O'RNATISH (bir marta)
   - python.org/downloads saytidan Python 3.12 ni yuklab oling.
   - O'rnatishda pastdagi "Add python.exe to PATH" belgisini ALBATTA qo'ying, keyin "Install Now".

2. DASTURNI JOYLASH
   - Shu ZIP faylni C:\AIS-asistent\ papkasiga oching (ichida start.bat turishi kerak).

3. ISHGA TUSHIRISH
   - start.bat faylini ikki marta bosing.
   - Birinchi marta kutubxonalar o'rnatiladi (1-3 daqiqa, internet kerak).
   - Brauzer o'zi ochiladi: http://localhost:8000
   - Qora oynani YOPMANG — u server. Yopilsa sayt to'xtaydi.

4. BIRINCHI SOZLASH
   a) Ochilgan sahifada administrator login va parolini yarating (parol kamida 8 belgi).
   b) API kaliti: platform.claude.com → Keys (yoki API keys) → Create key → nom bering (masalan "AIS asistent")
      → kalitni nusxalang. Kalit faqat bir marta ko'rsatiladi!
      Saytda: Admin → Sozlamalar → "Anthropic API kaliti" maydoniga qo'ying → Saqlash.
      Kalitni hech kimga yubormang va chatga yozmang.
   c) Kompaniyalar → Yangi kompaniya: nomini yozing va shu firmaning AIS qabul qilgan bitta oxirgi XMLini yuklang.
      Rekvizitlar, bank, javobgar shaxs, broker va qoidalar shu XMLdan olinadi (shablon).
   d) Kompaniya sahifasida doimiy hujjatlarni yuklang: kontrakt, spetsifikatsiya, sertifikat.

5. DEKLARATSIYA
   Deklaratsiya XML → kompaniya, YBD raqami, sana, AIS kurslari → yuk hujjatlari (INV, PL, CMR, tranzit skrinshoti)
   → Tayyorlash → har bir grafani tekshiring (sariq belgilar = taxmin) → "Tekshirdim" → XML yaratish → yuklab olish.
   AISda natijani belgilang: "Qabul qilindi" yoki "Qaytdi" — reestr shundan to'ladi.

6. XAVFSIZLIK
   - Barcha ma'lumot shu kompyuterda: C:\AIS-asistent\data\ (baza, hujjatlar, XMLlar).
   - Zaxira: data papkasini vaqti-vaqti bilan fleshkaga nusxalang.
   - Hozircha sayt faqat shu kompyuterdan ochiladi (localhost). Boshqa firmalarga ochish keyingi bosqichda (Cloudflare Tunnel).

7. XARAJAT
   Admin sahifasida har bir so'rovning narxi ko'rinadi. Asosiy model — Haiku (arzon),
   ishonch past bo'lsa avtomatik Sonnet ishlatiladi. Sozlamalar sahifasida o'zgartirish mumkin.
