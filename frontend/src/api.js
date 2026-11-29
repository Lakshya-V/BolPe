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

/**
 * POST a FormData body like `api`, but report when the upload itself has finished
 * (fetch can't), so the screen can switch from "Sending audio…" to "Thinking…".
 */
export function uploadForm(path, form, { onUploaded, timeoutMs = 30000 } = {}) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", path);
    xhr.timeout = timeoutMs;
    let uploaded = false;
    const markUploaded = () => {
      if (!uploaded) {
        uploaded = true;
        onUploaded?.();
      }
    };
    xhr.upload.onload = markUploaded;
    xhr.onload = () => {
      markUploaded();
      let data = null;
      try {
        data = JSON.parse(xhr.responseText);
      } catch {
        /* not JSON */
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data);
      else reject(new ApiError(xhr.status, data?.detail ?? (xhr.statusText || "Audio bhejne mein dikkat aayi")));
    };
    xhr.onerror = () => reject(new ApiError(0, "Audio server tak nahi pahunchi — internet check karke dobara boliye"));
    xhr.ontimeout = () => reject(new ApiError(0, "Server ne jawab nahi diya — dobara boliye ya likhiye"));
    xhr.send(form);
  });
}

export function errorText(error) {
  const detail = error?.detail ?? error?.message;
  if (!detail) return "Kuch gadbad ho gayi";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((d) => d.msg).join(", ");
  return detail.advance_warning || detail.warning || detail.prompt || detail.code || "Kuch gadbad ho gayi";
}
