const FILTER_KEYS = ["min_price", "max_price", "min_rating", "max_rating"];
const POLL_INTERVAL = 2500;

const elements = {
  home: document.getElementById("home-view"),
  results: document.getElementById("results-view"),
  searchForm: document.getElementById("search-form"),
  query: document.getElementById("query-input"),
  scrolls: document.getElementById("scrolls-input"),
  formError: document.getElementById("form-error"),
  searchButton: document.getElementById("search-button"),
  buttonLoader: document.querySelector(".button-loader"),
  filterForm: document.getElementById("filter-form"),
  resetFilters: document.getElementById("reset-filters"),
  sortSelect: document.getElementById("sort-select"),
  grid: document.getElementById("product-grid"),
  empty: document.getElementById("empty-state"),
  emptyText: document.getElementById("empty-text"),
  count: document.getElementById("results-count"),
  status: document.getElementById("status"),
  statusText: document.getElementById("status-text"),
  queryLabel: document.getElementById("results-query"),
};

const state = {
  userId: "",
  filters: {},
  products: [],
  renderedSignature: "",
  renderedKeys: new Set(),
  timer: null,
  unknownTicks: 0,
  stopped: false,
};

function byId(id) {
  return document.getElementById(id);
}

function readNumber(value) {
  if (value === "" || value === null || value === undefined) return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function filtersFromParams(params) {
  const filters = {};
  for (const key of FILTER_KEYS) {
    const value = readNumber(params.get(key));
    if (value !== null) filters[key] = value;
  }
  return filters;
}

function readFilters(inputs) {
  const filters = filtersFromParams(new URLSearchParams(inputs));
  if (
    filters.min_price !== null && filters.max_price !== null &&
    filters.min_price > filters.max_price
  ) {
    [filters.min_price, filters.max_price] = [filters.max_price, filters.min_price];
  }
  if (
    filters.min_rating !== null && filters.max_rating !== null &&
    filters.min_rating > filters.max_rating
  ) {
    [filters.min_rating, filters.max_rating] = [filters.max_rating, filters.min_rating];
  }
  return filters;
}

function currentFiltersFromForm() {
  return readFilters({
    min_price: byId("result-min-price").value,
    max_price: byId("result-max-price").value,
    min_rating: byId("result-min-rating").value,
    max_rating: byId("result-max-rating").value,
  });
}

function fillFilterInputs(filters) {
  for (const key of FILTER_KEYS) {
    const input = byId(`result-${key.replace("_", "-")}`);
    if (input) input.value = filters[key] ?? "";
  }
}

function filterParams(filters) {
  const params = new URLSearchParams();
  for (const key of FILTER_KEYS) {
    if (filters[key] !== undefined && filters[key] !== null) params.set(key, String(filters[key]));
  }
  return params;
}

function resultsUrl(userId, filters) {
  const params = new URLSearchParams({ user_id: userId });
  for (const [key, value] of filterParams(filters)) params.set(key, value);
  return `/results?${params.toString()}`;
}

function showView(name) {
  elements.home.hidden = name !== "home";
  elements.results.hidden = name !== "results";
}

function setStatus(kind, text) {
  elements.status.className = `status status-${kind}`;
  elements.statusText.textContent = text;
}

function normalizeNumber(value) {
  if (typeof value === "number") return value;
  const match = String(value ?? "").replace(/\u00a0|\u202f|\s/g, "").replace(",", ".").match(/\d+(?:\.\d+)?/);
  return match ? Number(match[0]) : 0;
}

function marketInfo(market) {
  const raw = String(market || "Маркетплейс");
  if (/wb|wildberries/i.test(raw)) return { label: "Wildberries", className: "market-wb" };
  if (/ozon/i.test(raw)) return { label: "Ozon", className: "market-ozon" };
  if (/yam|ym|яндекс/i.test(raw)) return { label: "Яндекс Маркет", className: "market-ym" };
  return { label: raw, className: "" };
}

function createCard(product, isBest) {
  const name = String(product.product_name || "Товар без названия");
  const photo = String(product.product_photo || "");
  const link = String(product.product_link || "");
  const market = marketInfo(product.product_market);

  const card = document.createElement("article");
  card.className = "product-card";
  if (isBest) card.classList.add("is-best");
  const key = link || `${product.product_market}:${name}`;
  if (!state.renderedKeys.has(key)) card.classList.add("is-new");

  const imageWrap = document.createElement("div");
  imageWrap.className = "product-image-wrap";
  if (photo && !/^нет/i.test(photo)) {
    const image = document.createElement("img");
    image.className = "product-image";
    image.src = photo;
    image.alt = name;
    image.loading = "lazy";
    image.addEventListener("error", () => {
      const fallback = document.createElement("div");
      fallback.className = "image-fallback";
      fallback.textContent = "Нет изображения";
      imageWrap.replaceChildren(fallback);
    });
    imageWrap.append(image);
  } else {
    const fallback = document.createElement("div");
    fallback.className = "image-fallback";
    fallback.textContent = "Нет изображения";
    imageWrap.append(fallback);
  }
  if (isBest) {
    const badge = document.createElement("span");
    badge.className = "best-badge";
    badge.textContent = "Лучший товар";
    imageWrap.append(badge);
  }
  card.append(imageWrap);

  const body = document.createElement("div");
  body.className = "product-body";

  const marketBadge = document.createElement("span");
  marketBadge.className = `product-market ${market.className}`.trim();
  marketBadge.textContent = market.label;
  body.append(marketBadge);

  const title = document.createElement("h3");
  title.className = "product-title";
  title.textContent = name;
  body.append(title);

  const price = document.createElement("p");
  price.className = "product-price";
  const rawPrice = String(product.product_price || "");
  price.textContent = rawPrice && !/^нет/i.test(rawPrice) ? rawPrice : "Цена не указана";
  body.append(price);

  const meta = document.createElement("div");
  meta.className = "product-meta";
  const rating = document.createElement("span");
  const rawRating = String(product.product_stars || "");
  rating.className = "rating";
  rating.textContent = rawRating && !/^нет/i.test(rawRating) ? `★ ${rawRating}` : "Рейтинг не указан";
  const reviews = document.createElement("span");
  const rawReviews = String(product.product_reviews || "");
  reviews.textContent = rawReviews && !/^нет/i.test(rawReviews) ? rawReviews : "Отзывов нет";
  meta.append(rating, reviews);
  body.append(meta);

  const productLink = document.createElement("a");
  productLink.className = "product-link";
  if (link && !/^нет/i.test(link)) {
    productLink.href = link;
    productLink.target = "_blank";
    productLink.rel = "noopener noreferrer";
    productLink.textContent = "Перейти к товару →";
  } else {
    productLink.setAttribute("aria-disabled", "true");
    productLink.textContent = "Ссылка недоступна";
  }
  body.append(productLink);

  card.append(body);
  return card;
}

function sortedProducts() {
  const mode = elements.sortSelect.value;
  const copy = [...state.products];
  if (mode === "price") copy.sort((a, b) => normalizeNumber(a.product_price) - normalizeNumber(b.product_price));
  if (mode === "rating") copy.sort((a, b) => normalizeNumber(b.product_stars) - normalizeNumber(a.product_stars));
  if (mode === "reviews") copy.sort((a, b) => normalizeNumber(b.product_reviews) - normalizeNumber(a.product_reviews));
  return copy;
}

function renderProducts() {
  const products = sortedProducts();
  const signature = products
    .map((product) => `${product.product_link || product.product_name}:${product.score ?? ""}`)
    .join("|") + `:${elements.sortSelect.value}`;

  elements.count.textContent = products.length
    ? `Показано ${products.length} товаров`
    : "Товаров пока нет";

  const finished = ["done", "error"].includes(elements.status.dataset.state);
  elements.empty.hidden = !(finished && products.length === 0);
  elements.grid.hidden = finished && products.length === 0;
  if (products.length === 0 && !finished) {
    state.renderedSignature = "";
    state.renderedKeys.clear();
    return;
  }
  if (signature === state.renderedSignature && products.length) return;

  const fragment = document.createDocumentFragment();
  products.forEach((product, index) => {
    fragment.append(createCard(product, index === 0 && elements.sortSelect.value === "score"));
  });
  elements.grid.replaceChildren(fragment);

  state.renderedSignature = signature;
  state.renderedKeys = new Set(
    products.map((product) => product.product_link || `${product.product_market}:${product.product_name}`)
  );
}

function renderSkeletons() {
  const fragment = document.createDocumentFragment();
  for (let index = 0; index < 4; index += 1) {
    const card = document.createElement("div");
    card.className = "product-card skeleton";
    card.innerHTML = '<div class="skeleton-block skeleton-image"></div>' +
      '<div class="skeleton-line short skeleton-block"></div>' +
      '<div class="skeleton-line skeleton-block"></div>' +
      '<div class="skeleton-line long skeleton-block"></div>';
    fragment.append(card);
  }
  elements.grid.replaceChildren(fragment);
  state.renderedSignature = "";
  state.renderedKeys.clear();
}

async function loadData() {
  const params = filterParams(state.filters);
  params.set("user_id", state.userId);

  try {
    const [statusResponse, productsResponse] = await Promise.all([
      fetch(`/api/status?user_id=${encodeURIComponent(state.userId)}`),
      fetch(`/api/products/live?${params.toString()}`),
    ]);
    if (!statusResponse.ok || !productsResponse.ok) throw new Error("Ошибка запроса");

    const info = await statusResponse.json();
    const products = await productsResponse.json();
    const status = info.state || "unknown";

    if (info.query) elements.queryLabel.textContent = `Запрос: «${info.query}»`;
    elements.status.dataset.state = status;

    if (status === "done") {
      setStatus("done", `Поиск завершён · ${products.length} товаров`);
    } else if (status === "error") {
      setStatus("error", "Ошибка поиска · показаны найденные товары");
    } else if (status === "running") {
      setStatus("running", `Ищем товары… найдено ${products.length}`);
    } else {
      state.unknownTicks += 1;
      setStatus("running", "Загружаем результаты…");
    }

    state.products = Array.isArray(products) ? products : [];
    renderProducts();

    if (status === "done" || status === "error") {
      stopPolling();
      return;
    }
    if (status === "unknown" && state.unknownTicks >= 3) {
      setStatus("error", "Не удалось получить статус поиска");
      elements.emptyText.textContent = "Обновите страницу или начните новый поиск.";
      stopPolling();
    }
  } catch (error) {
    console.error("Ошибка обновления товаров:", error);
    setStatus("running", "Нет связи с сервером, повторяем…");
  }
}

function stopPolling() {
  state.stopped = true;
  if (state.timer) clearTimeout(state.timer);
  state.timer = null;
}

function schedulePolling() {
  if (state.stopped) return;
  state.timer = setTimeout(async () => {
    await loadData();
    schedulePolling();
  }, POLL_INTERVAL);
}

function startResults(userId, filters) {
  state.userId = userId;
  state.filters = filters;
  state.unknownTicks = 0;
  state.stopped = false;
  fillFilterInputs(filters);
  showView("results");
  renderSkeletons();
  setStatus("running", "Запускаем поиск…");
  elements.empty.hidden = true;
  elements.grid.hidden = false;
  loadData();
  schedulePolling();
}

async function submitSearch(event) {
  event.preventDefault();
  const query = elements.query.value.trim();
  elements.formError.hidden = true;

  if (!query) {
    elements.formError.textContent = "Введите поисковый запрос";
    elements.formError.hidden = false;
    elements.query.focus();
    return;
  }

  const filters = readFilters({
    min_price: byId("min-price-input").value,
    max_price: byId("max-price-input").value,
    min_rating: byId("min-rating-input").value,
    max_rating: byId("max-rating-input").value,
  });

  elements.searchButton.disabled = true;
  elements.buttonLoader.hidden = false;
  elements.searchButton.querySelector(".button-text").textContent = "Запускаем поиск…";

  try {
    const response = await fetch("/api/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        input: query,
        scrolls: Number(elements.scrolls.value),
        ...filters,
      }),
    });
    if (!response.ok) {
      const details = await response.json().catch(() => ({}));
      throw new Error(details.detail || "Не удалось запустить поиск");
    }
    const data = await response.json();
    window.location.assign(resultsUrl(data.user_id, filters));
  } catch (error) {
    elements.formError.textContent = error.message || "Не удалось запустить поиск";
    elements.formError.hidden = false;
    elements.searchButton.disabled = false;
    elements.buttonLoader.hidden = true;
    elements.searchButton.querySelector(".button-text").textContent = "Найти лучший товар";
  }
}

function applyResultFilters(event) {
  event.preventDefault();
  state.filters = currentFiltersFromForm();
  const url = resultsUrl(state.userId, state.filters);
  window.history.replaceState({}, "", url);
  if (state.timer) clearTimeout(state.timer);
  state.timer = null;
  state.stopped = false;
  state.unknownTicks = 0;
  renderSkeletons();
  elements.empty.hidden = true;
  elements.grid.hidden = false;
  elements.status.dataset.state = "";
  setStatus("running", "Применяем фильтры…");
  loadData();
  schedulePolling();
}

function resetResultFilters() {
  fillFilterInputs({});
  applyResultFilters(new Event("submit"));
}

function init() {
  elements.searchForm.addEventListener("submit", submitSearch);
  elements.filterForm.addEventListener("submit", applyResultFilters);
  elements.resetFilters.addEventListener("click", resetResultFilters);
  elements.sortSelect.addEventListener("change", renderProducts);

  const params = new URLSearchParams(window.location.search);
  const userId = params.get("user_id");
  if (userId && window.location.pathname !== "/results") {
    window.history.replaceState({}, "", resultsUrl(userId, filtersFromParams(params)));
  }
  if (window.location.pathname === "/results" && userId) {
    startResults(userId, filtersFromParams(params));
  } else {
    showView("home");
  }
}

init();
