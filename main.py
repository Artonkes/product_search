import asyncio
import logging
import random
from pathlib import Path

from functions import sort_products
from Marketplaces.ozon_pars import OzonPars
from Marketplaces.wildberries_pars import WbPars
from Marketplaces.yandexmarket_pars import YMPars

BASE_DIR = Path(__file__).resolve().parent
logger = logging.getLogger(__name__)
_search_done: dict[str, asyncio.Event] = {}
_search_state: dict[str, str] = {}


def register_search(user_id: str) -> None:
    user_id = str(user_id)
    _search_done[user_id] = asyncio.Event()
    _search_state[user_id] = "running"


def has_search(user_id: str) -> bool:
    return str(user_id) in _search_done


def get_search_state(user_id: str) -> str:
    return _search_state.get(str(user_id), "unknown")


async def wait_for_search(user_id: str, timeout: float = 180) -> bool:
    event = _search_done.get(str(user_id))
    if event is None:
        return True
    try:
        await asyncio.wait_for(event.wait(), timeout=timeout)
        return True
    except asyncio.TimeoutError:
        return False


async def main(pars_inp, scrolls, user_id):
    user_id = str(user_id)
    output_file = BASE_DIR / f"{user_id}_PRODUCTS_DATA.json"
    sorted_file = BASE_DIR / f"{user_id}_SORTED_PRODUCTS_DATA.json"
    done = _search_done.setdefault(user_id, asyncio.Event())
    _search_state[user_id] = "running"
    output_file.write_text("[]", encoding="utf-8")

    try:
        kwargs = dict(scroll_count=scrolls, query=pars_inp, user_id=user_id, output_file=str(output_file))
        parsers = [
            # OzonPars(**kwargs), 
            # WbPars(**kwargs), 
            YMPars(**kwargs)]

        for index, parser in enumerate(parsers):
            if index:
                await asyncio.sleep(random.uniform(5, 15))
            await parser.parse()

        await asyncio.to_thread(sort_products, input_file=str(output_file), output_file=str(sorted_file))
        _search_state[user_id] = "done"
    except Exception:
        logger.exception("Ошибка поиска %s", user_id)
        _search_state[user_id] = "error"
        raise
    finally:
        done.set()


if __name__ == "__main__":
    asyncio.run(main(pars_inp="Телефон", scrolls=5, user_id=0))