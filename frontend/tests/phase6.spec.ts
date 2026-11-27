import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { readFileSync, mkdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { execFileSync } from "node:child_process";
const root = resolve(process.cwd(), ".."),
  artifact = resolve(root, "artifacts/phase6");
mkdirSync(artifact, { recursive: true });
const accounts = JSON.parse(
  readFileSync(resolve(root, ".runtime/accounts.json"), "utf8"),
);
async function login(p: Page, role = "admin", tab = "economics") {
  const a = accounts.find((x: { role: string }) => x.role === role);
  await p.goto("/admin#" + tab);
  await p.getByLabel("Рабочая почта").fill(a.email);
  await p.getByLabel("Пароль", { exact: true }).fill(a.password);
  await p.getByRole("button", { name: "Войти в кабинет" }).click();
  await expect(
    p.getByRole("navigation", { name: "Разделы кабинета" }),
  ).toBeVisible();
}
async function scan(page: Page, name: string) {
  const result = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .analyze();
  writeFileSync(
    resolve(artifact, name + "-accessibility.json"),
    JSON.stringify(result.violations, null, 2),
  );
  expect(
    result.violations.map((v) => ({
      id: v.id,
      targets: v.nodes.map((n) => n.target),
    })),
  ).toEqual([]);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
}

test("operations: real schedules, economic assumptions and role boundaries", async ({
  page,
  browser,
}) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await login(page);
  await expect(
    page.getByRole("heading", { name: "Экономика решения" }),
  ).toBeVisible();
  const original = await (
    await page.request.get("/api/staff/economics")
  ).json();
  const session = await (await page.request.get("/api/staff/session")).json();
  const save = page.getByRole("button", { name: "Сохранить допущения" });
  try {
    await page.getByLabel("Хостинг в месяц, ₽").fill("1500");
    await page.getByLabel("Сопровождение в месяц, ₽").fill("0");
    await page.getByLabel("Час сотрудника, ₽").fill("600");
    await save.click();
    await expect(save).toBeEnabled();
    const data = await (await page.request.get("/api/staff/economics")).json();
    expect(data.forecast.fixed_forecast_rub).toBe("9000.00");
    expect(data.forecast.assumed_labor_value_rub).toBe("30000.00");
    await page.reload();
    await expect(page.getByLabel("Хостинг в месяц, ₽")).toHaveValue("1500");
    await scan(page, "economics-desktop");
    await page.screenshot({
      path: resolve(artifact, "economics-desktop.png"),
      fullPage: true,
    });
    await page.setViewportSize({ width: 390, height: 844 });
    await scan(page, "economics-mobile");
  } finally {
    const current = await (
      await page.request.get("/api/staff/economics")
    ).json();
    const restored = await page.request.post("/api/staff/economics/settings", {
      headers: {
        Origin: "http://127.0.0.1:21880",
        "X-CSRF-Token": session.csrf,
      },
      data: {
        expected_revision: current.configuration.revision,
        settings: original.configuration.settings,
      },
    });
    expect(restored.ok()).toBe(true);
  }
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.getByRole("button", { name: "Импорты", exact: true }).click();
  const panel = page.getByRole("region", { name: "Обновления источников" });
  await expect(
    panel.getByRole("button", { name: "Загрузить из источника" }),
  ).toHaveCount(2);
  const checkbox = panel.getByRole("checkbox").first();
  const enabled = await checkbox.isChecked();
  try {
    await checkbox.click();
    await expect(checkbox).toBeChecked({ checked: !enabled });
    await expect(checkbox).toBeEnabled();
    await page.reload();
    await expect(checkbox).toBeChecked({ checked: !enabled });
  } finally {
    if ((await checkbox.isChecked()) !== enabled) await checkbox.click();
    await expect(checkbox).toBeChecked({ checked: enabled });
    await expect(checkbox).toBeEnabled();
  }
  await scan(page, "updates-desktop");
  await page.screenshot({
    path: resolve(artifact, "updates-desktop.png"),
    fullPage: true,
  });
  const ctx = await browser.newContext(),
    manager = await ctx.newPage();
  await login(manager, "manager");
  await expect(manager.getByLabel("Хостинг в месяц, ₽")).toBeDisabled();
  await manager.getByRole("button", { name: "Импорты", exact: true }).click();
  await expect(
    manager
      .getByRole("region", { name: "Обновления источников" })
      .getByRole("checkbox")
      .first(),
  ).toBeDisabled();
  await ctx.close();
});

test("outcomes: embedded customer rating, invalidation and content-free trace", async ({
  page,
  browser,
}) => {
  test.setTimeout(120000);
  await login(page, "admin", "metrics");
  const before = await (await page.request.get("/api/staff/metrics")).json();
  const ctx = await browser.newContext({
      viewport: { width: 390, height: 844 },
    }),
    client = await ctx.newPage();
  const control = (mode: string) =>
    execFileSync("python3", [resolve(root, "scripts/agent.py"), mode], {
      cwd: root,
      stdio: "pipe",
    });
  control("fixture");
  try {
    await client.goto("http://localhost:21882/sites/partner.html");
    await client
      .getByRole("button", { name: "Поддержка Softline", exact: true })
      .click();
    const f = client.frameLocator("softline-support iframe");
    await f
      .getByRole("textbox", { name: "Сообщение", exact: true })
      .fill("PHASE3_QUOTE: одна лицензия, хочу скидку 5%");
    await f.getByRole("button", { name: "Отправить сообщение" }).click();
    await expect(
      f.getByRole("button", { name: "Вопрос решён", exact: true }),
    ).toBeVisible({ timeout: 40000 });
    await f.getByRole("button", { name: "Вопрос решён", exact: true }).click();
    await expect(
      f.getByRole("status").filter({ hasText: "Оценка клиента: решён" }),
    ).toBeVisible();
    await scan(client, "outcome-widget");
    await client.screenshot({ path: resolve(artifact, "outcome-widget.png") });
    await page.reload();
    await expect(
      page.getByText("Клиент подтвердил решение", { exact: true }),
    ).toBeVisible();
    const updated = await (await page.request.get("/api/staff/metrics")).json();
    const resolved = (m: typeof updated) =>
      m.measurements.outcomes.find(
        (r: { actor_kind: string; outcome: string }) =>
          r.actor_kind === "customer" && r.outcome === "resolved",
      )?.count ?? 0;
    expect(resolved(updated)).toBe(resolved(before) + 1);
    await page
      .getByRole("button", { name: /Диагностика диалога/ })
      .first()
      .click();
    await expect(
      page.getByRole("region", { name: "Диагностика диалога" }),
    ).toBeVisible();
    await scan(page, "trace");
    await f
      .getByRole("textbox", { name: "Сообщение", exact: true })
      .fill("Нужен менеджер для уточнения условий");
    await f.getByRole("button", { name: "Отправить сообщение" }).click();
    await expect(
      f.getByText("Оценка клиента: решён", { exact: true }),
    ).toHaveCount(0);
  } finally {
    control("off");
    await ctx.close();
  }
});
