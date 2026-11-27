import test from "node:test";
import assert from "node:assert/strict";
import { validWidgetOrigin } from "../src/widgetOrigin.ts";

test("widget handshake supports canonical HTTPS parents and local development", () => {
  for (const origin of [
    "https://demo.itc-hub.ru",
    "https://example.org:8443",
    "http://localhost:21882",
    "http://127.0.0.1:21882",
  ])
    assert.equal(validWidgetOrigin(origin), true, origin);
});

test("widget handshake rejects non-origin and ambiguous parent values", () => {
  for (const origin of [
    null,
    "null",
    "http://public.example",
    "https://user:pass@example.org",
    "https://example.org/",
    "https://example.org?q=x",
    "https://example.org#x",
    "https://EXAMPLE.org",
    "https://example.org:443",
    "https://example.org:0",
    "https://example.org:65536",
    "https://example.org\\@evil.org",
    "https://example.org\n",
    "https://*.example.org",
    "https://example..org",
  ])
    assert.equal(validWidgetOrigin(origin), false, String(origin));
});
