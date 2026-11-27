import { test, expect, type Page } from "@playwright/test";
import { readFileSync, mkdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { execFileSync } from "node:child_process";
import AxeBuilder from "@axe-core/playwright";

const root = resolve(process.cwd(), "..");
const artifact = resolve(root, "artifacts/phase4");
const accounts = JSON.parse(
  readFileSync(resolve(root, ".runtime/accounts.json"), "utf8"),
);
mkdirSync(artifact, { recursive: true });
async function login(page: Page, role = "admin", tab = "integrations") {
  const account = accounts.find((a: { role: string }) => a.role === role);
  await page.goto("http://127.0.0.1:21880/admin#" + tab);
  await page.getByLabel("Рабочая почта").fill(account.email);
  await page.getByLabel("Пароль", { exact: true }).fill(account.password);
  await page.getByRole("button", { name: "Войти в кабинет" }).click();
  await expect(
    page.getByRole("navigation", { name: "Разделы кабинета" }),
  ).toBeVisible();
}
function control(mode: string) {
  execFileSync("python3", [resolve(root, "scripts/agent.py"), mode], {
    cwd: root,
    stdio: "pipe",
  });
}

test("widget: two origins, blocked third-party cookies, durable chat and origin isolation", async ({
  browser,
  page,
}) => {
  const clients = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
  });
  const a = await clients.newPage(),
    b = await clients.newPage();
  const errors: string[] = [],
    cookieHeaders: string[] = [];
  for (const p of [a, b]) {
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("request", (r) => {
      if (r.url().includes("/api/widget/")) {
        const headers = r.headers();
        if (headers.cookie) cookieHeaders.push(headers.cookie);
        expect(r.url()).not.toContain("token=");
      }
    });
    const cdp = await clients.newCDPSession(p);
    await cdp.send("Network.enable");
    await cdp.send("Network.setCookieControls", {
      enableThirdPartyCookieRestriction: true,
      disableThirdPartyCookieMetadata: true,
      disableThirdPartyCookieHeuristics: true,
    });
  }
  await login(page);
  await expect(
    page.getByRole("heading", { name: "Точки связи с клиентом" }),
  ).toBeVisible();
  await page.screenshot({
    path: resolve(artifact, "integrations-desktop.png"),
    fullPage: true,
  });
  await a.goto("http://127.0.0.1:21882/sites/store.html");
  await b.goto("http://localhost:21882/sites/partner.html");
  for (const p of [a, b])
    await p
      .getByRole("button", { name: "Поддержка Softline", exact: true })
      .click();
  const fa = a.frameLocator("softline-support iframe"),
    fb = b.frameLocator("softline-support iframe");
  await expect(
    fa.getByRole("textbox", { name: "Сообщение", exact: true }),
  ).toBeVisible();
  await expect(
    fb.getByRole("textbox", { name: "Сообщение", exact: true }),
  ).toBeVisible();
  const message = `Виджет A: 25 пользователей · ${Date.now()}`;
  await fa
    .getByRole("textbox", { name: "Сообщение", exact: true })
    .fill(message);
  await fa.getByRole("button", { name: "Отправить сообщение" }).click();
  await expect(fa.getByText(message, { exact: true })).toBeVisible();
  await expect(fb.getByText(message, { exact: true })).toHaveCount(0);
  await page
    .getByRole("button", { name: "Диалоги", exact: false })
    .first()
    .click();
  await page.locator(".queue-item").filter({ hasText: message }).click();
  await page.getByRole("button", { name: "Принять диалог" }).click();
  await page
    .getByRole("textbox", { name: "Сообщение", exact: true })
    .fill("Вижу вашу историю. Уточним редакцию лицензии.");
  await page.getByRole("button", { name: "Отправить сообщение" }).click();
  await expect(
    fa.getByText("Вижу вашу историю. Уточним редакцию лицензии.", {
      exact: true,
    }),
  ).toBeVisible();
  await expect(
    fb.getByText("Вижу вашу историю. Уточним редакцию лицензии.", {
      exact: true,
    }),
  ).toHaveCount(0);
  await a.reload();
  await a
    .getByRole("button", { name: "Поддержка Softline", exact: true })
    .click();
  await expect(fa.getByText(message, { exact: true })).toBeVisible();
  await expect(
    fa.getByText("Вижу вашу историю. Уточним редакцию лицензии.", {
      exact: true,
    }),
  ).toBeVisible();
  await a.evaluate(() =>
    window.postMessage(
      { type: "support:close", nonce: "forged" },
      location.origin,
    ),
  );
  await expect(a.locator("softline-support iframe")).toBeVisible();
  expect(await clients.cookies()).toEqual([]);
  expect(cookieHeaders).toEqual([]);
  await a.screenshot({
    path: resolve(artifact, "widget-store-desktop.png"),
    fullPage: false,
  });
  await b.screenshot({
    path: resolve(artifact, "widget-partner-desktop.png"),
    fullPage: false,
  });
  await b.setViewportSize({ width: 390, height: 844 });
  expect(
    await b.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
  ).toBe(true);
  await b.screenshot({ path: resolve(artifact, "widget-partner-mobile.png") });
  await fb.getByRole("textbox", { name: "Сообщение", exact: true }).focus();
  await fb
    .getByRole("textbox", { name: "Сообщение", exact: true })
    .press("Escape");
  await expect(
    b.getByRole("button", { name: "Поддержка Softline", exact: true }),
  ).toBeFocused();
  expect(errors).toEqual([]);
  writeFileSync(
    resolve(artifact, "widget-checks.json"),
    JSON.stringify(
      {
        third_party_cookie_restriction: true,
        widget_request_cookie_headers: cookieHeaders.length,
        browser_cookies: (await clients.cookies()).length,
        session_survived_reload: true,
        origins_isolated: true,
      },
      null,
      2,
    ),
  );
  await clients.close();
});

test("widget: blocked storage and explicit recovery after session expiry", async ({
  browser,
}) => {
  const context = await browser.newContext();
  await context.addInitScript(() => {
    Storage.prototype.getItem = Storage.prototype.setItem = () => {
      throw new DOMException("Storage blocked", "SecurityError");
    };
  });
  const page = await context.newPage();
  let fail = true;
  await page.route("**/api/widget/events?*", async (route) => {
    if (fail) {
      fail = false;
      await route.fulfill({
        status: 401,
        json: { detail: { message: "Expired" } },
      });
    } else await route.continue();
  });
  await page.goto("http://localhost:21882/sites/partner.html");
  await page
    .getByRole("button", { name: "Поддержка Softline", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Начать новый чат" }),
  ).toBeFocused();
  await expect(page.locator("softline-support iframe")).toHaveCount(0);
  await page.getByRole("button", { name: "Начать новый чат" }).click();
  const frame = page.frameLocator("softline-support iframe");
  const message = "Чат работает без доступа к localStorage";
  await frame
    .getByRole("textbox", { name: "Сообщение", exact: true })
    .fill(message);
  await frame.getByRole("button", { name: "Отправить сообщение" }).click();
  await expect(frame.getByText(message, { exact: true })).toBeVisible();
  await context.close();
});

test("workspace: failed section loads can be retried", async ({ page }) => {
  for (const endpoint of ["integrations", "agent/profile", "metrics"]) {
    await page.route(
      `**/api/staff/${endpoint}`,
      (route) =>
        route.fulfill({
          status: 503,
          json: { detail: { message: "Временная ошибка загрузки" } },
        }),
      { times: 1 },
    );
  }
  await login(page);
  await expect(page.getByRole("alert")).toContainText(
    "Временная ошибка загрузки",
  );
  await page.getByRole("button", { name: "Повторить загрузку" }).click();
  await expect(page.getByLabel("Код подключения demo-store")).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await page.getByRole("button", { name: "Настройки", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText(
    "Временная ошибка загрузки",
  );
  await page.getByRole("button", { name: "Повторить загрузку" }).click();
  await expect(page.getByLabel("Тон общения")).toBeVisible();
  await page.getByRole("button", { name: "Метрики", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText(
    "Временная ошибка загрузки",
  );
  await page.getByRole("button", { name: "Обновить", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Реальная модель · Polza" }),
  ).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("workspace: versioned settings, selection context, manager role and mobile keyboard", async ({
  browser,
  page,
}) => {
  test.setTimeout(180000);
  await page.setViewportSize({ width: 1600, height: 1000 });
  await login(page, "admin", "settings");
  const auth = await (await page.request.get("/api/staff/session")).json();
  const headers = {
    "X-CSRF-Token": auth.csrf,
    Origin: "http://127.0.0.1:21880",
  };
  const original = await (
    await page.request.get("/api/staff/agent/profile")
  ).json();
  let changed = false;
  const clientContext = await browser.newContext({
      viewport: { width: 1440, height: 1000 },
    }),
    client = await clientContext.newPage();
  const managerContext = await browser.newContext(),
    manager = await managerContext.newPage();
  control("fixture");
  try {
    await page.getByLabel("Тон общения").selectOption("formal");
    await page
      .getByLabel("Приветствие в виджете")
      .fill("Здравствуйте! Поможем вашей команде выбрать лицензию.");
    await page.getByRole("button", { name: "Сохранить новую версию" }).click();
    await expect(page.getByRole("status")).toContainText(
      "Новая версия сохранена",
    );
    changed = true;
    await page.screenshot({
      path: resolve(artifact, "settings-desktop.png"),
      fullPage: true,
    });
    await login(manager, "manager", "settings");
    await expect(manager.getByLabel("Тон общения")).toBeDisabled();
    await expect(
      manager.getByRole("button", { name: "Сохранить новую версию" }),
    ).toHaveCount(0);
    await client.goto("http://localhost:21882/sites/partner.html");
    await client
      .getByRole("button", { name: "Поддержка Softline", exact: true })
      .click();
    const frame = client.frameLocator("softline-support iframe");
    await expect(
      frame.getByText("Здравствуйте! Поможем вашей команде выбрать лицензию."),
    ).toBeVisible();
    const message = `PHASE3_QUOTE скидка 5% · выбор ${Date.now()}`;
    await frame
      .getByRole("textbox", { name: "Сообщение", exact: true })
      .fill(message);
    await frame.getByRole("button", { name: "Отправить сообщение" }).click();
    await expect(
      frame.getByRole("article", { name: "Предварительный расчёт" }),
    ).toBeVisible({ timeout: 40000 });
    await frame.getByRole("button", { name: "Выбрать предложение" }).click();
    await expect(
      frame.getByRole("button", { name: "Выбрано · убрать" }),
    ).toHaveAttribute("aria-pressed", "true");
    await frame.getByRole("button", { name: "Позвать менеджера" }).click();
    await page
      .getByRole("button", { name: "Диалоги", exact: false })
      .first()
      .click();
    await page.locator(".queue-item").filter({ hasText: message }).click();
    const details = page.getByLabel("Контекст диалога");
    await expect(
      details.getByText("Выбрано клиентом · условия уточняются"),
    ).toBeVisible();
    await expect(details.getByText("Клиент попросил менеджера")).toBeVisible();
    await expect(
      details.getByText("Партнёрский сайт", { exact: true }),
    ).toBeVisible();
    await page.screenshot({
      path: resolve(artifact, "conversation-context-desktop.png"),
      fullPage: false,
    });
    await page
      .getByRole("button", { name: "Закрыть сведения о диалоге" })
      .click();
    await page.setViewportSize({ width: 390, height: 844 });
    await page
      .getByRole("button", { name: "Показать или скрыть сведения" })
      .click();
    await expect(
      page.getByRole("dialog", { name: "Контекст диалога" }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Закрыть сведения о диалоге" }),
    ).toBeFocused();
    await page.screenshot({
      path: resolve(artifact, "conversation-context-mobile.png"),
    });
    const accessibility = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
      .analyze();
    writeFileSync(
      resolve(artifact, "context-accessibility.json"),
      JSON.stringify(accessibility.violations, null, 2),
    );
    expect(
      accessibility.violations.map((v) => ({
        id: v.id,
        targets: v.nodes.map((n) => n.target),
      })),
    ).toEqual([]);
    await page.keyboard.press("Shift+Tab");
    await expect(details.locator("a[href]").last()).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(
      page.getByRole("button", { name: "Закрыть сведения о диалоге" }),
    ).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(
      page.getByRole("button", { name: "Показать или скрыть сведения" }),
    ).toBeFocused();
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    await page.setViewportSize({ width: 1600, height: 1000 });
    await page.getByRole("button", { name: "Метрики", exact: true }).click();
    await expect(
      page.getByRole("heading", { name: "Реальная модель · Polza" }),
    ).toBeVisible();
    await page.screenshot({
      path: resolve(artifact, "metrics-desktop.png"),
      fullPage: true,
    });
  } finally {
    if (changed) {
      const current = await (
        await page.request.get("/api/staff/agent/profile")
      ).json();
      await page.request.post("/api/staff/agent/profile", {
        headers,
        data: {
          expected_revision: current.active.revision,
          settings: original.active.settings,
        },
      });
    }
    control("off");
    await clientContext.close();
    await managerContext.close();
  }
});
