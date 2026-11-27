import { test, expect, type Page } from "@playwright/test";
import { readFileSync, mkdirSync } from "node:fs";
import { resolve } from "node:path";
import { execFileSync } from "node:child_process";

const root = resolve(process.cwd(), "..");
const artifact = resolve(root, "artifacts/phase3");
const accounts = JSON.parse(
  readFileSync(resolve(root, ".runtime/accounts.json"), "utf8"),
);
mkdirSync(artifact, { recursive: true });
function control(mode: string) {
  execFileSync("python3", [resolve(root, "scripts/agent.py"), mode], {
    cwd: root,
    stdio: "pipe",
  });
}
async function send(page: Page, text: string) {
  await page
    .getByRole("textbox", { name: "Сообщение", exact: true })
    .fill(text);
  await page.getByRole("button", { name: "Отправить сообщение" }).click();
}
async function login(page: Page) {
  const user = accounts.find((u: { role: string }) => u.role === "admin");
  await page.goto("/admin#agent");
  await page.getByLabel("Рабочая почта").fill(user.email);
  await page.getByLabel("Пароль", { exact: true }).fill(user.password);
  await page.getByRole("button", { name: "Войти в кабинет" }).click();
  await expect(
    page.getByRole("heading", { name: "ИИ-агент Store" }),
  ).toBeVisible();
}

test("OpenClaw offline: actual tools, exact quote, handoff, manual history and budget UI", async ({
  browser,
  page,
}) => {
  test.setTimeout(180000);
  control("fixture");
  const clientContext = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
  });
  const client = await clientContext.newPage();
  const errors: string[] = [];
  client.on("pageerror", (e) => errors.push(e.message));
  try {
    await login(page);
    await expect(
      page.getByText("Проверочный сценарий · не модель"),
    ).toBeVisible();
    await client.goto("/");
    await client.getByRole("button", { name: "Как можем помочь?" }).click();
    await expect(
      client.getByText("Проверочный режим · без вызова модели"),
    ).toBeVisible();
    await send(
      client,
      "PHASE3_QUOTE: хочу скидку 5% для предложения 19574, одна лицензия",
    );
    const quote = client.getByRole("article", {
      name: "Предварительный расчёт",
    });
    await expect(quote).toBeVisible({ timeout: 45000 });
    const current = await (
      await page.request.get("/api/staff/catalog/items/19574")
    ).json();
    const cents = Math.round(Number(current.price) * 100),
      discount = Math.round((cents * 5) / 100);
    const rub = (v: number) =>
      (v / 100)
        .toLocaleString("ru-RU", {
          minimumFractionDigits: 2,
          maximumFractionDigits: 2,
        })
        .replace(/\s/g, " ") + " ₽";
    await expect(quote).toContainText(rub(cents - discount));
    await expect(quote).toContainText(rub(discount));
    await expect(client.locator(".chat-sources a").first()).toHaveAttribute(
      "href",
      "https://store.softline.ru/alt-n-technologies-ltd/-19574/",
    );
    await client.screenshot({
      path: resolve(artifact, "agent-quote-desktop.png"),
    });
    await client.setViewportSize({ width: 390, height: 844 });
    expect(
      await client.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    await client.screenshot({
      path: resolve(artifact, "agent-quote-mobile.png"),
    });
    await send(client, "PHASE3_SEARCH: нужен MDaemon Standard");
    await expect(
      client.getByText(
        "В снимке эта редакция не найдена. Уточните точное название или артикул.",
        { exact: true },
      ),
    ).toBeVisible({ timeout: 30000 });
    await send(client, "PHASE3_KB: условия скидки");
    await expect(
      client.getByText(
        "В Store есть несколько вариантов получения скидки; условия приведены в источнике.",
        { exact: true },
      ),
    ).toBeVisible({ timeout: 30000 });
    const cs = await (await client.request.get("/api/client/session")).json();
    const cid = cs.conversation.id;
    await send(client, "PHASE3_LIMIT");
    await expect(
      client.getByText("Лимит поиска достигнут. Уточните название продукта.", {
        exact: true,
      }),
    ).toBeVisible({ timeout: 30000 });
    await send(client, "PHASE3_SLOW");
    await expect
      .poll(
        async () => {
          const a = await (await page.request.get("/api/staff/agent")).json();
          return a.turns.some(
            (t: {
              conversation_id: string;
              status: string;
              request_count: number;
            }) =>
              t.conversation_id === cid &&
              t.status === "running" &&
              t.request_count > 0,
          );
        },
        { timeout: 15000 },
      )
      .toBe(true);
    const staff = await (await page.request.get("/api/staff/session")).json();
    const headers = {
      "X-CSRF-Token": staff.csrf,
      Origin: "http://127.0.0.1:21880",
    };
    expect(
      (
        await page.request.post(`/api/staff/conversations/${cid}/claim`, {
          headers,
          data: { expected_epoch: 0 },
        })
      ).status(),
    ).toBe(200);
    expect(
      (
        await page.request.post(`/api/staff/conversations/${cid}/messages`, {
          headers,
          data: {
            text: "MARKER_HUMAN: менеджер подтвердил требования",
            external_id: crypto.randomUUID(),
            expected_epoch: 1,
          },
        })
      ).status(),
    ).toBe(200);
    expect(
      (
        await page.request.post(
          `/api/staff/conversations/${cid}/return_to_bot`,
          { headers, data: { expected_epoch: 1 } },
        )
      ).status(),
    ).toBe(200);
    await send(client, "PHASE3_RECALL");
    await expect(
      client.getByText(/Учтено сообщение менеджера: MARKER_HUMAN/),
    ).toBeVisible({ timeout: 30000 });
    const latest = await (
      await client.request.get("/api/client/session")
    ).json();
    expect(
      latest.conversation.messages.filter(
        (m: { author_role: string }) => m.author_role === "assistant",
      ),
    ).toHaveLength(5);
    await client.getByRole("button", { name: "Позвать менеджера" }).click();
    await expect(
      client.getByText(
        "Подключаем менеджера. Он увидит историю вашего диалога.",
      ),
    ).toBeVisible();
    await page.screenshot({
      path: resolve(artifact, "agent-control-desktop.png"),
    });
    const state = await (await page.request.get("/api/staff/agent")).json();
    expect(Number(state.permit.confirmed_cost_rub)).toBe(0);
    expect(Number(state.permit.unknown_or_active_reserve_rub)).toBe(0);
    expect(errors).toEqual([]);
  } finally {
    await clientContext.close();
    control("off");
  }
});
