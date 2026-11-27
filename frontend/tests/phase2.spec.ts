import { test, expect, type Page } from "@playwright/test";
import { readFileSync, mkdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

const root = resolve(process.cwd(), "..");
const artifact = resolve(root, "artifacts/phase2");
const accounts = JSON.parse(
  readFileSync(resolve(root, ".runtime/accounts.json"), "utf8"),
);
mkdirSync(artifact, { recursive: true });

async function login(page: Page, role: string, tab: string) {
  const user = accounts.find((u: { role: string }) => u.role === role);
  await page.goto("/admin#" + tab);
  await page.getByLabel("Рабочая почта").fill(user.email);
  await page.getByLabel("Пароль", { exact: true }).fill(user.password);
  await page.getByRole("button", { name: "Войти в кабинет" }).click();
  await expect(page.getByLabel("Поиск каталога")).toBeVisible();
}

test("real catalog and knowledge: retrieval, provenance and protected UI", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const errors: string[] = [],
    external: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (r) => {
    if (!r.url().startsWith("http://127.0.0.1:21880")) external.push(r.url());
  });
  await login(page, "admin", "catalog");
  const current = await (
    await page.request.get("/api/staff/catalog/items/19574")
  ).json();
  await expect(page.locator(".offer-card")).toHaveCount(24);
  await page.getByLabel("Поиск каталога").fill("19574");
  await expect(page.locator(".offer-card")).toHaveCount(1);
  await expect(page.locator(".offer-price strong")).toHaveText(
    Number(current.price).toLocaleString("ru-RU", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }) + " ₽",
  );
  await page.locator(".offer-card").click();
  const drawer = page.getByRole("dialog", { name: "Предложение каталога" });
  await expect(
    drawer.getByRole("link", { name: "Открыть страницу продукта" }),
  ).toHaveAttribute(
    "href",
    "https://store.softline.ru/alt-n-technologies-ltd/-19574/",
  );
  await expect(page.getByLabel("Закрыть предложение")).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(
    drawer.getByRole("link", { name: "Открыть страницу продукта" }),
  ).toBeFocused();
  await page.screenshot({
    path: resolve(artifact, "offer-desktop.png"),
    fullPage: false,
  });
  await page.keyboard.press("Escape");
  await expect(drawer).toHaveCount(0);
  await page.getByLabel("Поиск каталога").fill("MDaemon Standard");
  await expect(
    page.getByText("Подходящих предложений не найдено"),
  ).toBeVisible();
  await page.getByLabel("Поиск каталога").fill("MDaemon");
  await expect(page.locator(".offer-card")).toHaveCount(24);
  await page.screenshot({
    path: resolve(artifact, "catalog-desktop.png"),
    fullPage: true,
  });
  await page
    .getByRole("combobox", { name: "Лицензия", exact: true })
    .selectOption("renewal");
  await expect(page.locator(".offer-license").first()).toHaveText("Продление");
  await page
    .getByRole("combobox", { name: "Лицензия", exact: true })
    .selectOption("");
  await page.getByLabel("Поиск каталога").fill("");
  await page
    .getByRole("combobox", { name: "Цена", exact: true })
    .selectOption("zero");
  await expect(page.locator(".offer-price strong").first()).toHaveText(
    "Цена уточняется",
  );
  await page.locator(".offer-card").first().click();
  await expect(
    drawer.getByText(
      "В исходнике указано 0.00. Это не означает бесплатный продукт.",
    ),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({
    path: resolve(artifact, "catalog-mobile.png"),
    fullPage: true,
  });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.setViewportSize({ width: 1440, height: 1000 });

  await page.getByRole("button", { name: "База знаний", exact: true }).click();
  await page.getByLabel("Поиск базы знаний").fill("скидка");
  await expect(
    page.locator(".knowledge-card").first().getByRole("heading"),
  ).toHaveText("Как получить скидку?");
  await expect(page.locator(".knowledge-card .scope-badge").first()).toHaveText(
    "Store · покупателям",
  );
  await page.screenshot({
    path: resolve(artifact, "knowledge-desktop.png"),
    fullPage: false,
  });
  await page.getByLabel("Область знаний").selectOption("lk");
  await page.getByLabel("Поиск базы знаний").fill("ключи");
  await expect(
    page.locator(".knowledge-card .knowledge-title").first(),
  ).toHaveText("Ключи и дистрибутивы");
  await page.getByRole("button", { name: "Источники и применимость" }).click();
  await expect(page.locator(".knowledge-source")).toHaveCount(31);
  const store = page
    .locator(".knowledge-source")
    .filter({ hasText: "Информация об оплате и доставке" });
  try {
    await store
      .getByRole("button", { name: "Исключить из поиска", exact: true })
      .click();
    await expect(
      store.getByRole("button", { name: "Вернуть в поиск" }),
    ).toBeVisible();
    const search = await page.request.get(
      "/api/staff/knowledge/search?product=store&q=скидка",
    );
    expect((await search.json()).total).toBe(0);
  } finally {
    await store.getByRole("button", { name: "Вернуть в поиск" }).click();
    await expect(
      store.getByRole("button", { name: "Исключить из поиска", exact: true }),
    ).toBeVisible();
  }
  await page.getByRole("button", { name: "Импорты", exact: true }).click();
  await expect(page.locator(".active-version")).toHaveCount(2);
  const before = await page.locator(".import-run").count();
  await page
    .locator(".import-source")
    .filter({ hasText: "Каталог товаров" })
    .getByRole("button", { name: "Загрузить снимок" })
    .click();
  await expect(page.locator(".import-run")).toHaveCount(before);
  await page.screenshot({
    path: resolve(artifact, "imports-desktop.png"),
    fullPage: true,
  });
  expect(errors).toEqual([]);
  expect(external).toEqual([]);
});

test("real source retrieval checks and manager read-only access", async ({
  page,
}) => {
  await login(page, "manager", "catalog");
  const checks: { product: string; q: string; path: string }[] = [
    { product: "store", q: "скидка", path: "#q8" },
    { product: "store", q: "оплатить заказ", path: "#q5" },
    { product: "store", q: "бухгалтерские документы", path: "#q7" },
    { product: "store", q: "возврат денежных средств", path: "#q15" },
    { product: "lk", q: "ключи", path: "/fulfillment" },
    { product: "lk", q: "продление лицензий", path: "/renewal" },
    { product: "lk", q: "закрывающие документы", path: "/closing-documents" },
    { product: "lk", q: "пробные лицензии", path: "/trial-license" },
    { product: "id", q: "восстановление пароля", path: "/password" },
    { product: "id", q: "удаление аккаунта", path: "/delete-user" },
  ];
  const results = [];
  for (const check of checks) {
    const response = await page.request.get(
      "/api/staff/knowledge/search?" +
        new URLSearchParams({ product: check.product, q: check.q, limit: "5" }),
    );
    expect(response.ok()).toBe(true);
    const data = await response.json();
    const urls = data.items.map((item: { url: string }) => item.url);
    results.push({ ...check, urls, total: data.total });
    expect(
      data.items.every(
        (item: { product: string }) => item.product === check.product,
      ),
    ).toBe(true);
    expect(
      urls.some((url: string) => url.includes(check.path)),
      JSON.stringify({ check, urls }),
    ).toBe(true);
  }
  writeFileSync(
    resolve(artifact, "retrieval-checks.json"),
    JSON.stringify(results, null, 2),
  );
  await page.getByRole("button", { name: "База знаний", exact: true }).click();
  await page.getByRole("button", { name: "Источники и применимость" }).click();
  await expect(page.locator(".knowledge-source")).toHaveCount(31);
  await expect(
    page.getByRole("button", { name: "Исключить из поиска", exact: true }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Импорты", exact: true }).click();
  await expect(
    page
      .getByRole("button", { name: "Загрузка доступна администратору" })
      .first(),
  ).toBeDisabled();
  await expect(
    page.getByRole("button", { name: "Сделать рабочей" }),
  ).toHaveCount(0);
});
