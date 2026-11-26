import json
import re
from pathlib import Path

_PRICE_PATTERN = re.compile(r"\d+(?:[.,]\d+)?")
_REVIEWS_PATTERN = re.compile(r"\d+")


def _to_float(value):
    if isinstance(value, (int, float)):
        return float(value)
    if not value:
        return None
    text = str(value).replace("\xa0", "").replace("\u202f", "").replace(" ", "").replace(",", ".")
    match = _PRICE_PATTERN.search(text)
    return float(match.group(0)) if match else None


def _to_int(value):
    if isinstance(value, (int, float)):
        return int(value)
    if not value:
        return 0
    match = _REVIEWS_PATTERN.search(str(value).replace("\xa0", "").replace(" ", ""))
    return int(match.group(0)) if match else 0


def sort_products(
    min_price=None,
    max_price=None,
    min_rating=None,
    max_rating=None,
    input_file="PRODUCTS_DATA.json",
    output_file="SORTED_PRODUCTS_DATA.json",
):
    try:
        with open(input_file, "r", encoding="utf-8") as file:
            products = json.load(file)
        if not isinstance(products, list):
            return []
    except (FileNotFoundError, json.JSONDecodeError) as error:
        print(f"Не удалось прочитать {input_file}: {error}")
        return []

    def passes_filters(product):
        price = _to_float(product.get("product_price"))
        stars = _to_float(product.get("product_stars"))
        if min_price is not None and (price is None or price < min_price):
            return None
        if max_price is not None and (price is None or price > max_price):
            return None
        if min_rating is not None and (stars is None or stars < min_rating):
            return None
        if max_rating is not None and (stars is not None and stars > max_rating):
            return None

        reviews = _to_int(product.get("product_reviews"))
        score = -1 / price if price and price > 0 else 0
        score += min(reviews, 1000) * 0.01
        score += (stars or 0) * 0.4
        return score

    seen = set()
    sorted_products = []
    for product in products:
        if not isinstance(product, dict):
            continue
        score = passes_filters(product)
        if score is None:
            continue
        link = product.get("product_link") or f"{product.get('product_market')}:{product.get('product_name')}"
        if link in seen:
            continue
        seen.add(link)
        sorted_products.append({**product, "score": score})

    sorted_products.sort(key=lambda item: item["score"], reverse=True)
    if output_file:
        Path(output_file).parent.mkdir(parents=True, exist_ok=True)
        with open(output_file, "w", encoding="utf-8") as file:
            json.dump(sorted_products, file, ensure_ascii=False, indent=4)
    return sorted_products


async def page_down(page, step=600, interval_ms=100, timeout_ms=5000):
    await page.evaluate(
        """async ({ step, interval, timeout }) => {
            const start = Date.now();
            await new Promise((resolve) => {
                const timer = setInterval(() => {
                    window.scrollBy(0, step);
                    const bottom = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2;
                    if (bottom || Date.now() - start >= timeout) {
                        clearInterval(timer);
                        resolve();
                    }
                }, interval);
            });
        }""",
        {"step": step, "interval": interval_ms, "timeout": timeout_ms},
    )
