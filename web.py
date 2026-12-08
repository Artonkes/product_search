import asyncio
import json
import re
import uuid
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from functions import sort_products
from main import get_search_state, main, register_search, wait_for_search
from Marketplaces.base_parser import lock_for_file

BASE_DIR = Path(__file__).resolve().parent
USER_ID_PATTERN = re.compile(r"^[0-9a-fA-F-]{36}$")
FILTER_FIELDS = ("min_price", "max_price", "min_rating", "max_rating")

app = FastAPI(title="Deshovka")
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")


def validate_user_id(user_id: str) -> str:
    if not USER_ID_PATTERN.fullmatch(user_id):
        raise HTTPException(status_code=400, detail="Некорректный user_id")
    return user_id


def request_path(user_id: str) -> Path:
    return BASE_DIR / f"{user_id}_запрос.json"


def products_path(user_id: str) -> Path:
    return BASE_DIR / f"{user_id}_PRODUCTS_DATA.json"


def sorted_path(user_id: str) -> Path:
    return BASE_DIR / f"{user_id}_SORTED_PRODUCTS_DATA.json"


def save_request_data(user_id: str, query: str, scrolls: int) -> dict:
    data = {
        "user_id": user_id,
        "input_value": query,
        "scrolls": scrolls,
    }
    request_path(user_id).write_text(
        json.dumps(data, ensure_ascii=False, indent=4), encoding="utf-8"
    )
    return data


def get_user_request(user_id: str) -> dict | None:
    try:
        data = json.loads(request_path(user_id).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (FileNotFoundError, json.JSONDecodeError):
        return None


async def run_async_task(query: str, scrolls: int, user_id: str) -> None:
    save_request_data(user_id, query, scrolls)
    await main(pars_inp=query, scrolls=scrolls, user_id=user_id)


def normalize_scrolls(value) -> int:
    try:
        scrolls = int(value)
    except (TypeError, ValueError):
        return 5
    return min(20, max(1, scrolls))


def build_filters(min_price, max_price, min_rating, max_rating) -> dict:
    return {
        "min_price": min_price,
        "max_price": max_price,
        "min_rating": min_rating,
        "max_rating": max_rating,
    }


async def sort_saved_products(path: Path, filters: dict) -> list[dict]:
    if not path.exists():
        return []
    async with lock_for_file(str(path)):
        return await asyncio.to_thread(
            sort_products,
            min_price=filters["min_price"],
            max_price=filters["max_price"],
            min_rating=filters["min_rating"],
            max_rating=filters["max_rating"],
            input_file=str(path),
            output_file=None,
        )


def launch_search(background_tasks: BackgroundTasks, query: str, scrolls) -> str:
    user_id = str(uuid.uuid4())
    register_search(user_id)
    background_tasks.add_task(run_async_task, query, normalize_scrolls(scrolls), user_id)
    return user_id


async def wait_for_file(path: Path, timeout: float = 30) -> bool:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not path.exists():
        if loop.time() >= deadline:
            return False
        await asyncio.sleep(0.5)
    return True


async def load_products(user_id: str, filters: dict) -> list[dict]:
    path = products_path(user_id)
    await wait_for_search(user_id)
    if not await wait_for_file(path):
        return []
    return await sort_saved_products(path, filters)


@app.get("/")
async def home():
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.get("/results")
async def results():
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.post("/")
async def start_search(request: Request, background_tasks: BackgroundTasks):
    form = await request.form()
    query = str(form.get("input", "")).strip()
    if not query:
        raise HTTPException(status_code=400, detail="Введите поисковый запрос")

    user_id = launch_search(background_tasks, query, form.get("scrolls", 5))
    params = {"user_id": user_id}
    for field in FILTER_FIELDS:
        value = str(form.get(field, "")).strip()
        if value:
            params[field] = value
    url = request.url_for("results").include_query_params(**params)
    return RedirectResponse(url=str(url), status_code=303)


@app.post("/api/search")
async def api_search(request: Request, background_tasks: BackgroundTasks):
    payload = await request.json()
    query = str(payload.get("input", "")).strip()
    if not query:
        raise HTTPException(status_code=400, detail="Введите поисковый запрос")

    user_id = launch_search(background_tasks, query, payload.get("scrolls", 5))
    return {"user_id": user_id, "query": query, "scrolls": normalize_scrolls(payload.get("scrolls", 5))}


@app.get("/products")
async def products(
    request: Request,
    user_id: str,
    min_price: float | None = None,
    max_price: float | None = None,
    min_rating: float | None = None,
    max_rating: float | None = None,
):
    validate_user_id(user_id)
    params = {"user_id": user_id}
    filters = build_filters(min_price, max_price, min_rating, max_rating)
    for field, value in filters.items():
        if value is not None:
            params[field] = value
    url = request.url_for("results").include_query_params(**params)
    return RedirectResponse(url=str(url), status_code=303)


@app.get("/api/status")
async def search_status(user_id: str):
    validate_user_id(user_id)
    request_data = get_user_request(user_id) or {}
    return {
        "state": get_search_state(user_id),
        "query": request_data.get("input_value", ""),
        "scrolls": request_data.get("scrolls", 0),
    }


@app.get("/api/products/live")
async def get_live_products(
    user_id: str,
    min_price: float | None = None,
    max_price: float | None = None,
    min_rating: float | None = None,
    max_rating: float | None = None,
):
    validate_user_id(user_id)
    filters = build_filters(min_price, max_price, min_rating, max_rating)
    return JSONResponse(await sort_saved_products(products_path(user_id), filters))


@app.get("/api/products")
async def get_products(
    user_id: str,
    min_price: float | None = None,
    max_price: float | None = None,
    min_rating: float | None = None,
    max_rating: float | None = None,
):
    validate_user_id(user_id)
    filters = build_filters(min_price, max_price, min_rating, max_rating)
    data = await load_products(user_id, filters)
    return JSONResponse(data)


@app.get("/about")
async def about(request: Request):
    return RedirectResponse(url=f"{request.url_for('home')}#about", status_code=303)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
