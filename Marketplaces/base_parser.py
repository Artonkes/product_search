import asyncio
import json
import logging
import os
import random
import re
from abc import ABC, abstractmethod
from pathlib import Path
from urllib.parse import quote_plus, urljoin

from playwright.async_api import async_playwright

logger = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)

STEALTH_JS = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
Object.defineProperty(navigator, 'languages', {get: () => ['ru-RU', 'ru', 'en-US', 'en']});
Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3, 4, 5]});
window.chrome = window.chrome || {runtime: {}};
"""

SESSIONS_DIR = Path(__file__).resolve().parent.parent / ".sessions"

_file_locks: dict[str, asyncio.Lock] = {}


def lock_for_file(path: str) -> asyncio.Lock:
    if path not in _file_locks:
        _file_locks[path] = asyncio.Lock()
    return _file_locks[path]


def proxy_from_env() -> dict | None:
    """PARSER_PROXY=http://host:port, PARSER_PROXY_USER, PARSER_PROXY_PASS"""
    server = os.getenv("PARSER_PROXY")
    if not server:
        return None
    proxy = {"server": server}
    if os.getenv("PARSER_PROXY_USER"):
        proxy["username"] = os.getenv("PARSER_PROXY_USER", "")
        proxy["password"] = os.getenv("PARSER_PROXY_PASS", "")
    return proxy


class BlockedError(Exception):
    """Сайт показал капчу / страницу блокировки."""


class BaseParser(ABC):
    market: str = ""
    base_url: str = ""
    search_url: str = ""
    card_selector: str = ""
    selectors: dict[str, str] = {}
    page_timeout_ms: int = 60000
    scroll_delay_ms: int = 1000

    # антибот
    blocked_url_markers: tuple[str, ...] = ("captcha", "antibot", "showcaptcha")
    blocked_markers: tuple[str, ...] = (
        "подтвердите, что вы не робот",
        "доступ ограничен",
        "вы не робот",
        "проверка безопасности",
        "подозрительная активность",
    )
    max_attempts: int = 3
    retry_base_delay_s: float = 60
    captcha_wait_s: float = 180  # сколько ждать ручного решения капчи (только headless=False)

    # окружение: PARSER_HEADLESS=1 для headless, PARSER_CHANNEL=chrome для настоящего Chrome
    headless: bool = os.getenv("PARSER_HEADLESS", "0") == "1"
    channel: str | None = os.getenv("PARSER_CHANNEL") or None

    def __init__(self, scroll_count, query, user_id, output_file=None):
        self.scroll_count = max(1, int(scroll_count))
        self.query = str(query).strip()
        self.user_id = user_id
        self.output_file = output_file or f"{user_id}_PRODUCTS_DATA.json"
        self.products: dict[str, dict] = {}
        self._warned_no_cards = False

    # ---------- сессия ----------
    @property
    def session_file(self) -> Path:
        return SESSIONS_DIR / f"{self.market}.json"

    def _drop_session(self) -> None:
        try:
            self.session_file.unlink(missing_ok=True)
        except OSError:
            pass

    async def save_session(self, context) -> None:
        SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
        await context.storage_state(path=str(self.session_file))

    # ---------- основной цикл ----------
    def build_search_url(self) -> str:
        return self.search_url.format(query=quote_plus(self.query))

    async def prepare_page(self, page) -> None:
        return None

    @abstractmethod
    async def parse_card(self, card) -> dict[str, str] | None:
        raise NotImplementedError

    async def parse(self) -> list[dict]:
        for attempt in range(1, self.max_attempts + 1):
            try:
                await self._run_once()
                break
            except BlockedError:
                logger.warning("%s: капча/блокировка (попытка %d/%d)", self.market, attempt, self.max_attempts)
                self._drop_session()
                if attempt < self.max_attempts:
                    delay = self.retry_base_delay_s * 2 ** (attempt - 1) + random.uniform(0, 10)
                    logger.info("%s: пауза %.0f с перед повтором", self.market, delay)
                    await asyncio.sleep(delay)
            except Exception:
                logger.exception("Ошибка парсинга %s", self.market)
                break
        logger.info("%s: собрано товаров — %d", self.market, len(self.products))
        return list(self.products.values())

    async def _run_once(self) -> None:
        async with async_playwright() as playwright:
            launch_kwargs: dict = {
                "headless": self.headless,
                "args": ["--disable-blink-features=AutomationControlled"],
            }
            if self.channel:
                launch_kwargs["channel"] = self.channel
            proxy = proxy_from_env()
            if proxy:
                launch_kwargs["proxy"] = proxy
            browser = await playwright.chromium.launch(**launch_kwargs)
            try:
                ctx_kwargs: dict = {
                    "locale": "ru-RU",
                    "timezone_id": "Europe/Moscow",
                    "viewport": {"width": 1366, "height": 768},
                    "extra_http_headers": {"Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8"},
                }
                if not self.channel:  # у настоящего Chrome свой, корректный UA
                    ctx_kwargs["user_agent"] = USER_AGENT
                if self.session_file.exists():
                    ctx_kwargs["storage_state"] = str(self.session_file)
                context = await browser.new_context(**ctx_kwargs)
                await context.add_init_script(STEALTH_JS)
                page = await context.new_page()

                response = await page.goto(
                    self.build_search_url(),
                    wait_until="domcontentloaded",
                    timeout=self.page_timeout_ms,
                )
                if response is None or response.status >= 400:
                    logger.warning(
                        "%s: страница недоступна (HTTP %s, %s)",
                        self.market,
                        response.status if response else "нет ответа",
                        page.url,
                    )
                await self.prepare_page(page)
                await self.wait_for_cards(page)
                await self.ensure_not_blocked(page)

                await self.collect_cards(page)
                for _ in range(self.scroll_count):
                    await self.human_scroll(page)
                    await self.collect_cards(page)

                await self.save_session(context)
            finally:
                await browser.close()

    # ---------- антибот ----------
    async def wait_for_cards(self, page, timeout_ms: int = 15000) -> None:
        try:
            await page.wait_for_selector(self.card_selector, timeout=timeout_ms)
        except Exception:
            pass

    async def is_blocked(self, page) -> bool:
        if any(marker in page.url.lower() for marker in self.blocked_url_markers):
            return True
        if await page.query_selector(self.card_selector):
            return False
        try:
            text = (await page.inner_text("body")).lower()
        except Exception:
            return False
        return any(marker in text for marker in self.blocked_markers)

    async def ensure_not_blocked(self, page) -> None:
        if not await self.is_blocked(page):
            return
        if self.headless:
            raise BlockedError
        logger.warning("%s: решите капчу вручную в окне браузера (жду до %d с)", self.market, self.captcha_wait_s)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.captcha_wait_s
        while loop.time() < deadline:
            await asyncio.sleep(2)
            if not await self.is_blocked(page):
                await self.wait_for_cards(page)
                return
        raise BlockedError

    async def human_scroll(self, page) -> None:
        await page.mouse.move(random.randint(200, 1100), random.randint(200, 600))
        total = random.randint(1200, 2200)
        done = 0
        while done < total:
            step = random.randint(250, 450)
            await page.mouse.wheel(0, step)
            done += step
            await page.wait_for_timeout(random.randint(80, 250))
        if random.random() < 0.25:  # иногда чуть вернуться вверх
            await page.mouse.wheel(0, -random.randint(150, 400))
            await page.wait_for_timeout(random.randint(300, 700))
        await page.wait_for_timeout(self.scroll_delay_ms + random.randint(0, 800))

    # ---------- разбор карточек ----------
    async def collect_cards(self, page) -> None:
        cards = await page.query_selector_all(self.card_selector)
        if not cards and not self._warned_no_cards:
            self._warned_no_cards = True
            logger.warning("%s: карточки не найдены по селектору %s", self.market, self.card_selector)
        for card in cards:
            try:
                product = await self.parse_card(card)
            except Exception:
                logger.exception("Ошибка разбора карточки %s", self.market)
                continue
            if product:
                await self.add_product(product)

    async def text(self, card, key: str, default: str) -> str:
        selector = self.selectors.get(key)
        if not selector:
            return default
        element = await card.query_selector(selector)
        if element is None:
            return default
        return (await element.inner_text()).strip() or default

    async def attribute(self, card, key: str, name: str, default: str) -> str:
        selector = self.selectors.get(key)
        if not selector:
            return default
        element = await card.query_selector(selector)
        if element is None:
            return default
        return (await element.get_attribute(name) or "").strip() or default

    @staticmethod
    def regex(text: str, pattern: str, default: str) -> str:
        match = re.search(pattern, text)
        return match.group(1).strip() if match else default

    def absolute_link(self, href: str, default: str = "Нет ссылки") -> str:
        if not href or href.startswith(("#", "javascript:", "Нет ссылки")):
            return default
        return urljoin(self.base_url, href).split("?")[0]  # без трекинговых параметров

    # ---------- сохранение ----------
    async def add_product(self, product: dict) -> None:
        link = product.get("product_link") or f"{self.market}:{product.get('product_name')}"
        if link in self.products:
            return
        self.products[link] = product
        await self.save_product(product)

    async def save_product(self, product: dict) -> None:
        path = Path(self.output_file)
        async with lock_for_file(str(path)):
            data = await asyncio.to_thread(self._read_products, path)
            if any(
                item.get("product_link") == product.get("product_link")
                and item.get("product_market") == product.get("product_market")
                for item in data
                if isinstance(item, dict)
            ):
                return
            data.append(product)
            await asyncio.to_thread(self._write_products, path, data)

    @staticmethod
    def _read_products(path: Path) -> list[dict]:
        try:
            with path.open("r", encoding="utf-8") as file:
                data = json.load(file)
                return data if isinstance(data, list) else []
        except (FileNotFoundError, json.JSONDecodeError):
            return []

    @staticmethod
    def _write_products(path: Path, data: list[dict]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=4)