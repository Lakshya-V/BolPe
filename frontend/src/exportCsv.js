import { api } from "./api.js";

/** PIN-protected CSV download (the server verifies X-Shop-Pin). */
export async function exportCsv(pin) {
  const response = await api("/api/export/csv", { pin, raw: true });
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = `bolpe-khata-${new Date().toISOString().slice(0, 10)}.csv`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  return true;
}
