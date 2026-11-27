import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { resolve } from "node:path";

const root = resolve(process.cwd(), "..");
const artifact = resolve(root, "artifacts/phase4");
mkdirSync(artifact, { recursive: true });
test("WCAG automated checks: workspace sections and embedded client", async ({
  browser,
  page,
}) => {
  test.setTimeout(180000);
  const report: unknown[] = [];
  async function scan(target: Page, name: string) {
    const result = await new AxeBuilder({ page: target })
      .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
      .analyze();
    report.push({
      page: name,
      violations: result.violations,
      incomplete: result.incomplete.map((r) => ({
        id: r.id,
        description: r.description,
        nodes: r.nodes.map((n) => ({
          target: n.target,
          html: n.html,
          summary: n.failureSummary,
        })),
      })),
    });
    writeFileSync(
      resolve(artifact, "accessibility.json"),
      JSON.stringify(report, null, 2),
    );
    expect
      .soft(
        result.violations.map((v) => ({
          id: v.id,
          impact: v.impact,
          nodes: v.nodes.map((n) => ({
            target: n.target,
            summary: n.failureSummary,
          })),
        })),
        name,
      )
      .toEqual([]);
  }
  const account = JSON.parse(
    readFileSync(resolve(root, ".runtime/accounts.json"), "utf8"),
  ).find((a: { role: string }) => a.role === "admin");
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/admin#integrations");
  await page.getByLabel("Рабочая почта").fill(account.email);
  await page.getByLabel("Пароль", { exact: true }).fill(account.password);
  await page.getByRole("button", { name: "Войти в кабинет" }).click();
  await expect(
    page.getByRole("heading", { name: "Точки связи с клиентом" }),
  ).toBeVisible();
  await scan(page, "integrations-desktop");
  await page.getByRole("button", { name: "Настройки", exact: true }).click();
  await expect(page.getByLabel("Тон общения")).toBeVisible();
  await scan(page, "settings-desktop");
  await page.getByRole("button", { name: "Метрики", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Реальная модель · Polza" }),
  ).toBeVisible();
  await scan(page, "metrics-desktop");
  // Effective CSS viewport of 1280×960 at 200% browser zoom.
  await page.setViewportSize({ width: 640, height: 480 });
  await scan(page, "metrics-200-percent-equivalent");
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await expect(
    page.getByRole("heading", { name: "Реальная модель · Polza" }),
  ).toBeAttached();
  await page.setViewportSize({ width: 390, height: 844 });
  await scan(page, "metrics-mobile");
  const context = await browser.newContext({
      viewport: { width: 390, height: 844 },
    }),
    client = await context.newPage();
  await client.goto("http://localhost:21882/sites/partner.html");
  await client
    .getByRole("button", { name: "Поддержка Softline", exact: true })
    .click();
  await expect(
    client
      .frameLocator("softline-support iframe")
      .getByRole("textbox", { name: "Сообщение", exact: true }),
  ).toBeVisible();
  await scan(client, "widget-mobile");
  await context.close();
});
