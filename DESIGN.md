# DESIGN.md — AIS asistent bosh sahifasi (vedasistent.uz)

## Brif
- **Kim uchun:** bojxona deklarantlari, broker firmalar, VED mutaxassislari (O'zbekiston). Ular ehtiyotkor:
  xato grafa = jarima. Sinov paneli ko'rsatdi: asosiy to'siq narx emas, **ishonch**.
- **Sahifaning vazifasi:** 5 soniyada "bu nima va menga nima beradi"ni ko'rsatish, keyin ishonch berish,
  keyin "Bepul boshlash".
- **Kayfiyat:** aniq, texnik, ishonchli, zamonaviy. "Jonli asbob" hissi — sayt ishlayotganini harakat bilan ko'rsatadi.
  O'yinchoq yoki "kripto" emas.

## Ranglar (bitta urg'u rang)
| Token | Qiymat | Sabab |
|---|---|---|
| `--bg` | `#060A13` | Qorong'i "kino" fon: hujjat kartalari va XML yorug' bo'lib ajraladi |
| `--bg-2` | `#0B1220` | Kartalar foni |
| `--line` | `rgba(148,163,184,.14)` | Ingichka chegaralar |
| `--ink` | `#E8EEF6` | Asosiy matn |
| `--muted` | `#8A9BB0` | Ikkinchi darajali matn |
| `--acc` | `#38BDF8` | **Yagona urg'u** (eski brend #0B6E99 ning yorqin varianti) — tugmalar, belgilash, chiziqlar |
| `--ok` | `#34D399` | Faqat "tayyor/to'g'ri" holati uchun (XML tayyor, ✓) — urg'u emas, holat rangi |

Gradientlar faqat `--acc` ning shaffofligi bilan (glow, aurora). Boshqa yorqin ranglar yo'q.

## Tipografiya
- **Manrope Variable** (o'z serverimizda, lotin + kirill) — sarlavhalar 700–800, matn 400–500.
  Geometrik, zamonaviy, o'zbek lotinidagi `o'` `g'` va kirillni bir xil yaxshi ko'rsatadi.
- **JetBrains Mono** — faqat XML/grafa raqamlari (texnik aniqlik hissi).
- Hero sarlavha: `clamp(34px, 5.4vw, 64px)`, `letter-spacing:-0.03em`, qator oralig'i 1.05.

## Joylashuv
- Maks. kenglik 1200px; bo'limlar oralig'i 96–128px; karta ichki maydoni 24–28px; radius 18–22px.
- Hero: chapda matn + CTA, o'ngda **jonli demo** (hujjatlar → grafalar → XML). Mobil: demo matn ostida.

## Komponentlar
- **Pill tugma (asosiy):** 999px radius, `--acc` fon, qora matn, hoverda yaltiroq (shine) o'tadi + ko'tariladi.
- **Ghost pill:** shaffof, 1px chegara, hoverda chegara `--acc`.
- **Shisha karta:** `--bg-2` + 1px `--line` + kursor ortidan yuradigan yorug'lik (spotlight).
- **Jonli demo oynasi:** macOS uslubidagi oyna, ichida: hujjat chiplari kirib keladi → skaner chizig'i →
  grafalar yozuv mashinkasi kabi to'ladi → XML qatorlari chiqadi → "AIS «Декларант»ga tayyor ✓".
  Cheksiz takrorlanadi. Faqat umumiy namunaviy ma'lumot (mijoz ma'lumoti EMAS).
- **Rejimlar lentasi:** cheksiz gorizontal marquee, chetlari xiralashadi.
- **Qadamlar:** vertikal/gorizontal chiziq, scroll bilan to'ladi.
- **FAQ:** silliq ochiladigan akkordeon.

## Harakat qoidalari
- Kirish animatsiyalari: 600–800ms, `cubic-bezier(.2,.7,.2,1)`, pastdan 16–24px + blur → aniq.
- Sarlavhada so'zlar navbat bilan chiqadi (stagger 60ms); kalit so'z almashib turadi
  (invoys → CMR → packing list → tranzit).
- Scroll'da paydo bo'lish (IntersectionObserver), sonlar sanab chiqadi.
- `prefers-reduced-motion: reduce` — hamma animatsiya o'chadi, mazmun to'liq ko'rinadi.
- JS o'chiq bo'lsa ham sahifa to'liq o'qiladi (animatsiya faqat qo'shimcha).

## Mazmun qoidalari
- Faqat rost gaplar: 21 rejim, 1–54 grafa, 2773-son yo'riqnoma, 3 til hujjatlari. Soxta mijoz soni, reyting, sharh yo'q.
- Ishonch bo'limi panel e'tirozlariga javob beradi: maxfiylik, grafa manbasi, javobgarlik, rasmiy emasligi.
- Ikki til (UZ/RU) — `L()` makrosi.
