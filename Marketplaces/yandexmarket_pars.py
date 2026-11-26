from Marketplaces.base_parser import BaseParser


class YMPars(BaseParser):
    market = "YandexMarket"
    base_url = "https://market.yandex.ru"
    search_url = "https://market.yandex.ru/search?text={query}"
    card_selector = 'div[data-baobab-name="productSnippet"]'
    selectors = {
        "name": 'span[itemprop="name"]',
        "photo": "img._3NzHh",
        "link": 'a[data-auto="snippet-link"]',
        "price": "span.ds-text_headline-5_bold",
        "reviews": "span.ds-text_lineClamp_1",
        "stars": 'span[class="ds-text ds-text_group_core ds-text_weight_bold ds-text_color_text-primary ds-text_typography_text ds-rating__value ds-text_text_tight ds-text_text_bold"]',
    }
    scroll_delay_ms = 1500

    async def parse_card(self, card) -> dict[str, str] | None:
        return {
            "product_market": self.market,
            "product_name": await self.text(card, "name", "Нет названия"),
            "product_photo": await self.attribute(card, "photo", "src", "Нет картинки"),
            "product_link": self.absolute_link(await self.attribute(card, "link", "href", "")),
            "product_price": await self.text(card, "price", "Нет цены"),
            "product_stars": await self.text(card, "stars", "Нет рейтинга"),
            "product_reviews": await self.text(card, "reviews", "Нет отзывов"),
        }
