import fs from "node:fs";

const origin = process.env.PUBLIC_SUPPORT_ORIGIN;
if (origin) {
  const url = new URL(origin);
  if (url.protocol !== "https:" || url.origin !== origin) {
    throw new Error("PUBLIC_SUPPORT_ORIGIN must be a canonical HTTPS origin");
  }
  for (const name of ["store", "partner"]) {
    const path = `public/sites/${name}.html`;
    const html = fs.readFileSync(path, "utf8");
    fs.writeFileSync(
      path,
      html
        .replaceAll("http://127.0.0.1:21880", origin)
        .replace("Локальный сайт · витрина", "Демонстрационный сайт · витрина")
        .replace("Независимый локальный сайт", "Независимый сайт"),
    );
  }
}
