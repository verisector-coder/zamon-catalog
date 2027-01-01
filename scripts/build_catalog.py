#!/usr/bin/env python3
"""Сборка открытого каталога ZAMON из товарного фида (yandex-feed.xml).

Использование:
    python3 scripts/build_catalog.py ПУТЬ_ИЛИ_АДРЕС_ФИДА [--out ПАПКА] [--min-offers N]

Что делает: читает фид и пишет в папку --out (по умолчанию — корень репозитория,
т.е. папка над scripts/):
    README.md                      — описание магазина и оглавление
    catalog/<раздел>.md            — таблицы «Товар | Платформа или вид | Страница на сайте»
    catalog/<раздел>/<буква>.md    — то же для больших разделов, по первой букве
    data/catalog.json, data/catalog.csv — все товары фида

Только стандартная библиотека Python 3. Результат зависит только от содержимого фида:
в файлы не попадают ни текущее время, ни путь запуска, ни порядок элементов в фиде
(товары сортируются), поэтому две сборки из одного фида совпадают байт в байт.
Фид читается только на чтение. Описания товаров, картинки и любые другие поля фида,
кроме перечисленных в data/, в каталог не попадают.
"""
import argparse
import csv
import io
import json
import os
import re
import sys
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET

SITE_URL = "https://zamon.app/"
LARGE_SECTION_ROWS = 300  # раздел больше этого числа строк делим по первой букве

# Разделы фида: id категории -> имя файла (латиницей, чтобы ссылки не ломались).
SECTION_SLUGS = {
    "1": "igry-playstation",
    "2": "igry-steam",
    "3": "igry-xbox",
    "4": "igry-ubisoft",
    "5": "podpiski-i-neyroseti",
    "6": "popolnenie-koshelkov",
    "7": "podarochnye-karty",
}

SECTION_NOTES = {
    "1": "Цифровые игры для консолей PlayStation.",
    "2": "Цифровые игры для ПК в Steam.",
    "3": "Цифровые игры для Xbox.",
    "4": "Цифровые игры для ПК в Ubisoft Connect.",
    "5": "Подписки на сервисы и нейросети.",
}

JSON_FIELDS = [
    "id", "name", "category", "platform", "url",
    "price_rub_from", "currency", "available", "updated_at",
]

# ---------------------------------------------------------------------------
# Факты для README. Каждый факт — предложение из README + файл сайта (папка site-ro)
# и точная цитата из этого файла (подстрока, 20–300 знаков). Список читает
# проверочный скрипт задания (out_z4/scripts/check_z4.py) и сверяет цитаты с файлами.
# Ключ группы определяет раздел README.
# ---------------------------------------------------------------------------
FACTS = [
    # --- кто такие ZAMON и что продают
    ("who", "ZAMON (zamon.app) — независимый интернет-магазин цифровых игр для PlayStation, Steam и Xbox, программ и подписок на сервисы с нейросетями.",
     "llms.txt",
     "ZAMON (zamon.app) is an independent online store of digital PlayStation, Steam and Xbox games, software and AI service subscriptions"),
    ("who", "ZAMON, «Замон» и Vensurel — один магазин и один продавец.",
     "about.html",
     "<b>Vensurel</b> — один магазин и один продавец."),
    ("who", "В каталоге собраны игры PlayStation, игры Steam, игры и ключи Xbox, игры Battle.net и Ubisoft, подписки и нейросети, а также пополнение цифровых аккаунтов.",
     "about.html",
     "В каталоге собраны <a href=\"/games\">игры PlayStation</a>, <a href=\"/steam\">игры Steam</a>, <a href=\"/xbox\">игры и ключи Xbox</a>, игры <a href=\"/blizzard\">Battle.net</a> и <a href=\"/ubisoft\">Ubisoft</a>, <a href=\"/subs\">подписки и нейросети</a>, а также пополнение цифровых аккаунтов."),
    ("who", "Все товары цифровые: игры и подписки выдаются онлайн, доставки и офиса для посещения нет.",
     "contact.html",
     "Товары цифровые: игры и подписки выдаются онлайн"),
    ("who", "ZAMON независим и не связан с Sony Interactive Entertainment, Valve Corporation, Microsoft и издателями, чьи игры представлены в каталоге.",
     "llms.txt",
     "ZAMON is independent and is not affiliated with Sony Interactive Entertainment, Valve Corporation, Microsoft or the publishers represented in the catalog."),
    ("who", "Магазин работает с 2018 года.",
     "about.html",
     "Работаем с 2018 года."),
    # --- как проходит покупка
    ("steps", "Сначала выберите точный товар, издание и способ получения.",
     "oplata.html",
     "Сначала выберите точный товар, издание и способ получения."),
    ("steps", "Откройте карточку товара и проверьте платформу, издание, регион и способ получения.",
     "oplata.html",
     "Откройте карточку товара и проверьте платформу, издание, регион и способ получения."),
    ("steps", "Выберите игру на сайте и нажмите «Купить» — откроется оформление заказа со счётом.",
     "support.html",
     "Выберите игру на сайте и нажмите «Купить» — откроется оформление заказа со счётом."),
    ("steps", "Сверьте выбранный вариант, доступные способы оплаты и полную сумму.",
     "oplata.html",
     "Перейдите к оформлению из карточки. Сверьте выбранный вариант, доступные способы оплаты и полную сумму."),
    ("steps", "После платежа сохраните ссылку на свой заказ: там появятся статус, инструкция и чат с менеджером.",
     "oplata.html",
     "После платежа сохраните ссылку на свой заказ: там появятся статус, инструкция и чат с менеджером."),
    ("notes", "Ключ, подарок, подписка на вашем аккаунте и готовый аккаунт — разные товары. Условия и срок получения зависят от выбранного варианта.",
     "oplata.html",
     "Ключ, подарок, подписка на вашем аккаунте и готовый аккаунт — разные товары. Условия и срок получения зависят от выбранного варианта."),
    ("notes", "Для Steam-подарка нужна ссылка на профиль; ключ активируется кодом; если выбран отдельный аккаунт, его данные выдаются после оплаты.",
     "about.html",
     "Для Steam-подарка нужна ссылка на профиль; ключ активируется кодом; если выбран отдельный аккаунт, его данные выдаются после оплаты."),
    ("notes", "На странице товара указаны платформа, издание, способ получения, регион, актуальная цена и наличие.",
     "llms.txt",
     "Product pages state the platform, edition, activation or delivery method, supported region, current price and availability."),
    ("notes", "Цена и наличие повторно проверяются при оформлении заказа.",
     "about.html",
     "цена и наличие повторно проверяются при оформлении"),
    # --- способы оплаты
    ("pay", "Доступные способы оплаты и итоговая сумма показываются до подтверждения платежа.",
     "oplata.html",
     "Доступные способы оплаты и итоговая сумма будут показаны до подтверждения платежа."),
    ("pay", "При оформлении можно выбрать СБП или оплату картой РФ из доступных вариантов.",
     "oplata.html",
     "При оформлении выберите СБП или оплату картой РФ из доступных вариантов."),
    ("pay", "Оплатить можно также криптовалютой.",
     "about.html",
     "по СБП и криптой вы платите ровно цену с карточки"),
    ("pay", "Есть оплата международным переводом с Kaspi Gold в долларах.",
     "oplata.html",
     "Можно оплатить международным переводом с Kaspi Gold в долларах."),
    ("pay", "Цифровые игры выдаются по предоплате через защищённую страницу заказа.",
     "support.html",
     "Да, цифровые игры выдаются по предоплате через защищённую страницу заказа."),
    ("pay", "Не присылайте полные данные банковской карты.",
     "oplata.html",
     "Не присылайте полные данные банковской карты."),
    # --- сроки получения
    ("time", "Коды из раздела «Пополнение» обычно выдаются автоматически; карты Steam и Xbox и игры оформляет менеджер в часы работы (08:00–24:00 по Москве).",
     "activation.html",
     "Коды из раздела «Пополнение» обычно выдаются автоматически; карты Steam и Xbox и игры оформляет менеджер в часы работы (08:00–24:00 по Москве)."),
    ("time", "Коды и подписки с автовыдачей приходят за минуты.",
     "support.html",
     "коды и подписки с автовыдачей приходят за минуты, игры оформляет менеджер в часы работы (08:00–24:00 по Москве)"),
    ("time", "Коды выдаются обычно за минуты, подписки и игры PlayStation — менеджером в часы работы 08:00–24:00 МСК.",
     "contact.html",
     "коды — обычно за минуты, подписки и игры PlayStation — менеджером в часы работы 08:00–24:00 МСК"),
    ("time", "Игры, ключи, аккаунты и подписки, которые оформляет менеджер, — обычно до 60 минут в рабочее время, ежедневно 08:00–24:00 по Москве; ночные заказы — утром, самое позднее — за 24 часа.",
     "llms.txt",
     "Игры, ключи, аккаунты и подписки, которые оформляет менеджер, — обычно до 60 минут в рабочее время, ежедневно 08:00–24:00 по Москве; ночные заказы — утром, самое позднее — за 24 часа"),
    ("time", "Пополнение игровых аккаунтов по UID (Genshin Impact, Honkai: Star Rail) — обычно до 60 минут.",
     "llms.txt",
     "пополнение через официальный магазин игры, обычно до 60 минут"),
    ("time", "Срок выдачи выбранного товара указан в его карточке.",
     "oplata.html",
     "Срок выдачи выбранного товара смотрите в его карточке."),
    # --- как связаться
    ("contact", "Поддержка работает в Telegram @vensurel ежедневно.",
     "contact.html",
     "Поддержка в Telegram <a href=\"https://t.me/vensurel\" rel=\"noopener\">@vensurel</a> ежедневно"),
    ("contact", "Статус заказа — на странице заказа и в боте.",
     "contact.html",
     "статус заказа — на странице заказа и в боте"),
    ("contact", "Почта магазина: zamon@zamon.app.",
     "support.html",
     "E-mail: <a href=\"mailto:zamon@zamon.app\">zamon@zamon.app</a>"),
    ("contact", "Если на сайте не нашли ответ, можно написать в чат на сайте.",
     "support.html",
     "Не нашли ответ — напишите в чат на сайте"),
    ("contact", "Поддержка отвечает с 08:00 до 24:00 по Москве.",
     "support.html",
     "ответим с 08:00 до 24:00 по Москве"),
    ("contact", "Если платёж прошёл, а статус не изменился, откройте уже созданный заказ и напишите в его чат.",
     "oplata.html",
     "Откройте уже созданный заказ и напишите в его чат."),
]

def extra_facts(feed_date, categories):
    """Факты, которые подтверждаются самим фидом: дата данных и названия разделов.
    Возвращает список (текст, файл, цитата) в порядке id категорий."""
    result = [("Данные каталога собраны из фида магазина на %s." % feed_date[:10],
               "yandex-feed.xml", '<yml_catalog date="%s">' % feed_date)]
    for cid in sorted(categories, key=lambda c: (int(c) if c.isdigit() else 10 ** 6, c)):
        result.append(("В каталоге есть раздел «%s»." % categories[cid], "yandex-feed.xml",
                       '<category id="%s">%s</category>' % (cid, categories[cid])))
    return result


# Страницы сайта, на которые ссылается README (проверяются на существование в site-ro).
SITE_PAGES = [
    ("Как оплатить заказ", "oplata"),
    ("Как происходит выдача игры", "activation"),
    ("Поддержка и частые вопросы", "support"),
    ("Контакты", "contact"),
    ("Гарантия", "garantiya"),
    ("Возврат", "vozvrat"),
    ("Публичная оферта", "oferta"),
    ("О магазине", "about"),
    ("Отзывы покупателей", "otzyvy"),
]

# Разборы страниц подписок: короткий текст со страницы сервиса на сайте (что это и чем различаются тарифы).
# Файл data/subscription_guides.json обновляется вместе с текстами сайта; в каталог попадают только сервисы,
# страница которых есть в текущем фиде.
GUIDES_FILE = "subscription_guides.json"
GUIDES_SLUG = "razbory-podpisok"
GUIDES_TITLE = "Разборы подписок: чем различаются тарифы"

# Товары, которых нет в товарном фиде (он собран из страниц игр, подписок и карт): пополнения по логину, игровые
# подписки, аккаунты. Список написан вручную по страницам сайта, без цен; порядок строк — как в файле.
EXTRA_FILE = "extra_pages.json"
EXTRA_TITLE = "Пополнения, игровые подписки и аккаунты"

GROUP_TITLES = [
    ("who", "Кто такие ZAMON и что продают"),
    ("steps", "Как проходит покупка"),
    ("pay", "Способы оплаты"),
    ("time", "Сроки получения"),
    ("contact", "Как связаться"),
]


# ---------------------------------------------------------------------------
# Чтение фида
# ---------------------------------------------------------------------------
def read_feed_bytes(source):
    if re.match(r"^https?://", source, re.I):
        req = urllib.request.Request(source, headers={"User-Agent": "zamon-catalog-builder/1.0"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.read()
    with open(source, "rb") as fh:
        return fh.read()


def parse_price(text):
    text = (text or "").strip()
    if re.fullmatch(r"\d+", text):
        return int(text)
    try:
        value = float(text.replace(",", "."))
    except ValueError:
        raise SystemExit("Некорректная цена в фиде: %r" % text)
    return int(value) if value == int(value) else value


def platform_of(category_id, name):
    """Платформа или вид товара — из названия, как оно записано в фиде."""
    parts = name.split(" — ")
    if category_id in ("1", "2", "3", "4"):
        if len(parts) < 2:
            return ""
        tail = parts[-1].strip()
        tail = re.sub(r",\s*цифровая версия$", "", tail)
        tail = re.sub(r"^версия для\s+", "", tail)
        return tail
    if category_id == "5":
        if len(parts) < 2:
            return "Подписки и нейросети"
        return parts[-1].strip()
    # 6, 7: «Пополнение PlayStation Store — Бразилия» -> «Пополнение PlayStation Store»
    return parts[0].strip() if len(parts) >= 2 else name.strip()


def load_feed(source, min_offers):
    raw = read_feed_bytes(source)
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise SystemExit("Фид не разобрался как XML: %s" % exc)
    if root.tag != "yml_catalog":
        raise SystemExit("Корневой элемент фида — %r, ожидался yml_catalog" % root.tag)
    feed_date = root.get("date") or ""
    categories = {}
    for cat in root.iter("category"):
        categories[cat.get("id")] = (cat.text or "").strip()
    offers = list(root.iter("offer"))
    if len(offers) < min_offers:
        raise SystemExit("В фиде %d товаров, меньше порога %d — сборка остановлена" % (len(offers), min_offers))
    items = []
    seen = set()
    for off in offers:
        oid = off.get("id")
        if not oid or oid in seen:
            raise SystemExit("Пустой или повторный id товара: %r" % oid)
        seen.add(oid)

        def txt(tag):
            el = off.find(tag)
            return (el.text or "").strip() if el is not None and el.text else ""

        cid = txt("categoryId")
        if cid not in categories:
            raise SystemExit("Товар %s: неизвестная категория %r" % (oid, cid))
        name = txt("name")
        url = txt("url")
        if not name or not url:
            raise SystemExit("Товар %s: нет названия или адреса" % oid)
        items.append({
            "id": oid,
            "name": name,
            "category": categories[cid],
            "platform": platform_of(cid, name),
            "url": url,
            "price_rub_from": parse_price(txt("price")),
            "currency": txt("currencyId"),
            "available": (off.get("available", "true").strip().lower() == "true"),
            "updated_at": feed_date,
            "_cid": cid,
        })
    return feed_date, categories, items


# ---------------------------------------------------------------------------
# Сортировка и деление по буквам
# ---------------------------------------------------------------------------
def sort_name(name):
    decomposed = unicodedata.normalize("NFKD", name)
    base = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()
    i = 0
    while i < len(base) and not base[i].isalnum():
        i += 1
    return base[i:] if i < len(base) else base


def bucket_of(name):
    """(порядок, имя файла, подпись) корзины по первому знаку названия."""
    key = sort_name(name)
    ch = key[:1]
    if ch.isdigit():
        return (0, "0-9", "0–9")
    if "a" <= ch <= "z":
        return (1, ch, ch.upper())
    if "\u0400" <= ch <= "\u04ff":
        return (2, "kirillitsa", "Кириллица")
    return (3, "prochie", "Прочие")


def item_sort_key(item):
    return (item["_cid_order"], bucket_of(item["name"])[0], sort_name(item["name"]), item["name"], item["id"])


def md_escape(text):
    out = []
    for ch in text:
        if ch in "\\|*_[]<>`":
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


# ---------------------------------------------------------------------------
# Запись файлов (всегда LF, UTF-8, без BOM)
# ---------------------------------------------------------------------------
def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def clean_generated(out):
    """Удаляет только ранее собранные .md из catalog/ и пустые подпапки (чтобы не осталось лишнего)."""
    base = os.path.join(out, "catalog")
    if not os.path.isdir(base):
        return
    for dirpath, dirnames, filenames in os.walk(base, topdown=False):
        for fn in filenames:
            if fn.endswith(".md"):
                os.remove(os.path.join(dirpath, fn))
        if dirpath != base and not os.listdir(dirpath):
            os.rmdir(dirpath)


def table_header():
    return "| Товар | Платформа или вид | Страница на сайте |\n|---|---|---|\n"


def table_rows(items):
    lines = []
    for it in items:
        lines.append("| %s | %s | %s |" % (md_escape(it["name"]), md_escape(it["platform"]), it["url"]))
    return "\n".join(lines) + "\n"


def build_sections(out, feed_date, categories, items):
    """Пишет catalog/*.md. Возвращает список (id, название, slug, число, путь к файлу, разбит ли)."""
    date_short = feed_date[:10]
    by_cat = {}
    for it in items:
        by_cat.setdefault(it["_cid"], []).append(it)
    toc = []
    for cid in sorted(by_cat, key=lambda c: (int(c) if c.isdigit() else 10 ** 6, c)):
        rows = sorted(by_cat[cid], key=item_sort_key)
        title = categories[cid]
        slug = SECTION_SLUGS.get(cid, "razdel-%s" % cid)
        note = SECTION_NOTES.get(cid, "")
        head = "# %s\n\n" % title
        if note:
            head += "%s\n\n" % note
        head += "Товаров в разделе: %d. Данные фида на %s.\n\n" % (len(rows), date_short)
        split = len(rows) > LARGE_SECTION_ROWS
        if not split:
            nav = "[← README](../README.md) · данные: [catalog.json](../data/catalog.json), [catalog.csv](../data/catalog.csv)\n\n"
            write_text(os.path.join(out, "catalog", slug + ".md"), head + nav + table_header() + table_rows(rows))
        else:
            buckets = {}
            for it in rows:
                b = bucket_of(it["name"])
                buckets.setdefault(b, []).append(it)
            order = sorted(buckets)
            index = head + "[← README](../README.md) · данные: [catalog.json](../data/catalog.json), [catalog.csv](../data/catalog.csv)\n\n"
            index += "Раздел разбит по первой букве названия:\n\n| Буква | Товаров | Страница каталога |\n|---|---|---|\n"
            for b in order:
                index += "| %s | %d | [%s/%s.md](%s/%s.md) |\n" % (b[2], len(buckets[b]), slug, b[1], slug, b[1])
            write_text(os.path.join(out, "catalog", slug + ".md"), index)
            for b in order:
                sub = buckets[b]
                h = "# %s — %s\n\n" % (title, b[2])
                h += "Товаров на этой странице: %d. Данные фида на %s.\n\n" % (len(sub), date_short)
                h += "[← %s](../%s.md) · [README](../../README.md)\n\n" % (title, slug)
                write_text(os.path.join(out, "catalog", slug, b[1] + ".md"), h + table_header() + table_rows(sub))
        toc.append((cid, title, slug, len(rows), split))
    return toc


def load_guides(out, name=GUIDES_FILE):
    """Читает data/<name> — список {"page", "name", "summary"}. Нет файла — пустой список."""
    path = os.path.join(out, "data", name)
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as fh:
        rows = json.load(fh)
    result = []
    for row in rows:
        page, name, summary = (str(row.get(k) or "").strip() for k in ("page", "name", "summary"))
        if page and name and summary:
            result.append({"page": page, "name": name, "summary": " ".join(summary.split())})
    return result


def build_guides(out, feed_date, items, guides):
    """Пишет catalog/razbory-podpisok.md — по строке на сервис, страница которого есть в фиде.
    Возвращает число строк (0 — файл не пишется)."""
    urls = {it["url"] for it in items}
    rows = sorted((g for g in guides if SITE_URL + g["page"] in urls), key=lambda g: sort_name(g["name"]))
    if not rows:
        return 0
    text = "# %s\n\n" % GUIDES_TITLE
    text += ("Коротко о сервисах из раздела «Подписки и нейросети»: что это за сервис и чем различаются его тарифы. "
             "Полный разбор, вопросы и ответы и ссылки на официальные источники — на странице сервиса на сайте.\n\n")
    text += ("Сервисов: %d. Данные фида на %s. Актуальные цена и наличие указаны на странице сервиса.\n\n"
             % (len(rows), feed_date[:10]))
    text += "[← README](../README.md) · все подписки: [podpiski-i-neyroseti.md](podpiski-i-neyroseti.md)\n\n"
    text += "| Сервис | Коротко | Страница на сайте |\n|---|---|---|\n"
    for g in rows:
        text += "| %s | %s | %s%s |\n" % (md_escape(g["name"]), md_escape(g["summary"]), SITE_URL, g["page"])
    write_text(os.path.join(out, "catalog", GUIDES_SLUG + ".md"), text)
    return len(rows)


def build_data(out, items):
    records = []
    for it in items:
        records.append(dict((k, it[k]) for k in JSON_FIELDS))
    write_text(os.path.join(out, "data", "catalog.json"),
               json.dumps(records, ensure_ascii=False, indent=2) + "\n")
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(JSON_FIELDS)
    for rec in records:
        row = []
        for k in JSON_FIELDS:
            v = rec[k]
            if isinstance(v, bool):
                v = "true" if v else "false"
            row.append(v)
        writer.writerow(row)
    write_text(os.path.join(out, "data", "catalog.csv"), buf.getvalue())


def build_readme(out, feed_date, categories, toc, guides_count=0, extra_pages=()):
    date_short = feed_date[:10]
    groups = {}
    for key, text, _file, _quote in FACTS:
        groups.setdefault(key, []).append(text)
    L = []
    L.append("# ZAMON — открытый каталог цифровых товаров\n")
    L.append("Открытый каталог интернет-магазина ZAMON: названия товаров, платформы и адреса страниц на сайте. "
             "Магазин: %s\n" % SITE_URL)
    extra = extra_facts(feed_date, categories)
    L.append("%s Актуальные цена и наличие указаны на странице товара на сайте.\n" % extra[0][0])

    L.append("## %s\n" % dict(GROUP_TITLES)["who"])
    for t in groups.get("who", []):
        L.append("- %s" % t)
    for text, _file, _quote in extra[1:]:
        L.append("- %s" % text)
    L.append("")

    if extra_pages:
        L.append("## %s\n" % EXTRA_TITLE)
        L.append("Этих товаров нет в таблицах каталога ниже: он собран из товарного фида, а они в фид не входят. "
                 "Актуальные цена и наличие указаны на странице.\n")
        L.append("| Что | Коротко | Страница на сайте |")
        L.append("|---|---|---|")
        for row in extra_pages:
            L.append("| %s | %s | %s%s |" % (md_escape(row["name"]), md_escape(row["summary"]), SITE_URL, row["page"]))
        L.append("")

    L.append("## %s\n" % dict(GROUP_TITLES)["steps"])
    for i, t in enumerate(groups.get("steps", []), 1):
        L.append("%d. %s" % (i, t))
    L.append("")
    L.append("Что важно знать при покупке:\n")
    for t in groups.get("notes", []):
        L.append("- %s" % t)
    L.append("")
    L.append("## %s\n" % dict(GROUP_TITLES)["pay"])
    for t in groups.get("pay", []):
        L.append("- %s" % t)
    L.append("")
    L.append("## %s\n" % dict(GROUP_TITLES)["time"])
    for t in groups.get("time", []):
        L.append("- %s" % t)
    L.append("")
    L.append("## %s\n" % dict(GROUP_TITLES)["contact"])
    for t in groups.get("contact", []):
        L.append("- %s" % t)
    L.append("")
    L.append("Страницы сайта с подробностями:\n")
    for title, page in SITE_PAGES:
        L.append("- [%s](%s%s)" % (title, SITE_URL, page))
    L.append("")

    L.append("## Оглавление каталога\n")
    L.append("| Раздел | Товаров | Страница каталога |")
    L.append("|---|---|---|")
    for cid, title, slug, n, split in toc:
        L.append("| %s | %d | [catalog/%s.md](catalog/%s.md) |" % (title, n, slug, slug))
    L.append("")
    L.append("Все товары одним файлом: [data/catalog.json](data/catalog.json) и [data/catalog.csv](data/catalog.csv).\n")
    if guides_count:
        L.append("Разборы подписок — что это за сервис и чем различаются его тарифы: "
                 "[catalog/%s.md](catalog/%s.md), сервисов: %d.\n" % (GUIDES_SLUG, GUIDES_SLUG, guides_count))

    L.append("## Данные для программ\n")
    L.append("Файлы `data/catalog.json` и `data/catalog.csv` содержат все товары фида. Поля:\n")
    L.append("| Поле | Что это |")
    L.append("|---|---|")
    L.append("| `id` | код товара в фиде |")
    L.append("| `name` | название товара, как в фиде |")
    L.append("| `category` | раздел фида |")
    L.append("| `platform` | платформа или вид товара (из названия в фиде) |")
    L.append("| `url` | страница товара на сайте |")
    L.append("| `price_rub_from` | цена из фида на дату фида, в рублях |")
    L.append("| `currency` | код валюты, как в фиде (RUR — российский рубль) |")
    L.append("| `available` | признак наличия из фида |")
    L.append("| `updated_at` | дата и время фида, из которого собраны данные |")
    L.append("")
    L.append("Цена в этих файлах — значение из фида на указанную дату; актуальная цена и условия — на странице товара.\n")

    L.append("## Как собрать каталог заново\n")
    L.append("Нужен только Python 3 (стандартная библиотека):\n")
    L.append("```")
    L.append("python3 scripts/build_catalog.py путь/к/yandex-feed.xml")
    L.append("```\n")
    L.append("Вместо пути можно указать адрес фида. Результат зависит только от фида и файлов "
             "`data/subscription_guides.json` (короткие разборы подписок) и `data/extra_pages.json` (товары, которых "
             "нет в фиде): одинаковые входные данные дают одинаковые файлы.\n")
    write_text(os.path.join(out, "README.md"), "\n".join(L).rstrip("\n") + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Сборка открытого каталога ZAMON из yandex-feed.xml")
    ap.add_argument("feed", help="путь к yandex-feed.xml или http(s)-адрес")
    here = os.path.dirname(os.path.abspath(__file__))
    ap.add_argument("--out", default=os.path.dirname(here), help="папка, куда писать (по умолчанию корень репозитория)")
    ap.add_argument("--min-offers", type=int, default=1, help="остановить сборку, если товаров в фиде меньше")
    args = ap.parse_args(argv)

    feed_date, categories, items = load_feed(args.feed, args.min_offers)
    cid_order = {}
    for it in items:
        cid_order.setdefault(it["_cid"], int(it["_cid"]) if it["_cid"].isdigit() else 10 ** 6)
    for it in items:
        it["_cid_order"] = cid_order[it["_cid"]]
    items.sort(key=item_sort_key)

    out = os.path.abspath(args.out)
    clean_generated(out)
    toc = build_sections(out, feed_date, categories, items)
    build_data(out, items)
    guides_count = build_guides(out, feed_date, items, load_guides(out))
    build_readme(out, feed_date, categories, toc, guides_count, load_guides(out, EXTRA_FILE))
    print("Собрано товаров: %d; разделов: %d; папка: %s" % (len(items), len(toc), out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
