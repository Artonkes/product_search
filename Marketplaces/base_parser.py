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


def proxy_from_env(prefix: str) -> dict | None:
    """
    Прокси для конкретного маркетплейса: OZON_PROXY / WB_PROXY / YM_PROXY
    (+ *_PROXY_USER, *_PROXY_PASS). Если не задан, используется общий PARSER_PROXY.
    Формат: http://host:port
    """

    def get(name: str) -> str | None:
        return os.getenv(f"{prefix}_{name}") or os.getenv(f"PARSER_{name}")

    server = get("PROXY")
    if not server:
        return None
    proxy = {"server": server}
    user = get("PROXY_USER")
    if user:
        proxy["username"] = user
        proxy["password"] = get("PROXY_PASS") or ""
    return proxy


class BlockedError(Exception):
    """Сайт показал капчу / страницу блокировки, обойти не удалось."""


class ProxyError(Exception):
    """Проблема в IP (не та страна, VPN-блокировка). Повторять бессмысленно."""


class BaseParser(ABC):
    market: str = ""
    env_prefix: str = "PARSER"
    base_url: str = ""
    search_url: str = ""
    card_selector: str = ""
    selectors: dict[str, str] = {}
    page_timeout_ms: int = 60000
    scroll_delay_ms: int = 1000

    # --- антибот (переопределяется в конкретных парсерах) ---
    required_country: str | None = None       # например "RU": проверим страну выходного IP
    blocked_url_markers: tuple[str, ...] = ("captcha", "antibot", "showcaptcha")
    blocked_markers: tuple[str, ...] = ()
    proxy_markers: tuple[str, ...] = ()       # тексты вида «отключите VPN» → ProxyError
    recovery_attempts: int = 3                # попытки обойти блок на месте (recover)
    max_attempts: int = 3                     # перезапуски браузера с новой сессией
    retry_base_delay_s: float = 60
    captcha_wait_s: float = 180               # ручное решение капчи (только при headless=False)
    geolocation: dict | None = None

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

    # ---------- хуки для конкретных парсеров ----------
    def build_search_url(self) -> str:
        return self.search_url.format(query=quote_plus(self.query))

    async def open_search(self, page) -> None:
        response = await page.goto(
            self.build_search_url(),
            wait_until="domcontentloaded",
            timeout=self.page_timeout_ms,
        )
        if response is None or response.status >= 400:
            logger.warning(
                "%s: страница вернула HTTP %s (%s)",
                self.market,
                response.status if response else "нет ответа",
                page.url,
            )

    async def prepare_page(self, page) -> None:
        return None

    async def recover(self, page, attempt: int) -> None:
        """Специфичный для площадки способ обойти блок. По умолчанию просто перезагрузка."""
        await page.wait_for_timeout(random.randint(3000, 6000))
        await page.reload(wait_until="domcontentloaded")

    @abstractmethod
    async def parse_card(self, card) -> dict[str, str] | None:
        raise NotImplementedError

    # ---------- основной цикл ----------
    async def parse(self) -> list[dict]:
        for attempt in range(1, self.max_attempts + 1):
            try:
                await self._run_once()
                break
            except ProxyError as exc:
                logger.error("%s: %s", self.market, exc)
                break
            except BlockedError:
                logger.warning("%s: блокировка (перезапуск %d/%d)", self.market, attempt, self.max_attempts)
                self._drop_session()
                if attempt < self.max_attempts:
                    delay = self.retry_base_delay_s * 2 ** (attempt - 1) + random.uniform(0, 10)
                    logger.info("%s: пауза %.0f с", self.market, delay)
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
                "args": ["--disable-blink-features=AutomationControlled", "--lang=ru-RU"],
            }
            if self.channel:
                launch_kwargs["channel"] = self.channel
            proxy = proxy_from_env(self.env_prefix)
            if proxy:
                launch_kwargs["proxy"] = proxy
            else:
                logger.warning("%s: прокси не задан, используется ваш реальный IP", self.market)
            browser = await playwright.chromium.launch(**launch_kwargs)
            try:
                ctx_kwargs: dict = {
                    "locale": "ru-RU",
                    "timezone_id": "Europe/Moscow",
                    "viewport": {"width": 1366, "height": 768},
                    "extra_http_headers": {"Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8"},
                }
                if self.geolocation:
                    ctx_kwargs["geolocation"] = self.geolocation
                    ctx_kwargs["permissions"] = ["geolocation"]
                if not self.channel:
                    ctx_kwargs["user_agent"] = USER_AGENT
                if self.session_file.exists():
                    ctx_kwargs["storage_state"] = str(self.session_file)
                context = await browser.new_context(**ctx_kwargs)
                await context.add_init_script(STEALTH_JS)

                await self.check_ip(context)

                page = await context.new_page()
                await self.open_search(page)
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
    async def check_ip(self, context) -> None:
        """Проверяем страну выходного IP (через тот же прокси, что и браузер)."""
        if not self.required_country or os.getenv("PARSER_SKIP_IP_CHECK") == "1":
            return
        page = await context.new_page()
        try:
            await page.goto("https://ipinfo.io/country", wait_until="domcontentloaded", timeout=20000)
            country = (await page.inner_text("body")).strip().upper()[:2]
        except Exception:
            logger.warning("%s: не удалось определить страну IP, продолжаю без проверки", self.market)
            return
        finally:
            await page.close()
        logger.info("%s: страна выходного IP — %s", self.market, country)
        if country != self.required_country:
            raise ProxyError(
                f"IP из страны {country}, а {self.market} ждёт {self.required_country}. "
                f"Задайте российский прокси: переменная {self.env_prefix}_PROXY (или PARSER_PROXY)."
            )

    async def wait_for_cards(self, page, timeout_ms: int = 15000) -> None:
        try:
            await page.wait_for_selector(self.card_selector, timeout=timeout_ms)
        except Exception:
            pass

    async def body_text(self, page) -> str:
        try:
            return (await page.inner_text("body")).lower()
        except Exception:
            return ""

    async def is_blocked(self, page) -> bool:
        if any(marker in page.url.lower() for marker in self.blocked_url_markers):
            return True
        if await page.query_selector(self.card_selector):
            return False
        text = await self.body_text(page)
        return any(marker in text for marker in self.blocked_markers + self.proxy_markers)

    async def ensure_not_blocked(self, page) -> None:
        for attempt in range(1, self.recovery_attempts + 1):
            if not await self.is_blocked(page):
                return
            text = await self.body_text(page)
            if any(marker in text for marker in self.proxy_markers):
                raise ProxyError(
                    f"{self.market} блокирует по IP (сообщение про VPN/регион). "
                    f"Нужен российский резидентный/мобильный прокси ({self.env_prefix}_PROXY)."
                )
            logger.warning("%s: блок, пробую обойти (%d/%d)", self.market, attempt, self.recovery_attempts)
            try:
                await self.recover(page, attempt)
            except ProxyError:
                raise
            except Exception:
                logger.exception("%s: ошибка в recover()", self.market)
            await self.wait_for_cards(page, 8000)

        if not await self.is_blocked(page):
            return
        if self.headless:
            raise BlockedError
        logger.warning("%s: решите капчу вручную в окне браузера (до %d с)", self.market, self.captcha_wait_s)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.captcha_wait_s
        while loop.time() < deadline:
            await asyncio.sleep(2)
            if not await self.is_blocked(page):
                await self.wait_for_cards(page)
                return
        raise BlockedError

    async def human_move(self, page) -> None:
        for _ in range(random.randint(2, 4)):
            await page.mouse.move(
                random.randint(100, 1200), random.randint(100, 650), steps=random.randint(8, 20)
            )
            await page.wait_for_timeout(random.randint(100, 400))

    async def human_scroll(self, page) -> None:
        await page.mouse.move(random.randint(200, 1100), random.randint(200, 600))
        total = random.randint(1200, 2200)
        done = 0
        while done < total:
            step = random.randint(250, 450)
            await page.mouse.wheel(0, step)
            done += step
            await page.wait_for_timeout(random.randint(80, 250))
        if random.random() < 0.25:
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
        return urljoin(self.base_url, href).split("?")[0]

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