import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { readFileSync, mkdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { execFileSync } from "node:child_process";
const root = resolve(process.cwd(), ".."),
  artifact = resolve(root, "artifacts/phase5");
mkdirSync(artifact, { recursive: true });
const accounts = JSON.parse(
  readFileSync(resolve(root, ".runtime/accounts.json"), "utf8"),
);
async function login(p: Page, role = "admin", tab = "inbox") {
  const a = accounts.find((x: { role: string }) => x.role === role);
  await p.goto("/admin#" + tab);
  await p.getByLabel("Рабочая почта").fill(a.email);
  await p.getByLabel("Пароль", { exact: true }).fill(a.password);
  await p.getByRole("button", { name: "Войти в кабинет" }).click();
  await expect(
    p.getByRole("navigation", { name: "Разделы кабинета" }),
  ).toBeVisible();
}
function control(mode: string) {
  execFileSync("python3", [resolve(root, "scripts/agent.py"), mode], {
    cwd: root,
    stdio: "pipe",
  });
}

test("full journey: widget agent, human handoff, exact PDF, consent and private downloads", async ({
  browser,
  page,
}) => {
  test.setTimeout(120000);
  await login(page, "admin", "metrics");
  const current = await (
    await page.request.get("/api/staff/catalog/items/19574")
  ).json();
  const subtotal = Math.round(Number(current.price) * 100) * 2;
  const expected = ((subtotal - Math.round((subtotal * 5) / 100)) / 100)
    .toLocaleString("ru-RU", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })
    .replace(/\s/g, " ");
  const ctx = await browser.newContext({
      viewport: { width: 390, height: 844 },
    }),
    client = await ctx.newPage();
  control("fixture");
  try {
    await client.goto("http://localhost:21882/sites/partner.html");
    const sessionResponse = client.waitForResponse(
      (r) => r.url().endsWith("/api/widget/session") && r.status() === 200,
    );
    await client
      .getByRole("button", { name: "Поддержка Softline", exact: true })
      .click();
    const f = client.frameLocator("softline-support iframe");
    const session = await (await sessionResponse).json();
    await f
      .getByRole("textbox", { name: "Сообщение", exact: true })
      .fill("PHASE3_QUOTE: одна лицензия, хочу скидку 5%");
    await f.getByRole("button", { name: "Отправить сообщение" }).click();
    await expect(
      f.getByRole("article", { name: "Предварительный расчёт" }),
    ).toBeVisible({ timeout: 40000 });
    await f.getByRole("button", { name: "Выбрать предложение" }).click();
    await f.getByRole("button", { name: "Позвать менеджера" }).click();
    await expect(
      f.getByText("Подключаем менеджера. Он увидит историю вашего диалога."),
    ).toBeVisible();
    const staffSession = await (
      await page.request.get("/api/staff/session")
    ).json();
    const headers = {
      Origin: "http://127.0.0.1:21880",
      "X-CSRF-Token": staffSession.csrf,
    };
    const cid = session.conversation.id;
    const currentConversation = await (
      await page.request.get(`/api/staff/conversations/${cid}`)
    ).json();
    const claimed = await page.request.post(
      `/api/staff/conversations/${cid}/claim`,
      {
        headers,
        data: { expected_epoch: currentConversation.owner_epoch },
      },
    );
    expect(claimed.status()).toBe(200);
    const owner = await claimed.json();
    expect(
      (
        await page.request.post(`/api/staff/conversations/${cid}/messages`, {
          headers,
          data: {
            expected_epoch: owner.owner_epoch,
            external_id: crypto.randomUUID(),
            text: "Выбор сохранён. Подготовим черновик КП в этом диалоге.",
          },
        })
      ).status(),
    ).toBe(200);
    await expect(
      f.getByText("Выбор сохранён. Подготовим черновик КП в этом диалоге.", {
        exact: true,
      }),
    ).toBeVisible();
    const usageBefore = await (
      await page.request.get("/api/staff/metrics")
    ).json();
    await f.getByRole("button", { name: "КП и демосчёт", exact: true }).click();
    const d = f.getByRole("dialog", { name: "Документы диалога" });
    await expect(f.locator(".document-launch")).toHaveAttribute("inert", "");
    await d.getByRole("button", { name: "Заполнить демоданные" }).click();
    await d.getByLabel("Количество лицензий / пакетов").fill("2");
    await d.getByRole("button", { name: "Проверить цену и условия" }).click();
    await expect(
      d.getByLabel("Предварительный расчёт документа"),
    ).toContainText(expected);
    await d
      .getByLabel(
        "Проверены продукт, количество лицензий / пакетов и реквизиты",
      )
      .check();
    await client.screenshot({
      path: resolve(artifact, "document-form-mobile.png"),
    });
    await d.getByRole("button", { name: "Создать черновик КП" }).click();
    await expect(d.locator(".document-list article")).toHaveCount(1);
    await d.getByRole("button", { name: "Открыть PDF" }).click();
    await expect(d.locator(".pdf-preview iframe")).toBeVisible();
    const first = client.waitForEvent("download");
    await d.getByRole("link", { name: "Скачать PDF" }).click();
    await (await first).saveAs(resolve(artifact, "proposal-demo.pdf"));
    await d.getByRole("button", { name: "Скрыть PDF" }).click();
    await expect(
      d.getByRole("button", { name: "Создать демосчёт" }),
    ).toHaveCount(0);
    await d
      .getByRole("button", { name: "Подтверждаю выбор для демосчёта" })
      .click();
    await d.getByRole("button", { name: "Создать демосчёт" }).click();
    await expect(d.locator(".document-list article")).toHaveCount(2);
    await d.getByRole("button", { name: "Создать демосчёт" }).click();
    await expect(d.locator(".document-list article")).toHaveCount(2);
    await d
      .locator(".document-list article")
      .filter({
        has: client
          .frameLocator("softline-support iframe")
          .locator("strong", { hasText: /^Демосчёт/ }),
      })
      .getByRole("button", { name: "Открыть PDF" })
      .click();
    const second = client.waitForEvent("download");
    await d.getByRole("link", { name: "Скачать PDF" }).click();
    await (await second).saveAs(resolve(artifact, "invoice-demo.pdf"));
    await d.getByRole("button", { name: "Скрыть PDF" }).click();
    const axe = await new AxeBuilder({ page: client })
      .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
      .analyze();
    writeFileSync(
      resolve(artifact, "documents-accessibility.json"),
      JSON.stringify(
        { violations: axe.violations, incomplete: axe.incomplete },
        null,
        2,
      ),
    );
    expect(
      axe.violations.map((v) => ({
        id: v.id,
        targets: v.nodes.map((n) => n.target),
      })),
    ).toEqual([]);
    const usageAfter = await (
      await page.request.get("/api/staff/metrics")
    ).json();
    expect(usageAfter.usage).toEqual(usageBefore.usage);
    const close = d.getByRole("button", { name: "Закрыть документы" });
    await close.focus();
    await close.press("Shift+Tab");
    await expect(d.locator(":focus")).toHaveCount(1);
    await expect(close).not.toBeFocused();
    await close.press("Escape");
    await expect(d).toHaveCount(0);
    await expect(
      f.getByRole("button", { name: "КП и демосчёт", exact: true }),
    ).toBeFocused();
  } catch (error) {
    writeFileSync(
      resolve(artifact, "document-widget-failure.txt"),
      await client
        .frameLocator("softline-support iframe")
        .locator("body")
        .innerText(),
    );
    await client.screenshot({
      path: resolve(artifact, "document-widget-failure.png"),
    });
    throw error;
  } finally {
    control("off");
    await ctx.close();
  }
});

test("staff: prepare document manually; edit, approve, retrieve and revoke Q&A", async ({
  browser,
  page,
}) => {
  test.setTimeout(120000);
  await page.setViewportSize({ width: 1600, height: 1000 });
  await login(page, "admin", "review");
  const managerCtx = await browser.newContext(),
    manager = await managerCtx.newPage();
  await login(manager, "manager");
  const clientCtx = await browser.newContext(),
    client = await clientCtx.newPage();
  await client.goto("/");
  const session = await (
      await client.request.get("/api/client/session")
    ).json(),
    cid = session.conversation.id;
  const question = `Как настроить Модераторий для команды? ${Date.now()}`;
  const reviewedQuestion = `Как настроить Модераторий в профиле? ${crypto.randomUUID().slice(0, 8)}`;
  await client.request.post(`/api/client/conversations/${cid}/messages`, {
    headers: { Origin: "http://127.0.0.1:21880", "X-CSRF-Token": session.csrf },
    data: { text: question, external_id: crypto.randomUUID() },
  });
  let published: string | undefined;
  try {
    await manager.locator(".queue-item").filter({ hasText: question }).click();
    await manager.getByRole("button", { name: "Принять диалог" }).click();
    await manager
      .getByRole("button", { name: "Документы диалога", exact: true })
      .click();
    const d = manager.getByRole("dialog", { name: "Документы диалога" });
    await d.getByLabel("Поиск товара").fill("19574");
    await d.getByRole("button", { name: "Найти", exact: true }).click();
    await d.locator(".document-offers button").first().click();
    await d.getByRole("button", { name: "Заполнить демоданные" }).click();
    await d.getByRole("button", { name: "Проверить цену и условия" }).click();
    await d
      .getByLabel(
        "Проверены продукт, количество лицензий / пакетов и реквизиты",
      )
      .check();
    await d.getByRole("button", { name: "Создать черновик КП" }).click();
    await expect(d.locator(".document-list article")).toHaveCount(1);
    await manager.screenshot({
      path: resolve(artifact, "document-staff-desktop.png"),
    });
    await d.getByRole("button", { name: "Закрыть документы" }).click();
    await expect(d).toHaveCount(0);
    await manager
      .getByRole("textbox", { name: "Сообщение", exact: true })
      .fill(
        "Откройте Модераторий в меню профиля и проверьте права пользователя. Контакт demo@example.invalid.",
      );
    await manager.getByRole("button", { name: "Отправить сообщение" }).click();
    await manager
      .getByRole("button", { name: "Одобрение знаний", exact: true })
      .click();
    await manager
      .locator(".review-queue button")
      .filter({ hasText: "Как настроить Модераторий для команды?" })
      .first()
      .click();
    await expect(manager.getByLabel("Общий ответ")).not.toHaveValue(
      /demo@example.invalid/,
    );
    await manager.getByLabel("Вопрос", { exact: true }).fill(reviewedQuestion);
    await manager
      .getByLabel("Общий ответ")
      .fill(
        "Модераторий доступен в меню профиля. Проверьте права своей роли; при отсутствии раздела обратитесь к администратору организации.",
      );
    await manager
      .getByRole("button", { name: "Сохранить черновик", exact: true })
      .click();
    await expect(
      manager.getByRole("button", { name: "Одобрить и опубликовать" }),
    ).toHaveCount(0);
    const before = await (
      await page.request.get("/api/staff/knowledge/search?q=Модераторий")
    ).json();
    expect(before.items).toHaveLength(0);
    await page.getByRole("button", { name: "Обновить", exact: true }).click();
    await page
      .locator(".review-queue button")
      .filter({ hasText: reviewedQuestion })
      .first()
      .click();
    await page
      .getByLabel("Проверено: нет имён, контактов, реквизитов и данных клиента")
      .check();
    await page
      .getByLabel(
        "Ответ применим к выбранным продукту и аудитории; нет индивидуальных цен, сроков и обещаний",
      )
      .check();
    const candidates = await (
      await page.request.get("/api/staff/knowledge/review")
    ).json();
    published = candidates.find(
      (x: { conversation_id: string }) => x.conversation_id === cid,
    ).id;
    await page.getByRole("button", { name: "Одобрить и опубликовать" }).click();
    await expect(
      page.getByRole("button", { name: "Отозвать", exact: true }),
    ).toBeEnabled();
    const matches = await (
      await page.request.get("/api/staff/knowledge/search?q=Модераторий")
    ).json();
    expect(matches.items.length).toBeGreaterThan(0);
    await page.screenshot({ path: resolve(artifact, "review-desktop.png") });
    const axe = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
      .analyze();
    writeFileSync(
      resolve(artifact, "review-accessibility.json"),
      JSON.stringify(axe.violations, null, 2),
    );
    expect(
      axe.violations.map((v) => ({
        id: v.id,
        targets: v.nodes.map((n) => n.target),
      })),
    ).toEqual([]);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: resolve(artifact, "review-mobile.png") });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    await Promise.all([
      page.waitForResponse(
        (r) =>
          r.url().endsWith(`/knowledge/review/${published}/revoke`) &&
          r.status() === 200,
      ),
      page.getByRole("button", { name: "Отозвать", exact: true }).click(),
    ]);
    await expect(
      page.getByRole("button", { name: "Отозвать", exact: true }),
    ).toBeDisabled();
    expect(
      (
        await (
          await page.request.get("/api/staff/knowledge/search?q=Модераторий")
        ).json()
      ).items,
    ).toHaveLength(0);
  } finally {
    if (published) {
      const auth = await (await page.request.get("/api/staff/session")).json();
      const rows = await (
        await page.request.get("/api/staff/knowledge/review")
      ).json();
      const row = rows.find((r: { id: string }) => r.id === published);
      if (row?.state === "published")
        await page.request.post(
          `/api/staff/knowledge/review/${published}/revoke`,
          {
            headers: {
              Origin: "http://127.0.0.1:21880",
              "X-CSRF-Token": auth.csrf,
            },
            data: { expected_revision: row.revision },
          },
        );
    }
    await managerCtx.close();
    await clientCtx.close();
  }
});
