import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { mkdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

const root = resolve(process.cwd(), ".."),
  artifact = resolve(root, "artifacts/review-fixes");
mkdirSync(artifact, { recursive: true });
const accounts = JSON.parse(
  readFileSync(resolve(root, ".runtime/accounts.json"), "utf8"),
);
async function login(page: Page, tab: string, role = "admin") {
  const account = accounts.find((a: { role: string }) => a.role === role);
  await page.goto("/admin#" + tab);
  await page.getByLabel("Рабочая почта").fill(account.email);
  await page.getByLabel("Пароль", { exact: true }).fill(account.password);
  await page.getByRole("button", { name: "Войти в кабинет" }).click();
  await expect(
    page.getByRole("navigation", { name: "Разделы кабинета" }),
  ).toBeVisible();
}
function row(index: number, subject: string, status = "closed") {
  return {
    id: `00000000-0000-4000-8000-${String(index).padStart(12, "0")}`,
    customer_name: "Синтетический посетитель",
    subject,
    status,
    owner_id: null,
    updated_at: "2026-11-27T10:00:00Z",
    last_message: subject,
  };
}

test("review: queue server filters, cursor navigation and stale search responses", async ({
  page,
}) => {
  const target = row(999, "Старое ожидающее обращение", "waiting_for_manager");
  const newest = Array.from({ length: 50 }, (_, i) =>
    row(i + 1, `Завершённое обращение ${i + 1}`),
  );
  const requests: URL[] = [];
  let release!: () => void;
  const delayed = new Promise<void>((resolve) => {
    release = resolve;
  });
  // API/SQL semantics are tested against PostgreSQL in test_review_fixes.py.
  // Here deterministic responses exercise the browser's pagination/race handling.
  await page.route("**/api/staff/conversations?*", async (route) => {
    const url = new URL(route.request().url());
    requests.push(url);
    const q = url.searchParams.get("q");
    if (q === "stale") {
      await delayed;
      await route.fulfill({
        json: { items: [row(998, "УСТАРЕВШИЙ РЕЗУЛЬТАТ")], next_cursor: null },
      });
    } else if (q === "fresh") {
      await route.fulfill({
        json: { items: [row(997, "АКТУАЛЬНЫЙ РЕЗУЛЬТАТ")], next_cursor: null },
      });
    } else if (
      url.searchParams.get("filter") === "all" &&
      !q &&
      !url.searchParams.has("cursor")
    ) {
      await route.fulfill({
        json: {
          items: newest,
          next_cursor: "2026-11-27T10:00:00+00:00|" + newest[49].id,
        },
      });
    } else {
      await route.fulfill({ json: { items: [target], next_cursor: null } });
    }
  });
  await login(page, "inbox");
  await expect(page.locator(".queue-item")).toHaveCount(1);
  await expect(page.locator(".queue-item")).toContainText(target.subject);
  await page.getByRole("button", { name: "Все", exact: true }).click();
  await expect(page.locator(".queue-item")).toHaveCount(50);
  const pagination = page.getByRole("navigation", {
    name: "Страницы диалогов",
  });
  await pagination.getByRole("button", { name: "Далее", exact: true }).click();
  await expect(page.locator(".queue-item")).toHaveCount(1);
  await expect(page.locator(".queue-item")).toContainText(target.subject);
  await expect(pagination).toContainText("Страница 2");
  expect(requests.some((r) => r.searchParams.has("cursor"))).toBe(true);
  await pagination.getByRole("button", { name: "Назад", exact: true }).click();
  await expect(page.locator(".queue-item")).toHaveCount(50);
  await page.getByLabel("Поиск диалогов").fill("Старое");
  await expect(page.locator(".queue-item")).toHaveCount(1);
  expect(requests.at(-1)?.searchParams.get("q")).toBe("Старое");
  expect(requests.at(-1)?.searchParams.has("cursor")).toBe(false);
  await page.getByLabel("Поиск диалогов").fill("stale");
  await expect
    .poll(() => requests.some((r) => r.searchParams.get("q") === "stale"))
    .toBe(true);
  await page.getByLabel("Поиск диалогов").fill("fresh");
  await expect(page.locator(".queue-item")).toContainText(
    "АКТУАЛЬНЫЙ РЕЗУЛЬТАТ",
  );
  const oldResponse = page.waitForResponse(
    (r) => new URL(r.url()).searchParams.get("q") === "stale",
  );
  release();
  await oldResponse;
  await expect(page.locator(".queue-item")).toContainText(
    "АКТУАЛЬНЫЙ РЕЗУЛЬТАТ",
  );
  await expect(page.getByText("УСТАРЕВШИЙ РЕЗУЛЬТАТ")).toHaveCount(0);
  await page.setViewportSize({ width: 390, height: 844 });
  expect((await pagination.boundingBox())!.height).toBeLessThan(110);
  await expect
    .poll(() =>
      page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
    )
    .toBe(true);
  const axe = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .analyze();
  expect(axe.violations).toEqual([]);
  await page.screenshot({
    path: resolve(artifact, "queue-mobile.png"),
    fullPage: true,
  });
});

test("review: delivery recovery controls and manager permissions", async ({
  page,
  browser,
}) => {
  const item = {
    id: 9000001,
    conversation_id: row(999, "").id,
    channel: "web",
    attempts: 5,
    retry_generation: 3,
    last_error: "SyntheticTransportError",
    retryable: true,
  };
  let recovered = false;
  await page.route("**/api/staff/deliveries", (route) =>
    route.fulfill({
      json: { items: recovered ? [] : [item], next_before: null },
    }),
  );
  await page.route("**/api/staff/deliveries/9000001/retry", async (route) => {
    expect(route.request().method()).toBe("POST");
    expect(route.request().postDataJSON()).toEqual({ expected_generation: 3 });
    expect(route.request().headers()["x-csrf-token"]).toBeTruthy();
    recovered = true;
    await route.fulfill({ json: { ok: true } });
  });
  await login(page, "overview");
  const region = page.getByRole("region", { name: "Восстановление доставки" });
  await expect(
    region.getByRole("button", { name: "Повторить доставку 9000001" }),
  ).toBeEnabled();
  const axe = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .analyze();
  expect(axe.violations).toEqual([]);
  await region.scrollIntoViewIfNeeded();
  await page.screenshot({
    path: resolve(artifact, "delivery-recovery.png"),
    fullPage: true,
  });
  await region
    .getByRole("button", { name: "Повторить доставку 9000001" })
    .click();
  await expect(region.getByRole("status")).toHaveText(
    "Ошибок на этой странице нет.",
  );
  const context = await browser.newContext();
  try {
    const manager = await context.newPage();
    await manager.route("**/api/staff/deliveries", (route) =>
      route.fulfill({ json: { items: [item], next_before: null } }),
    );
    await login(manager, "overview", "manager");
    await expect(
      manager.getByRole("button", { name: "Повторить доставку 9000001" }),
    ).toBeDisabled();
  } finally {
    await context.close();
  }
});
