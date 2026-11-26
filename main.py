import asyncio
import random
from pathlib import Path

from functions import sort_products
from Marketplaces.ozon_pars import OzonPars
from Marketplaces.wildberries_pars import WbPars
from Marketplaces.yandexmarket_pars import YMPars

BASE_DIR = Path(__file__).resolve().parent
_search_done: dict[str, asyncio.Event] = {}


def register_search(user_id: str) -> None:
    _search_done[str(user_id)] = asyncio.Event()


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
    output_file.write_text("[]", encoding="utf-8")

    try:
        kwargs = dict(scroll_count=scrolls, query=pars_inp, user_id=user_id, output_file=str(output_file))
        parsers = [OzonPars(**kwargs), WbPars(**kwargs), YMPars(**kwargs)]

        # Последовательно, а не через gather: три браузера с одного IP выглядят подозрительнее
        for index, parser in enumerate(parsers):
            if index:
                await asyncio.sleep(random.uniform(5, 15))
            await parser.parse()

        await asyncio.to_thread(sort_products, input_file=str(output_file), output_file=str(sorted_file))
    finally:
        done.set()


if __name__ == "__main__":
    asyncio.run(main(pars_inp="Телефон", scrolls=5, user_id=0))