import random

from Marketplaces.base_parser import BaseParser


class OzonPars(BaseParser):
    market = "Ozon"
    base_url = "https://www.ozon.ru"
    search_url = "https://www.ozon.ru"  # заходим на главную, поиск вводим как человек
    card_selector = ".tile-root"
    selectors = {
        "name": "span.tsBody500Medium",
        "photo": "img",
        "link": "a.tile-clickable-element, a[href*='/product/']",
        "price": "span.tsHeadline500Medium",
    }
    scroll_delay_ms = 1500
    blocked_markers = BaseParser.blocked_markers + ("antibot captcha", "доступ к сайту ограничен")

    async def prepare_page(self, page) -> None:
        await page.wait_for_timeout(random.randint(1500, 3500))
        search = page.get_by_placeholder("Искать на Ozon").first
        await search.click()
        await search.press_sequentially(self.query, delay=random.randint(60, 150))
        await page.wait_for_timeout(random.randint(300, 800))
        await search.press("Enter")
        await page.wait_for_load_state("domcontentloaded")

    async def parse_card(self, card) -> dict[str, str] | None:
        link = self.absolute_link(await self.attribute(card, "link", "href", ""))
        if link == "Нет ссылки":
            return None  # не товарная плитка (баннер и т.п.)

        # Классы рейтинга/отзывов у Ozon генерируются, поэтому берём их из текста карточки
        card_text = await card.inner_text()
        return {
            "product_market": self.market,
            "product_name": await self.text(card, "name", "Нет названия"),
            "product_photo": await self.attribute(card, "photo", "src", "Нет картинки"),
            "product_link": link,
            "product_price": await self.text(card, "price", "Нет цены"),
            "product_stars": self.regex(card_text, r"(?<![\d.,])([1-5][.,]\d)(?![\d])", "Нет рейтинга"),
            "product_reviews": self.regex(card_text, r"(\d[\d\s\u00a0]*)\s*отзыв", "Нет отзывов"),
        }