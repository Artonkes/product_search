from Marketplaces.base_parser import BaseParser


class WbPars(BaseParser):
    market = "Wildberries"
    base_url = "https://www.wildberries.ru"
    search_url = "https://www.wildberries.ru/catalog/0/search.aspx?sort=popular&cardsize=big&search={query}"
    card_selector = ".product-card__wrapper, article.product-card"
    selectors = {
        "name": "a.product-card__link",
        "name_text": ".product-card__name",
        "photo": "img.j-thumbnail",
        "link": "a.product-card__link",
        "price": ".price__lower-price",
        "stars": "span.address-rate-mini",   # рейтинг
        "reviews": "span.product-card__count",  # число отзывов
    }
    scroll_delay_ms = 1000

    async def parse_card(self, card) -> dict[str, str] | None:
        link = self.absolute_link(await self.attribute(card, "link", "href", ""))
        if link == "Нет ссылки":
            return None

        name = await self.attribute(card, "name", "aria-label", "")
        if not name:
            name = (await self.text(card, "name_text", "")).lstrip("/ ").strip() or "Нет названия"

        return {
            "product_market": self.market,
            "product_name": name,
            "product_photo": await self.attribute(card, "photo", "src", "Нет картинки"),
            "product_link": link,
            "product_price": await self.text(card, "price", "Нет цены"),
            "product_stars": await self.text(card, "stars", "Нет рейтинга"),
            "product_reviews": await self.text(card, "reviews", "Нет отзывов"),
        }