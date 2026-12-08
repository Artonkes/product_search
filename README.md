# Product Search

Сравнение цен товаров на Ozon, Wildberries и Яндекс Маркете.

## Запуск

```bash
uv sync
uv run uvicorn web:app --reload
```

## Фронтенд

Обычный HTML/CSS/JS без сборки: `static/index.html`, `static/css/style.css`, `static/js/main.js`.

- `/` — главная страница с запросом и фильтрами цены и рейтинга.
- `/results?user_id=...` — страница результатов, товары добавляются автоматически по мере парсинга.
