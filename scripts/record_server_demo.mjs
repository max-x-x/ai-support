// Continuous browser recording against the deployed HTTPS application.
// No mocks, route interception, injected UI or hidden model calls.
import { chromium, request, expect } from "../frontend/node_modules/@playwright/test/index.mjs";
import fs from "node:fs/promises";
import path from "node:path";

const base = "https://support.itc-hub.ru";
const root = path.resolve(import.meta.dirname, "..");
const out = path.join(root, "artifacts/submission");
const accounts = process.env.SERVER_ACCOUNTS_FILE;
if (!accounts) throw Error("Set SERVER_ACCOUNTS_FILE to the private new-server accounts file");
const account = JSON.parse(await fs.readFile(accounts, "utf8")).find(a => a.role === "admin");
const auth = await request.newContext({ baseURL: base, extraHTTPHeaders: { Origin: base } });
const login = await auth.post("/api/staff/login", { data: { email: account.email, password: account.password } });
if (!login.ok()) throw Error("Staff authentication failed");
const csrf = (await login.json()).csrf;
const before = await (await auth.get("/api/staff/agent")).json();
if (!before.available || before.permit.kind !== "daily" || Number(before.permit.cap_rub) !== 150) {
  throw Error("The authorized 150 RUB daily policy must be available before recording");
}
const browser = await chromium.launch();
await fs.mkdir(out, { recursive: true });
const context = await browser.newContext({
  storageState: await auth.storageState(), viewport: { width: 1440, height: 1000 },
  recordVideo: { dir: out, size: { width: 1440, height: 1000 } },
});
const page = await context.newPage();
page.setDefaultTimeout(15000);
let conversationId;
const marks = [];
const started = Date.now();
const mark = (text) => {
  marks.push({ seconds: (Date.now() - started) / 1000, text });
  console.log(text);
};
const pause = ms => page.waitForTimeout(ms);
page.on("response", async response => {
  if (new URL(response.url()).pathname === "/api/widget/session" && response.ok()) {
    const body = await response.json().catch(() => null);
    conversationId = body?.conversation?.id ?? conversationId;
  }
});
let completed = false;
try {
  mark("Реальный HTTPS-стенд: встраиваемый виджет на отдельном сайте");
  await page.goto("https://demo.itc-hub.ru/");
  await pause(3500);
  await page.getByRole("button", { name: "Поддержка Softline", exact: true }).click();
  const widget = page.frameLocator("softline-support iframe");
  const prompt = "Предложение 19574, MDaemon: новая лицензия для юрлица, 5 пользователей. Нужен один пакет на год и предварительный расчёт со скидкой 5%.";
  await widget.getByRole("textbox", { name: "Сообщение", exact: true }).fill(prompt);
  await pause(2000);
  mark("Настоящая модель через Polza: поиск предложения и серверный расчёт скидки");
  await widget.getByRole("button", { name: "Отправить сообщение" }).click();
  await expect(widget.locator(".message-row:not(.own) .message-text").first()).toBeVisible({ timeout: 180000 });
  await expect(widget.locator(".chat-product").first()).toBeVisible();
  await expect(widget.getByLabel("Предварительный расчёт", { exact: true })).toBeVisible();
  mark("Ответ получен: товар, подтверждённая цена из каталога и скидка 5%");
  await widget.locator(".chat-product").first().scrollIntoViewIfNeeded();
  await pause(4500);
  await widget.getByRole("button", { name: "Выбрать предложение", exact: true }).first().click();
  await widget.getByLabel("Предварительный расчёт", { exact: true }).scrollIntoViewIfNeeded();
  await pause(4500);
  await widget.getByRole("button", { name: "Вопрос решён", exact: true }).click();
  mark("КП: выбранный товар, отдельные демореквизиты и проверка цены");
  await widget.getByRole("button", { name: "КП и демосчёт", exact: true }).click();
  const doc = widget.getByRole("dialog", { name: "Документы диалога" });
  await doc.getByRole("button", { name: "Заполнить демоданные" }).click();
  await pause(2500);
  await doc.getByRole("button", { name: "Проверить цену и условия" }).click();
  await doc.getByLabel("Проверены продукт, количество лицензий / пакетов и реквизиты").check();
  await pause(2500);
  await doc.getByRole("button", { name: "Создать черновик КП" }).click();
  await expect(doc.locator(".document-list article")).toHaveCount(1);
  await doc.getByRole("button", { name: "Открыть PDF", exact: true }).click();
  await expect(doc.locator(".pdf-preview iframe")).toBeVisible();
  let download = page.waitForEvent("download");
  await doc.getByRole("link", { name: "Скачать PDF" }).click();
  await (await download).saveAs(path.join(out, "proposal-demo.pdf"));
  await pause(3500);
  await doc.getByRole("button", { name: "Скрыть PDF" }).click();
  mark("Подтверждение клиента и демосчёт — без реального платежа");
  await doc.getByRole("button", { name: "Подтверждаю выбор для демосчёта" }).click();
  await doc.getByRole("button", { name: "Создать демосчёт" }).click();
  await expect(doc.locator(".document-list article")).toHaveCount(2);
  const invoice = doc.locator(".document-list article").filter({ has: widget.locator("strong", { hasText: /^Демосчёт/ }) });
  await invoice.getByRole("button", { name: "Открыть PDF" }).click();
  download = page.waitForEvent("download");
  await doc.getByRole("link", { name: "Скачать PDF" }).click();
  await (await download).saveAs(path.join(out, "invoice-demo.pdf"));
  await pause(3500);
  await doc.press("Escape");
  mark("Передача менеджеру сохраняет историю, выбор товара и документы");
  await widget.getByRole("button", { name: "Позвать менеджера", exact: true }).click();
  await pause(1500);
  await page.goto(base + "/admin");
  const conversation = page.locator(".queue-item").filter({ hasText: prompt.slice(0, 40) });
  await expect(conversation).toBeVisible();
  await conversation.click();
  await page.getByRole("button", { name: "Принять диалог" }).click();
  await pause(2000);
  await page.getByRole("textbox", { name: "Сообщение", exact: true }).fill("Перед оформлением сверьте продукт, редакцию и количество лицензий или пакетов. Итоговые условия поставки подтверждает менеджер.");
  await page.getByRole("button", { name: "Отправить сообщение" }).click();
  await pause(2000);
  mark("Новые знания: ответ менеджера поступает на ручную проверку");
  await page.getByRole("navigation", { name: "Разделы кабинета" }).getByRole("button", { name: "Одобрение знаний", exact: true }).click();
  const candidate = page.locator(".review-queue button").filter({ hasText: prompt.slice(0, 40) });
  await expect(candidate).toBeVisible();
  await candidate.click();
  await page.getByLabel("Вопрос", { exact: true }).fill("Что проверить в предварительном расчёте перед оформлением?");
  await page.getByRole("button", { name: "Сохранить черновик", exact: true }).click();
  await pause(1200);
  await page.getByLabel("Проверено: нет имён, контактов, реквизитов и данных клиента").check();
  await page.getByLabel("Ответ применим к выбранным продукту и аудитории; нет индивидуальных цен, сроков и обещаний").check();
  await page.getByRole("button", { name: "Одобрить и опубликовать" }).click();
  await expect(page.getByRole("button", { name: "Отозвать", exact: true })).toBeEnabled();
  await pause(3500);
  mark("Постоянная работа ИИ: суточный бюджет 150 ₽, фактические списания и резерв");
  await page.getByRole("navigation", { name: "Разделы кабинета" }).getByRole("button", { name: "ИИ-агент", exact: true }).click();
  await expect(page.getByLabel("Лимит на сутки, ₽")).toBeVisible();
  await pause(6000);
  await page.screenshot({ path: path.join(out, "agent-server.png") });
  mark("Каталог и база знаний обновляются ежедневно; история версий доступна команде");
  await page.getByRole("navigation", { name: "Разделы кабинета" }).getByRole("button", { name: "Импорты", exact: true }).click();
  await pause(5000);
  await page.screenshot({ path: path.join(out, "updates-server.png") });
  mark("Тот же виджет на другом сайте: ответ менеджера остаётся в диалоге");
  await page.goto("https://demo.itc-hub.ru/");
  await page.getByRole("button", { name: "Поддержка Softline", exact: true }).click();
  await expect(widget.getByText("Перед оформлением сверьте продукт, редакцию и количество лицензий или пакетов. Итоговые условия поставки подтверждает менеджер.", { exact: true })).toBeVisible();
  await pause(4500);
  await page.screenshot({ path: path.join(out, "widget-server.png") });
  completed = true;
} finally {
  const duration = (Date.now() - started) / 1000;
  await context.storageState({ path: path.join(root, ".runtime/deployment/recording-storage.json") });
  await fs.chmod(path.join(root, ".runtime/deployment/recording-storage.json"), 0o600);
  await context.close();
  const raw = await page.video().path();
  await fs.writeFile(path.join(out, "recording.json"), JSON.stringify({ completed, conversation_id: conversationId, raw, duration, marks }, null, 2));
  // Withdraw only this demo's published knowledge; retain history and synthetic documents.
  if (conversationId) {
    const rows = await (await auth.get("/api/staff/knowledge/review")).json();
    for (const row of rows.filter(r => r.conversation_id === conversationId && r.state === "published")) {
      const response = await auth.post(`/api/staff/knowledge/review/${row.id}/revoke`, { headers: { "X-CSRF-Token": csrf }, data: { expected_revision: row.revision, privacy_reviewed: true, general_knowledge: true } });
      if (!response.ok()) console.error("Demo knowledge withdrawal requires attention");
    }
  }
  await auth.post("/api/staff/logout", { headers: { "X-CSRF-Token": csrf }, data: {} });
  await auth.dispose();
  await browser.close();
}
