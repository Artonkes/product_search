import logging
import random
import re

from Marketplaces.base_parser import BaseParser

logger = logging.getLogger(__name__)


class YMPars(BaseParser):
    market = "YandexMarket"
    env_prefix = "YM"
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

    required_country = "RU"
    geolocation = {"latitude": 55.7558, "longitude": 37.6173}
    blocked_url_markers = ("captcha", "antibot", "showcaptcha", "smartcaptcha", "checkboxcaptcha")
    blocked_markers = (
        "подтвердите, что вы не робот",
        "не робот",
        "smartcaptcha",
        "подозрительная активность",
        "доступ ограничен",
    )
    proxy_markers = (
        "включён vpn",
        "включен vpn",
        "отключите vpn",
        "доступ из вашего региона",
    )
    recovery_attempts = 2
    max_attempts = 2
    retry_base_delay_s = 15
    captcha_wait_s = 45

    async def open_search(self, page) -> None:
        await page.goto(self.base_url, wait_until="domcontentloaded", timeout=self.page_timeout_ms)
        await page.wait_for_timeout(random.randint(1500, 3500))
        await self.human_move(page)
        await super().open_search(page)

    async def recover(self, page, attempt: int) -> None:
        await page.wait_for_timeout(random.randint(3000, 6000))
        if attempt >= 2:
            await page.goto(self.base_url, wait_until="domcontentloaded")
            await page.wait_for_timeout(random.randint(2000, 4000))
            await self.human_move(page)
            await page.goto(self.build_search_url(), wait_until="domcontentloaded", timeout=self.page_timeout_ms)
        else:
            await page.reload(wait_until="domcontentloaded")
        await page.wait_for_timeout(random.randint(1500, 3000))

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
