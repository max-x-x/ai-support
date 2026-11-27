export function validWidgetOrigin(value: string | null): boolean {
  if (!value) return false;
  try {
    const url = new URL(value);
    if (url.origin !== value) return false;
    if (url.protocol === "https:") {
      return (
        /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$/.test(
          url.hostname,
        ) &&
        url.hostname.length <= 253 &&
        url.port !== "0"
      );
    }
    return (
      url.protocol === "http:" &&
      ["localhost", "127.0.0.1"].includes(url.hostname) &&
      url.port !== "" &&
      url.port !== "0"
    );
  } catch {
    return false;
  }
}
