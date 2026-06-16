import os
import sys
import re
import json
import time
import random
import threading
import datetime
import subprocess
import requests

try:
    from bs4 import BeautifulSoup
except ImportError:
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "beautifulsoup4"])
    from bs4 import BeautifulSoup

import telebot

TOKEN = os.environ.get('PARTS_BOT_TOKEN')
if not TOKEN:
    raise SystemExit(
        "❌ Переменная окружения PARTS_BOT_TOKEN не задана.\n"
        "   Создайте бота через @BotFather и добавьте токен в переменные окружения."
    )

bot = telebot.TeleBot(TOKEN)

DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'parts_data.json')
data_lock = threading.Lock()

MAX_RESULTS_PER_SITE = 3
CHECK_INTERVAL_H = 1  # default check interval

UA_LIST = [
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) Gecko/20100101 Firefox/125.0',
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15',
]


def get_headers(lang: str = 'de') -> dict:
    lang_map = {
        'de': 'de-DE,de;q=0.9,en;q=0.7',
        'pl': 'pl-PL,pl;q=0.9,en;q=0.7',
    }
    return {
        'User-Agent': random.choice(UA_LIST),
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': lang_map.get(lang, lang_map['de']),
        'Accept-Encoding': 'gzip, deflate, br',
        'Connection': 'keep-alive',
    }


# ── Storage ───────────────────────────────────────────────────────────────────

def load_data() -> dict:
    try:
        with open(DATA_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_data(data: dict):
    with open(DATA_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def get_user(chat_id: str) -> dict:
    with data_lock:
        data = load_data()
        if chat_id not in data:
            data[chat_id] = {"parts": {}, "next_id": 1, "interval_h": CHECK_INTERVAL_H}
            save_data(data)
        return data[chat_id]


def save_user(chat_id: str, user: dict):
    with data_lock:
        data = load_data()
        data[chat_id] = user
        save_data(data)


# ── Scrapers ──────────────────────────────────────────────────────────────────

def scrape_ebay(query: str) -> list[dict]:
    results = []
    try:
        resp = requests.get(
            "https://www.ebay.de/sch/i.html",
            params={"_nkw": query, "_sacat": "6030", "_sop": "12"},
            headers=get_headers(),
            timeout=12,
        )
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.content, 'html.parser')
        for item in soup.select('.s-item')[:MAX_RESULTS_PER_SITE + 2]:
            title_el = item.select_one('.s-item__title')
            price_el = item.select_one('.s-item__price')
            link_el  = item.select_one('a.s-item__link')
            if not title_el or not link_el:
                continue
            title = title_el.get_text(strip=True)
            if "Shop on eBay" in title or "Mehr entdecken" in title:
                continue
            url = link_el.get('href', '').split('?')[0]
            price = price_el.get_text(strip=True) if price_el else "—"
            if url:
                results.append({"site": "eBay.de", "title": title[:120], "price": price, "url": url})
            if len(results) >= MAX_RESULTS_PER_SITE:
                break
    except Exception:
        pass
    return results


def scrape_autodoc(query: str) -> list[dict]:
    results = []
    try:
        resp = requests.get(
            "https://www.autodoc.de/search",
            params={"search": query, "pageindex": 1},
            headers=get_headers(),
            timeout=12,
        )
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.content, 'html.parser')
        selectors = [
            '[data-testid="product-card"]',
            '.listing-item',
            '.product-item',
            'article[class*="product"]',
        ]
        items = []
        for sel in selectors:
            items = soup.select(sel)
            if items:
                break
        for item in items[:MAX_RESULTS_PER_SITE]:
            title_el = item.select_one('h2, h3, [class*="title"], [class*="name"]')
            price_el = item.select_one('[class*="price"]')
            link_el  = item.select_one('a[href]')
            if not title_el or not link_el:
                continue
            title = title_el.get_text(strip=True)
            price = price_el.get_text(strip=True) if price_el else "—"
            href  = link_el.get('href', '')
            if href.startswith('/'):
                href = "https://www.autodoc.de" + href
            if href and title:
                results.append({"site": "Autodoc.de", "title": title[:120], "price": price, "url": href})
    except Exception:
        pass
    return results


def scrape_kfzteile24(query: str) -> list[dict]:
    results = []
    try:
        resp = requests.get(
            "https://www.kfzteile24.de/suche",
            params={"query": query},
            headers=get_headers(),
            timeout=12,
        )
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.content, 'html.parser')
        for item in soup.select('.product-item, [class*="product-card"], article')[:MAX_RESULTS_PER_SITE]:
            title_el = item.select_one('h2, h3, [class*="title"], [class*="name"]')
            price_el = item.select_one('[class*="price"]')
            link_el  = item.select_one('a[href]')
            if not title_el or not link_el:
                continue
            title = title_el.get_text(strip=True)
            price = price_el.get_text(strip=True) if price_el else "—"
            href  = link_el.get('href', '')
            if href.startswith('/'):
                href = "https://www.kfzteile24.de" + href
            if href and title:
                results.append({"site": "Kfzteile24.de", "title": title[:120], "price": price, "url": href})
    except Exception:
        pass
    return results


def scrape_autoteile_markt(query: str) -> list[dict]:
    results = []
    try:
        resp = requests.get(
            "https://www.autoteile-markt.de/search",
            params={"q": query},
            headers=get_headers(),
            timeout=12,
        )
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.content, 'html.parser')
        for item in soup.select('.product, [class*="product"], article')[:MAX_RESULTS_PER_SITE]:
            title_el = item.select_one('h2, h3, [class*="title"], [class*="name"]')
            price_el = item.select_one('[class*="price"]')
            link_el  = item.select_one('a[href]')
            if not title_el or not link_el:
                continue
            title = title_el.get_text(strip=True)
            price = price_el.get_text(strip=True) if price_el else "—"
            href  = link_el.get('href', '')
            if href.startswith('/'):
                href = "https://www.autoteile-markt.de" + href
            if href and title:
                results.append({"site": "Autoteile-Markt.de", "title": title[:120], "price": price, "url": href})
    except Exception:
        pass
    return results


def scrape_allegro(query: str) -> list[dict]:
    results = []
    try:
        resp = requests.get(
            "https://allegro.pl/listing",
            params={"string": query},
            headers=get_headers('pl'),
            timeout=12,
        )
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.content, 'html.parser')
        items = soup.select('article[data-role="offer"], [class*="mpof_ki"], article')
        for item in items[:MAX_RESULTS_PER_SITE + 3]:
            title_el = item.select_one('h2, a[class*="title"], [class*="name"], a[title]')
            price_el = item.select_one('[class*="price"], [data-testid="price"]')
            link_el  = item.select_one('a[href]')
            if not title_el or not link_el:
                continue
            title = title_el.get('title', '') or title_el.get_text(strip=True)
            if not title:
                continue
            price = price_el.get_text(strip=True) if price_el else "—"
            href  = link_el.get('href', '')
            if href and not href.startswith('http'):
                href = "https://allegro.pl" + href
            href = href.split('?')[0]
            if href and title:
                results.append({"site": "Allegro.pl", "title": title[:120], "price": price, "url": href})
            if len(results) >= MAX_RESULTS_PER_SITE:
                break
    except Exception:
        pass
    return results


def scrape_olx(query: str) -> list[dict]:
    results = []
    try:
        resp = requests.get(
            "https://www.olx.pl/motoryzacja/czesci-samochodowe/",
            params={"search[query]": query},
            headers=get_headers('pl'),
            timeout=12,
        )
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.content, 'html.parser')
        items = soup.select('[data-cy="l-card"], .offer-wrapper, article')
        for item in items[:MAX_RESULTS_PER_SITE + 3]:
            title_el = item.select_one('h6, h4, h3, [class*="title"]')
            price_el = item.select_one('[data-testid="ad-price"], [class*="price"]')
            link_el  = item.select_one('a[href]')
            if not title_el or not link_el:
                continue
            title = title_el.get_text(strip=True)
            if not title:
                continue
            price = price_el.get_text(strip=True) if price_el else "—"
            href  = link_el.get('href', '')
            if href and not href.startswith('http'):
                href = "https://www.olx.pl" + href
            href = href.split('?')[0]
            if href and title:
                results.append({"site": "OLX.pl", "title": title[:120], "price": price, "url": href})
            if len(results) >= MAX_RESULTS_PER_SITE:
                break
    except Exception:
        pass
    return results


def scrape_czescidobmw(query: str) -> list[dict]:
    results = []
    try:
        resp = requests.get(
            "https://czescidobmw.pl/",
            params={"search": query, "action": "search"},
            headers=get_headers('pl'),
            timeout=12,
        )
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.content, 'html.parser')
        items = soup.select('.product-item, .product-miniature, article, [class*="product"]')
        for item in items[:MAX_RESULTS_PER_SITE + 3]:
            title_el = item.select_one('h2, h3, h4, a[class*="product"], [class*="title"], [class*="name"]')
            price_el = item.select_one('[class*="price"]')
            link_el  = item.select_one('a[href]')
            if not title_el or not link_el:
                continue
            title = title_el.get_text(strip=True)
            if not title:
                continue
            price = price_el.get_text(strip=True) if price_el else "—"
            href  = link_el.get('href', '')
            if href and not href.startswith('http'):
                href = "https://czescidobmw.pl" + href
            if href and title:
                results.append({"site": "CzesciDoBMW.pl", "title": title[:120], "price": price, "url": href})
            if len(results) >= MAX_RESULTS_PER_SITE:
                break
    except Exception:
        pass
    return results


def scrape_bavariaparts(query: str) -> list[dict]:
    results = []
    try:
        resp = requests.get(
            "https://bavariaparts.pl/",
            params={"s": query},
            headers=get_headers('pl'),
            timeout=12,
        )
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.content, 'html.parser')
        items = soup.select('li.product, .product-small, .product')
        for item in items[:MAX_RESULTS_PER_SITE + 3]:
            title_el = item.select_one('.woocommerce-loop-product__title, h2, h3')
            price_el = item.select_one('.price, .woocommerce-Price-amount')
            link_el  = item.select_one('a[href]')
            if not title_el or not link_el:
                continue
            title = title_el.get_text(strip=True)
            if not title:
                continue
            price = price_el.get_text(strip=True) if price_el else "—"
            href  = link_el.get('href', '')
            if href and title:
                results.append({"site": "BavariaParts.pl", "title": title[:120], "price": price, "url": href})
            if len(results) >= MAX_RESULTS_PER_SITE:
                break
    except Exception:
        pass
    return results


def scrape_alpincars(query: str) -> list[dict]:
    results = []
    try:
        resp = requests.get(
            "https://alpincars.com/pl/szukaj",
            params={"phrase": query},
            headers=get_headers('pl'),
            timeout=12,
        )
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.content, 'html.parser')
        items = soup.select('.product-item, .product-miniature, article, [class*="product"]')
        for item in items[:MAX_RESULTS_PER_SITE + 3]:
            title_el = item.select_one('h2, h3, h4, .product-title, [class*="title"], [class*="name"]')
            price_el = item.select_one('[class*="price"], .price')
            link_el  = item.select_one('a[href]')
            if not title_el or not link_el:
                continue
            title = title_el.get_text(strip=True)
            if not title:
                continue
            price = price_el.get_text(strip=True) if price_el else "—"
            href  = link_el.get('href', '')
            if href and not href.startswith('http'):
                href = "https://alpincars.com" + href
            if href and title:
                results.append({"site": "AlpinCars.com", "title": title[:120], "price": price, "url": href})
            if len(results) >= MAX_RESULTS_PER_SITE:
                break
    except Exception:
        pass
    return results


def scrape_aspl(query: str) -> list[dict]:
    results = []
    try:
        resp = requests.get(
            "https://as-pl.com/en/search",
            params={"search": query, "controller": "search"},
            headers=get_headers('pl'),
            timeout=12,
        )
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.content, 'html.parser')
        items = soup.select('.product-miniature, .product-item, article, [class*="product"]')
        for item in items[:MAX_RESULTS_PER_SITE + 3]:
            title_el = item.select_one('h2, h3, .product-title, a[class*="product"], [class*="title"]')
            price_el = item.select_one('[class*="price"], .price')
            link_el  = item.select_one('a[href]')
            if not title_el or not link_el:
                continue
            title = title_el.get_text(strip=True)
            if not title:
                continue
            price = price_el.get_text(strip=True) if price_el else "—"
            href  = link_el.get('href', '')
            if href and not href.startswith('http'):
                href = "https://as-pl.com" + href
            if href and title:
                results.append({"site": "AS-PL.com", "title": title[:120], "price": price, "url": href})
            if len(results) >= MAX_RESULTS_PER_SITE:
                break
    except Exception:
        pass
    return results


SCRAPERS = [
    scrape_ebay,
    scrape_autodoc,
    scrape_kfzteile24,
    scrape_autoteile_markt,
    scrape_allegro,
    scrape_olx,
    scrape_czescidobmw,
    scrape_bavariaparts,
    scrape_alpincars,
    scrape_aspl,
]


def check_part(query: str) -> list[dict]:
    all_results = []
    for scraper in SCRAPERS:
        try:
            results = scraper(query)
            all_results.extend(results)
            time.sleep(1.5)
        except Exception:
            pass
    return all_results


# ── Formatting ────────────────────────────────────────────────────────────────

def fmt_result_block(r: dict) -> str:
    return (
        f"▪️ *{r['site']}*\n"
        f"  {r['title']}\n"
        f"  💰 {r['price']}\n"
        f"  🔗 {r['url']}"
    )


def fmt_check_results(results: list[dict], query: str) -> str:
    if not results:
        return f"🔍 *{query}*\n\nНичего не найдено на проверенных сайтах."
    by_site: dict[str, list] = {}
    for r in results:
        by_site.setdefault(r['site'], []).append(r)
    lines = [f"🔍 *{query}* — найдено {len(results)} предложений:\n"]
    for site, items in by_site.items():
        for item in items:
            lines.append(fmt_result_block(item))
    return "\n\n".join(lines)


# ── Notifications ─────────────────────────────────────────────────────────────

def send_new_results(chat_id: str, query: str, new_results: list[dict]):
    text = f"🆕 *Новые предложения по запросу:*\n_{query}_\n\n"
    text += "\n\n".join(fmt_result_block(r) for r in new_results[:5])
    try:
        bot.send_message(chat_id, text, parse_mode='Markdown', disable_web_page_preview=True)
    except Exception:
        pass


# ── Monitor loop ──────────────────────────────────────────────────────────────

def monitor_loop():
    while True:
        time.sleep(60)
        now = time.time()
        with data_lock:
            data = load_data()
        snapshot = {cid: dict(u) for cid, u in data.items()}

        for chat_id, user in snapshot.items():
            interval_s = user.get("interval_h", CHECK_INTERVAL_H) * 3600
            for part_id, part in list(user.get("parts", {}).items()):
                last_checked = part.get("last_checked") or 0
                if now - last_checked < interval_s:
                    continue

                query   = part["query"]
                results = check_part(query)
                seen    = set(part.get("seen_urls", []))
                new     = [r for r in results if r["url"] not in seen]

                with data_lock:
                    data2 = load_data()
                    if chat_id in data2 and part_id in data2[chat_id].get("parts", {}):
                        p = data2[chat_id]["parts"][part_id]
                        p["last_checked"]  = now
                        p["last_results"]  = results
                        p["seen_urls"]     = list(seen | {r["url"] for r in results})
                        save_data(data2)

                if new and last_checked > 0:
                    send_new_results(chat_id, query, new)


# ── Commands ──────────────────────────────────────────────────────────────────

@bot.message_handler(commands=['start'])
def start_cmd(message):
    chat_id = str(message.chat.id)
    get_user(chat_id)
    bot.reply_to(
        message,
        "🔧 *Поиск автозапчастей*\n\n"
        "Слежу за наличием запчастей на европейских и польских сайтах и уведомляю о новых предложениях.\n\n"
        "*Сайты:* eBay.de · Autodoc.de · Kfzteile24.de · Autoteile-Markt.de\n"
        "         Allegro.pl · OLX.pl · CzesciDoBMW.pl · BavariaParts.pl\n"
        "         AlpinCars.com · AS-PL.com\n\n"
        "/add BMW E46 Bremsscheibe — добавить запрос\n"
        "/list — список запросов\n"
        "/check — проверить сейчас\n"
        "/interval 2 — изменить интервал проверки\n"
        "/help — справка",
        parse_mode='Markdown',
    )


@bot.message_handler(commands=['help'])
def help_cmd(message):
    bot.reply_to(
        message,
        "🔧 *Команды:*\n\n"
        "/add <запрос> — добавить запчасть в список наблюдения\n"
        "  _Примеры:_\n"
        "  `/add BMW E46 Bremsscheibe vorne`\n"
        "  `/add 34116864547` — по OEM-номеру\n\n"
        "/list — все отслеживаемые запчасти\n"
        "/remove <id> — удалить запчасть\n"
        "/check — немедленная проверка всех запчастей\n"
        "/check <id> — проверить конкретную запчасть\n"
        "/interval <ч> — установить интервал автопроверки\n"
        "  _Примеры:_ `/interval 2` — раз в 2 часа · `/interval 0.5` — раз в 30 мин.\n\n"
        "*Сайты для поиска:*\n"
        "🇩🇪 eBay.de · Autodoc.de · Kfzteile24.de · Autoteile-Markt.de\n"
        "🇵🇱 Allegro.pl · OLX.pl · CzesciDoBMW.pl · BavariaParts.pl\n"
        "🇵🇱 AlpinCars.com · AS-PL.com\n\n"
        "Интервал автопроверки по умолчанию — 1 час. При появлении новых предложений придёт уведомление.",
        parse_mode='Markdown',
    )


@bot.message_handler(commands=['add'])
def add_cmd(message):
    chat_id = str(message.chat.id)
    query = message.text.partition(' ')[2].strip()
    if not query:
        bot.reply_to(
            message,
            "⚠️ Укажите запрос. Пример:\n`/add BMW E46 Bremsscheibe vorne`",
            parse_mode='Markdown',
        )
        return

    user    = get_user(chat_id)
    pid     = str(user["next_id"])
    user["next_id"] += 1
    user["parts"][pid] = {
        "id":           pid,
        "query":        query,
        "added_at":     time.time(),
        "last_checked": 0,
        "last_results": [],
        "seen_urls":    [],
    }
    save_user(chat_id, user)
    bot.reply_to(
        message,
        f"✅ Добавлено: *{query}*\n\nID: `{pid}` · Первая проверка — в течение минуты.",
        parse_mode='Markdown',
    )

    # Kick off immediate first check in background
    def first_check():
        results = check_part(query)
        with data_lock:
            data = load_data()
            if chat_id in data and pid in data[chat_id].get("parts", {}):
                p = data[chat_id]["parts"][pid]
                p["last_checked"] = time.time()
                p["last_results"] = results
                p["seen_urls"]    = [r["url"] for r in results]
                save_data(data)
        text = fmt_check_results(results, query)
        try:
            bot.send_message(chat_id, text, parse_mode='Markdown', disable_web_page_preview=True)
        except Exception:
            pass

    threading.Thread(target=first_check, daemon=True).start()


@bot.message_handler(commands=['list'])
def list_cmd(message):
    chat_id = str(message.chat.id)
    user    = get_user(chat_id)
    parts   = user.get("parts", {})

    if not parts:
        bot.reply_to(
            message,
            "📋 Список пуст.\n\nДобавьте запчасть:\n`/add BMW E46 Bremsscheibe`",
            parse_mode='Markdown',
        )
        return

    interval_h = user.get("interval_h", CHECK_INTERVAL_H)
    if interval_h == int(interval_h):
        interval_label = f"{int(interval_h)} ч."
    else:
        interval_label = f"{interval_h} ч. ({round(interval_h * 60)} мин.)"

    lines = [f"📋 *Отслеживаемые запчасти:*\n⏱ Интервал проверки: {interval_label}\n"]
    for pid, p in parts.items():
        lc = p.get("last_checked")
        if lc:
            lc_str = datetime.datetime.fromtimestamp(lc).strftime("%d.%m %H:%M")
            cnt    = len(p.get("last_results", []))
            status = f"✅ {cnt} предл. · {lc_str}"
        else:
            status = "⏳ ожидает проверки"
        lines.append(f"*{pid}.* {p['query']}\n   {status}")

    bot.reply_to(message, "\n\n".join(lines), parse_mode='Markdown')


@bot.message_handler(commands=['remove'])
def remove_cmd(message):
    chat_id = str(message.chat.id)
    pid     = message.text.partition(' ')[2].strip()

    if not pid:
        bot.reply_to(message, "⚠️ Укажите ID. Пример: `/remove 1`", parse_mode='Markdown')
        return

    user = get_user(chat_id)
    if pid not in user.get("parts", {}):
        bot.reply_to(message, f"❌ Запчасть с ID `{pid}` не найдена.", parse_mode='Markdown')
        return

    query = user["parts"][pid]["query"]
    del user["parts"][pid]
    save_user(chat_id, user)
    bot.reply_to(message, f"🗑 Удалено: *{query}*", parse_mode='Markdown')


@bot.message_handler(commands=['check'])
def check_cmd(message):
    chat_id    = str(message.chat.id)
    specific   = message.text.partition(' ')[2].strip()
    user       = get_user(chat_id)
    parts      = user.get("parts", {})

    if not parts:
        bot.reply_to(
            message,
            "📋 Список пуст. Добавьте запчасть: `/add BMW E46 Bremsscheibe`",
            parse_mode='Markdown',
        )
        return

    if specific:
        if specific not in parts:
            bot.reply_to(message, f"❌ Запчасть `{specific}` не найдена.", parse_mode='Markdown')
            return
        to_check = {specific: parts[specific]}
    else:
        to_check = parts

    eta = len(to_check) * 12
    bot.reply_to(
        message,
        f"🔍 Проверяю {len(to_check)} запрос(ов)… ~{eta} сек.",
    )

    def do_check():
        for pid, part in to_check.items():
            query   = part["query"]
            results = check_part(query)

            with data_lock:
                data = load_data()
                if chat_id in data and pid in data[chat_id].get("parts", {}):
                    p = data[chat_id]["parts"][pid]
                    seen = set(p.get("seen_urls", []))
                    p["last_checked"] = time.time()
                    p["last_results"] = results
                    p["seen_urls"]    = list(seen | {r["url"] for r in results})
                    save_data(data)

            text = fmt_check_results(results, query)
            try:
                bot.send_message(chat_id, text, parse_mode='Markdown', disable_web_page_preview=True)
            except Exception:
                pass
            time.sleep(1)

    threading.Thread(target=do_check, daemon=True).start()


@bot.message_handler(commands=['interval'])
def interval_cmd(message):
    chat_id = str(message.chat.id)
    arg = message.text.partition(' ')[2].strip()

    user = get_user(chat_id)

    if not arg:
        current = user.get("interval_h", CHECK_INTERVAL_H)
        bot.reply_to(
            message,
            f"⏱ Текущий интервал проверки: *{current} ч.*\n\n"
            "Чтобы изменить:\n"
            "`/interval 2` — каждые 2 часа\n"
            "`/interval 0.5` — каждые 30 минут",
            parse_mode='Markdown',
        )
        return

    try:
        hours = float(arg)
    except ValueError:
        bot.reply_to(
            message,
            "⚠️ Укажите число часов. Примеры:\n`/interval 2` — каждые 2 часа\n`/interval 0.5` — каждые 30 минут",
            parse_mode='Markdown',
        )
        return

    if hours < 0.1:
        bot.reply_to(message, "⚠️ Минимальный интервал — 0.1 ч (6 минут).", parse_mode='Markdown')
        return
    if hours > 24:
        bot.reply_to(message, "⚠️ Максимальный интервал — 24 часа.", parse_mode='Markdown')
        return

    user["interval_h"] = hours
    save_user(chat_id, user)

    if hours == int(hours):
        label = f"{int(hours)} ч."
    else:
        minutes = round(hours * 60)
        label = f"{hours} ч. ({minutes} мин.)"

    bot.reply_to(
        message,
        f"✅ Интервал проверки установлен: *{label}*",
        parse_mode='Markdown',
    )


@bot.message_handler(func=lambda m: True)
def fallback(message):
    bot.reply_to(message, "Используйте /help для справки.")


if __name__ == '__main__':
    print("🔧 Parts Bot запущен")
    threading.Thread(target=monitor_loop, daemon=True).start()
    bot.infinity_polling(timeout=30, long_polling_timeout=20)
