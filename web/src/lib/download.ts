/**
 * Unified binary download helper via /api/zorvyn/* BFF proxy.
 * Parses FastAPI error detail on non-2xx responses and extracts UTF-8 filename
 * from Content-Disposition when available.
 */
export function extractFilename(disposition: string | null, fallback: string): string {
  if (!disposition) return fallback;
  const star = disposition.match(/filename\*=UTF-8''([^;\s]+)/i);
  if (star?.[1]) {
    try {
      return decodeURIComponent(star[1]);
    } catch {
      // fall through
    }
  }
  const plain = disposition.match(/filename="([^"]+)"/i);
  return plain?.[1] ?? fallback;
}

export async function downloadFromApi(url: string, fallbackFilename: string): Promise<string> {
  const response = await fetch(url);
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const data = (await response.json()) as { detail?: unknown };
      if (typeof data?.detail === "string" && data.detail) {
        detail = data.detail;
      }
    } catch {
      // ignore non-JSON body
    }
    throw new Error(detail);
  }
  const filename = extractFilename(response.headers.get("content-disposition"), fallbackFilename);
  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  try {
    const anchor = document.createElement("a");
    anchor.href = objectUrl;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
  } finally {
    URL.revokeObjectURL(objectUrl);
  }
  return filename;
}
