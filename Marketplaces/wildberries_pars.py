import logging
import random
import re

from Marketplaces.base_parser import BaseParser

logger = logging.getLogger(__name__)


class WbPars(BaseParser):
    """
    Антибот Wildberries (ошибка 498):
      WB отдаёт 498, когда у запроса нет валидного антибот-токена в cookies или IP
      вызывает подозрение. Что делаем:
        1. Проверяем, что IP российский (WB_PROXY), иначе 498 почти гарантирован.
        2. Ловим HTTP 498 у навигации и текст «Ошибка 498» на странице.
        3. recover(): ждём (JS-проверка может сама выдать токен) → «Обновить»/reload →
           если не помогло: прогрев через главную страницу и поиск через строку #searchInput.
        4. Сессия с токеном сохраняется и переиспользуется (см. .sessions/Wildberries.json).
    """

    market = "Wildberries"
    env_prefix = "WB"
    base_url = "https://www.wildberries.ru"
    search_url = "https://www.wildberries.ru/catalog/0/search.aspx?sort=popular&cardsize=big&search={query}"
    card_selector = ".product-card__wrapper, article.product-card"
    selectors = {
        "name": "a.product-card__link",
        "name_text": ".product-card__name",
        "photo": 'img[class="j-thumbnail"]',
        "link": "a.product-card__link",
        "price": ".price__lower-price",
        "stars": "span.address-rate-mini",
        "reviews": "span.product-card__count",
    }
    scroll_delay_ms = 1000

    required_country = "RU"
    geolocation = {"latitude": 55.7558, "longitude": 37.6173}
    blocked_markers = (
        "ошибка 498",
        "error 498",
        "подозрительная активность",
        "проверка безопасности",
        "проблема с подключением",
    )

    _nav_status: int | None = None

    async def open_search(self, page) -> None:
        def on_response(response) -> None:
            try:
                if response.request.is_navigation_request() and response.frame == page.main_frame:
                    self._nav_status = response.status
            except Exception:
                pass

        page.on("response", on_response)
        # прогрев: сначала главная, чтобы получить cookies и пройти JS-проверку
        await page.goto(self.base_url, wait_until="domcontentloaded", timeout=self.page_timeout_ms)
        await page.wait_for_timeout(random.randint(2500, 5000))
        await self.human_move(page)
        await super().open_search(page)

    async def is_blocked(self, page) -> bool:
        if await super().is_blocked(page):
            return True
        return self._nav_status == 498 and not await page.query_selector(self.card_selector)

    async def recover(self, page, attempt: int) -> None:
        # 1. подождать: проверка может завершиться сама
        await page.wait_for_timeout(random.randint(5000, 9000))
        if not await self.is_blocked(page):
            return
        # 2. «Обновить страницу» или reload
        button = page.get_by_role("button", name=re.compile("обновить|повторить", re.I)).first
        if await button.count():
            await button.click()
        else:
            await page.reload(wait_until="domcontentloaded")
        await page.wait_for_timeout(random.randint(3000, 6000))
        if not await self.is_blocked(page):
            return
        # 3. прогрев через главную и поиск как человек
        if attempt >= 2:
            self._nav_status = None
            await page.goto(self.base_url, wait_until="domcontentloaded")
            await page.wait_for_timeout(random.randint(4000, 7000))
            await self.human_move(page)
            search = page.locator("#searchInput").first
            try:
                await search.click(timeout=10000)
                await search.press_sequentially(self.query, delay=random.randint(60, 150))
                await page.wait_for_timeout(random.randint(300, 800))
                await search.press("Enter")
                await page.wait_for_load_state("domcontentloaded")
            except Exception:
                logger.warning("WB: строка поиска не найдена после прогрева")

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