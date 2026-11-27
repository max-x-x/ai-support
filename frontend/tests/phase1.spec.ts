import { test, expect } from "@playwright/test";
import { readFileSync, mkdirSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { resolve } from "node:path";

const root = resolve(process.cwd(), "..");
const artifact = resolve(root, "artifacts/phase1");
const account = JSON.parse(
  readFileSync(resolve(root, ".runtime/accounts.json"), "utf8"),
).find((u: { email: string }) => u.email === "manager@softline.test");
mkdirSync(artifact, { recursive: true });

test("manual chat: independent browsers, SSE replay, retry and restart", async ({
  browser,
}) => {
  const customer = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
  });
  const team = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
  });
  const client = await customer.newPage();
  const staff = await team.newPage();
  const errors: string[] = [];
  const external: string[] = [];
  for (const page of [client, staff]) {
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => {
      if (!r.url().startsWith("http://127.0.0.1:21880")) external.push(r.url());
    });
  }
  await client.goto("/");
  await expect(
    client.getByRole("heading", { name: "Технологий много. Решение — ваше." }),
  ).toBeVisible();
  await client.screenshot({
    path: resolve(artifact, "store-desktop.png"),
    fullPage: true,
  });
  await staff.goto("/admin");
  await staff.getByLabel("Рабочая почта").fill(account.email);
  await staff.getByLabel("Пароль", { exact: true }).fill(account.password);
  await staff.getByRole("button", { name: "Войти в кабинет" }).click();
  await expect(
    staff.getByRole("heading", { name: "Центр поддержки" }),
  ).toBeVisible();
  await client.getByRole("button", { name: "Как можем помочь?" }).click();
  const message = `Подберём лицензию для 25 сотрудников · ${Date.now()}`;
  await client.getByRole("textbox", { name: "Сообщение" }).fill(message);
  await client.getByRole("button", { name: "Отправить сообщение" }).click();
  await expect(
    staff.locator(".queue-item").filter({ hasText: message }),
  ).toBeVisible();
  await staff.locator(".queue-item").filter({ hasText: message }).click();
  await staff.getByRole("button", { name: "Принять диалог" }).click();
  await expect(staff.getByText("Вы отвечаете клиенту")).toBeVisible();
  const reply =
    "Здравствуйте! Уточните, пожалуйста, какое программное обеспечение требуется вашей команде?";
  await staff.getByRole("textbox", { name: "Сообщение" }).fill(reply);
  await staff.getByRole("button", { name: "Отправить сообщение" }).click();
  await expect(
    client.locator(".message-text").filter({ hasText: reply }),
  ).toBeVisible();
  await staff.screenshot({
    path: resolve(artifact, "admin-desktop.png"),
    fullPage: true,
  });
  await client.screenshot({
    path: resolve(artifact, "client-desktop.png"),
    fullPage: true,
  });

  // The server saves the first request, but its HTTP response is lost.
  const ids: string[] = [];
  let loseResponse = true;
  await client.route(
    "**/api/client/conversations/*/messages",
    async (route) => {
      ids.push(route.request().postDataJSON().external_id);
      if (loseResponse) {
        loseResponse = false;
        await route.fetch();
        await route.abort("failed");
      } else await route.continue();
    },
  );
  const retryText = "Нужен офисный пакет. Проверка повторной отправки.";
  await client.getByRole("textbox", { name: "Сообщение" }).fill(retryText);
  await client.getByRole("button", { name: "Отправить сообщение" }).click();
  await expect(client.getByRole("alert")).toBeVisible();
  await expect(client.getByRole("textbox", { name: "Сообщение" })).toHaveValue(
    retryText,
  );
  await client.getByRole("button", { name: "Отправить сообщение" }).click();
  await expect(client.getByRole("textbox", { name: "Сообщение" })).toHaveValue(
    "",
  );
  await expect(
    client.locator(".message-text").filter({ hasText: retryText }),
  ).toHaveCount(1);
  expect(ids).toHaveLength(2);
  expect(ids[0]).toBe(ids[1]);
  await client.unroute("**/api/client/conversations/*/messages");

  await customer.setOffline(true);
  const replay = "История сохранится и после переподключения.";
  await staff.getByRole("textbox", { name: "Сообщение" }).fill(replay);
  await staff.getByRole("button", { name: "Отправить сообщение" }).click();
  await expect(
    staff.locator(".message-text").filter({ hasText: replay }),
  ).toBeVisible();
  await customer.setOffline(false);
  await expect(
    client.locator(".message-text").filter({ hasText: replay }),
  ).toBeVisible({ timeout: 25000 });

  // Deliberately restart only this new local project's services, preserving its volume.
  execFileSync(
    "docker",
    [
      "--host",
      "unix://" +
        (process.env.APP_DOCKER_SOCKET ??
          "/Users/maksim/.orbstack/run/docker.sock"),
      "compose",
      "--env-file",
      ".runtime/app.env",
      "--env-file",
      ".runtime/agent.env",
      "-f",
      "compose.app.yaml",
      "restart",
      "db",
      "api",
      "worker",
    ],
    { cwd: root, stdio: "pipe", timeout: 60000 },
  );
  await expect
    .poll(
      async () => {
        try {
          return (await client.request.get("/api/health/ready")).status();
        } catch {
          return 0;
        }
      },
      { timeout: 30000 },
    )
    .toBe(200);
  await client.reload();
  await client.getByRole("button", { name: "Как можем помочь?" }).click();
  await expect(
    client.locator(".message-text").filter({ hasText: message }),
  ).toHaveCount(1);
  await expect(
    client.locator(".message-text").filter({ hasText: reply }),
  ).toHaveCount(1);
  await expect(
    client.locator(".message-text").filter({ hasText: replay }),
  ).toHaveCount(1);
  await staff.reload();
  await staff.getByRole("button", { name: "Мои", exact: true }).click();
  await staff.locator(".queue-item").filter({ hasText: message }).click();
  await expect(staff.getByText("Вы отвечаете клиенту")).toBeVisible();
  const afterRestart = "Продолжаем диалог после перезапуска.";
  await staff.getByRole("textbox", { name: "Сообщение" }).fill(afterRestart);
  await staff.getByRole("button", { name: "Отправить сообщение" }).click();
  await expect(
    client.locator(".message-text").filter({ hasText: afterRestart }),
  ).toBeVisible();

  await client.setViewportSize({ width: 390, height: 844 });
  await staff.setViewportSize({ width: 390, height: 844 });
  await expect(
    client.getByRole("textbox", { name: "Сообщение" }),
  ).toBeVisible();
  for (const page of [client, staff])
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
  await client.screenshot({
    path: resolve(artifact, "client-mobile.png"),
    fullPage: false,
  });
  await staff.screenshot({
    path: resolve(artifact, "admin-mobile.png"),
    fullPage: false,
  });
  await staff.getByRole("button", { name: "Завершить диалог" }).click();
  await expect(
    client.getByText("Обращение завершено", { exact: true }),
  ).toBeVisible();
  await client
    .getByRole("textbox", { name: "Сообщение" })
    .fill("Спасибо! Ещё один вопрос.");
  await client.getByRole("button", { name: "Отправить сообщение" }).click();
  await expect(
    staff.getByRole("button", { name: "Принять диалог" }),
  ).toBeVisible();
  await staff.getByRole("button", { name: "Принять диалог" }).click();
  await staff.getByRole("button", { name: "Завершить диалог" }).click();
  await staff.getByRole("button", { name: "К списку диалогов" }).click();
  await expect(staff.getByRole("heading", { name: "Входящие" })).toBeVisible();
  expect(errors).toEqual([]);
  expect(external).toEqual([]);
  await customer.close();
  await team.close();
});
