import os
import re
import json
import requests
import unicodedata
from pathlib import Path
from bs4 import BeautifulSoup
from urllib.parse import urljoin

URL = "https://www.digimart.net/search?category12Id=359&keywordAnd=gibson+Tak+Matsumoto&x=21&y=23"

STATE_FILE = Path("state.json")

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")


def normalize(text):
    return unicodedata.normalize("NFKC", text).lower()


def notify(message):
    if not TOKEN or not CHAT_ID:
        raise RuntimeError("Telegram secrets are missing")

    try:
        response = requests.post(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage",
            data={
                "chat_id": CHAT_ID,
                "text": message,
                "disable_web_page_preview": True
            },
            timeout=30
        )
    except requests.RequestException:
        raise RuntimeError(
            "Telegram connection failed"
        ) from None

    if not response.ok or not response.json().get("ok"):
        raise RuntimeError("Telegram notification failed")


def fetch_items():
    response = requests.get(
        URL,
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=30
    )
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    blocks = soup.select(".itemSearchBlock")

    if not blocks:
        raise RuntimeError("No product blocks found")

    items = {}
    parsed = 0

    for block in blocks:
        links = block.select('a[href*="/DS"]')

        if not links:
            continue

        link = next(
            (a for a in links if a.get_text(strip=True)),
            links[0]
        )

        url = urljoin(URL, link["href"])
        match = re.search(r"DS\d+", url)

        if not match:
            continue

        parsed += 1
        item_id = match.group()

        text = block.get_text(" ", strip=True)
        title = link.get_text(" ", strip=True)
        title = title or text[:200]

        name = normalize(title)
        full_text = normalize(text)

        if "epiphone" in name or "エピフォン" in name:
            continue

        if not any(word in full_text for word in [
            "gibson", "ギブソン"
        ]):
            continue

        if not any(word in full_text for word in [
            "matsumoto", "松本孝弘", "松本"
        ]):
            continue

        pink = any(word in full_text for word in [
            "pink", "ピンク"
        ])

        price_node = block.select_one("p.price")

        price_text = (
            price_node.get_text(" ", strip=True)
            if price_node else "価格不明"
        )

        price_match = re.search(
            r"[¥￥]\s*([\d,]+)",
            unicodedata.normalize("NFKC", price_text)
        )

        price = (
            int(price_match.group(1).replace(",", ""))
            if price_match else None
        )

        order_node = block.select_one("p.order")

        status = (
            order_node.get_text(" ", strip=True)
            if order_node else "未標示"
        )

        items[item_id] = {
            "title": title,
            "text": text[:500],
            "url": url,
            "price": price,
            "price_text": price_text,
            "status": status,
            "pink": pink,
            "active": True
        }

    if parsed == 0:
        raise RuntimeError("No product IDs found")

    print(f"Products checked: {parsed}")
    print(f"Gibson Tak Matsumoto matches: {len(items)}")

    return items


def save_state(items):
    temp_file = STATE_FILE.with_suffix(".tmp")

    temp_file.write_text(
        json.dumps(
            items,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )

    temp_file.replace(STATE_FILE)


def main():
    first_run = not STATE_FILE.exists()

    previous = (
        json.loads(
            STATE_FILE.read_text(encoding="utf-8")
        )
        if not first_run else {}
    )

    current = fetch_items()

    if first_run:
        pink_count = sum(
            1 for item in current.values()
            if item["pink"]
        )

        notify(
            "🎸 Gibson Tak Matsumoto 監控啟動\n\n"
            "平台：Digimart\n"
            "範圍：全系列\n"
            "價格限制：無\n"
            f"目前符合商品：{len(current)} 件\n"
            f"Pink 相關商品：{pink_count} 件\n\n"
            "歷史資料初始化完成。"
        )

        save_state(current)
        print("Initial baseline saved")
        return

    updated = dict(previous)

    for item_id, item in current.items():
        old = previous.get(item_id)
        events = []

        if old is None:
            events.append("新商品上架")

        elif not old.get("active", True):
            events.append("商品重新出現")

        if old is not None:
            old_price = old.get("price")
            new_price = item["price"]

            if old_price != new_price:
                if old_price is None or new_price is None:
                    events.append("價格資訊變更")
                elif new_price < old_price:
                    events.append("商品降價")
                else:
                    events.append("商品漲價")

            elif old.get("price_text") != item["price_text"]:
                events.append("價格標示變更")

            if old.get("status") != item["status"]:
                events.append("販售狀態變更")

            if old.get("title") != item["title"]:
                events.append("商品名稱變更")

        if events:
            heading = (
                "🚨 PINK 相關商品通知 🚨"
                if item["pink"]
                else "🎸 Gibson Tak Matsumoto 通知"
            )

            old_price_text = (
                old.get("price_text", "未知")
                if old else "無"
            )

            old_status = (
                old.get("status", "未知")
                if old else "無"
            )

            message = (
                f"{heading}\n\n"
                f"事件：{'、'.join(events)}\n"
                f"商品：{item['title']}\n"
                f"目前價格：{item['price_text']}\n"
                f"先前價格：{old_price_text}\n"
                f"目前狀態：{item['status']}\n"
                f"先前狀態：{old_status}\n\n"
                f"{item['text']}\n\n"
                f"{item['url']}"
            )

            notify(message)
            print(f"Notification sent: {item_id}")

        updated[item_id] = item

    for item_id in previous:
        if item_id not in current:
            updated[item_id] = {
                **previous[item_id],
                "active": False
            }

    save_state(updated)

    print("Monitor completed successfully")


if __name__ == "__main__":
    main()
