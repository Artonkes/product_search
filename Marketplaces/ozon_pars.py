import logging
import random

from Marketplaces.base_parser import BaseParser

logger = logging.getLogger(__name__)


class OzonPars(BaseParser):
    """
    Антибот Ozon:
      1. IP: Ozon режет не-российские и VPN/дата-центр адреса ("отключите VPN").
         Лечится только российским резидентным/мобильным прокси (OZON_PROXY).
         Страна IP проверяется на старте, и при несовпадении парсер сразу сообщает причину.
      2. JS-проверка браузера ("Подождите", "Доступ ограничен"): ждём, жмём «Обновить»,
         перезагружаем, при повторе возвращаемся на главную и ищем заново как человек.
      3. Заходим на главную и вводим запрос в строку поиска, а не открываем URL поиска.
    """

    market = "Ozon"
    env_prefix = "OZON"
    base_url = "https://www.ozon.ru"
    search_url = "https://www.ozon.ru"
    card_selector = ".tile-root"
    selectors = {
        "name": "span.tsBody500Medium",
        "photo": "img",
        "link": "a.tile-clickable-element, a[href*='/product/']",
        "price": "span.tsHeadline500Medium",
    }
    scroll_delay_ms = 1500

    required_country = "RU"
    geolocation = {"latitude": 55.7558, "longitude": 37.6173}
    blocked_markers = (
        "доступ ограничен",
        "antibot captcha",
        "подтвердите, что вы не робот",
        "проверка браузера",
        "подождите",
    )
    proxy_markers = ("vpn", "впн")
    recovery_attempts = 3

    _searched = False

    async def open_search(self, page) -> None:
        self._searched = False
        await super().open_search(page)
        await page.wait_for_timeout(random.randint(2000, 4000))
        await self.human_move(page)

    async def prepare_page(self, page) -> None:
        search = page.get_by_placeholder("Искать на Ozon").first
        try:
            await search.wait_for(timeout=15000)
        except Exception:
            return  # скорее всего страница блокировки, дальше разберётся ensure_not_blocked
        await search.click()
        await search.press_sequentially(self.query, delay=random.randint(60, 150))
        await page.wait_for_timeout(random.randint(300, 800))
        await search.press("Enter")
        await page.wait_for_load_state("domcontentloaded")
        self._searched = True

    async def recover(self, page, attempt: int) -> None:
        # 1. даём JS-проверке самой завершиться
        await page.wait_for_timeout(random.randint(5000, 9000))
        if not await self.is_blocked(page):
            return
        # 2. кнопка «Обновить» / «Попробовать снова» или обычная перезагрузка
        clicked = False
        for label in ("Обновить", "Попробовать", "Повторить"):
            button = page.get_by_role("button", name=label).first
            if await button.count():
                await button.click()
                clicked = True
                break
        if not clicked:
            await page.reload(wait_until="domcontentloaded")
        await page.wait_for_timeout(random.randint(3000, 6000))
        # 3. со второй попытки: заново с главной
        if attempt >= 2 and await self.is_blocked(page):
            await page.goto(self.base_url, wait_until="domcontentloaded")
            await page.wait_for_timeout(random.randint(3000, 6000))
            await self.human_move(page)
            self._searched = False
        if not self._searched:
            await self.prepare_page(page)

    async def parse_card(self, card) -> dict[str, str] | None:
        link = self.absolute_link(await self.attribute(card, "link", "href", ""))
        if link == "Нет ссылки":
            return None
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