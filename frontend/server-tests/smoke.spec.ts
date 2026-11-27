import { test, expect } from "@playwright/test";
import { readFileSync, mkdirSync } from "node:fs";
import { resolve } from "node:path";

const source = process.env.SERVER_ACCOUNTS_FILE;
if (!source)
  throw new Error(
    "SERVER_ACCOUNTS_FILE must point to the private new-server accounts file",
  );
const account = JSON.parse(readFileSync(source, "utf8")).find(
  (user: { role: string }) => user.role === "admin",
);
const artifact = resolve(process.cwd(), "../artifacts/deployment");
mkdirSync(artifact, { recursive: true });

test("HTTPS, secure staff session, external widget and live manual delivery", async ({
  browser,
  page,
}) => {
  await page.goto("/admin");
  await page.getByLabel("Рабочая почта").fill(account.email);
  await page.getByLabel("Пароль", { exact: true }).fill(account.password);
  await page.getByRole("button", { name: "Войти в кабинет" }).click();
  await expect(
    page.getByRole("navigation", { name: "Разделы кабинета" }),
  ).toBeVisible();
  const state = await page.request.get("/api/staff/agent");
  expect(state.ok()).toBe(true);
  expect(
    (await state.json()).control.enabled,
    "Manual smoke must not call the paid model",
  ).toBe(false);
  const cookies = await page.context().cookies();
  const staffCookie = cookies.find((cookie) => cookie.name === "support_staff");
  expect(staffCookie?.secure).toBe(true);
  expect(staffCookie?.httpOnly).toBe(true);
  expect(staffCookie?.domain).toBe("support.itc-hub.ru");

  const context = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
  });
  const visitor = await context.newPage();
  const errors: string[] = [];
  visitor.on("pageerror", (error) => errors.push(error.message));
  const cdp = await context.newCDPSession(visitor);
  await cdp.send("Network.enable");
  await cdp.send("Network.setCookieControls", {
    enableThirdPartyCookieRestriction: true,
    disableThirdPartyCookieMetadata: true,
    disableThirdPartyCookieHeuristics: true,
  });
  await visitor.goto("https://demo.itc-hub.ru/");
  await visitor
    .getByRole("button", { name: "Поддержка Softline", exact: true })
    .click();
  const widget = visitor.frameLocator("softline-support iframe");
  const message = `Проверка нового стенда: подбор лицензии · ${Date.now()}`;
  await widget
    .getByRole("textbox", { name: "Сообщение", exact: true })
    .fill(message);
  await widget.getByRole("button", { name: "Отправить сообщение" }).click();
  await expect(
    page.locator(".queue-item").filter({ hasText: message }),
  ).toBeVisible();
  await page.locator(".queue-item").filter({ hasText: message }).click();
  await page.getByRole("button", { name: "Принять диалог" }).click();
  const reply =
    "Сообщение получено. История и ответ менеджера доступны в виджете.";
  await page
    .getByRole("textbox", { name: "Сообщение", exact: true })
    .fill(reply);
  await page.getByRole("button", { name: "Отправить сообщение" }).click();
  await expect(widget.getByText(reply, { exact: true })).toBeVisible();
  await visitor.reload();
  await visitor
    .getByRole("button", { name: "Поддержка Softline", exact: true })
    .click();
  await expect(widget.getByText(reply, { exact: true })).toBeVisible();
  expect(await context.cookies()).toEqual([]);
  await visitor.screenshot({ path: resolve(artifact, "widget-desktop.png") });
  await visitor.setViewportSize({ width: 390, height: 844 });
  expect(
    await visitor.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await visitor.screenshot({ path: resolve(artifact, "widget-mobile.png") });
  await page.screenshot({ path: resolve(artifact, "admin-desktop.png") });
  await page.getByRole("button", { name: "Завершить диалог" }).click();
  expect(errors).toEqual([]);
  await context.close();
});

test("public boundaries reject unauthorized requests", async ({ request }) => {
  expect((await request.get("/api/staff/session")).status()).toBe(401);
  expect((await request.get("/internal/agent/tools")).status()).toBe(404);
  const denied = await request.post("/api/widget/bootstrap", {
    headers: { Origin: "https://unregistered.example" },
    data: { site_id: "demo-store" },
  });
  expect(denied.status()).toBe(403);
  expect(denied.headers()["access-control-allow-origin"]).toBeUndefined();
  const response = await request.get("/widget");
  expect(response.headers()["content-security-policy"]).toContain(
    "https://demo.itc-hub.ru",
  );
  expect(response.headers()["strict-transport-security"]).toContain("max-age=");
});
