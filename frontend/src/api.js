export class ApiError extends Error {
  constructor(status, detail) {
    super(typeof detail === "string" ? detail : "Request failed");
    this.status = status;
    this.detail = detail;
  }
}

/** JSON fetch wrapper. `pin` is sent as X-Shop-Pin and never stored by this module. */
export async function api(path, { method = "GET", body, pin, form, raw = false } = {}) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (pin) headers["X-Shop-Pin"] = pin;
  let response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: form ?? (body !== undefined ? JSON.stringify(body) : undefined),
    });
  } catch {
    throw new ApiError(0, "Server se connect nahi ho paya");
  }
  const isJson = (response.headers.get("content-type") || "").includes("application/json");
  if (!response.ok) {
    const data = isJson ? await response.json().catch(() => null) : null;
    throw new ApiError(response.status, data?.detail ?? response.statusText);
  }
  if (raw) return response;
  return isJson ? response.json() : null;
}

export function errorText(error) {
  const detail = error?.detail ?? error?.message;
  if (!detail) return "Kuch gadbad ho gayi";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((d) => d.msg).join(", ");
  return detail.advance_warning || detail.warning || detail.prompt || detail.code || "Kuch gadbad ho gayi";
}
