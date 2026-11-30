/** Accept only raster screenshots belonging to the displayed challenge. */
export function writeupAssetUrl(source: string | undefined, challengeId: string): string | null {
  if (!source) return null;
  const prefix = `/challenges/${encodeURIComponent(challengeId)}/writeup/assets/`;
  const localPrefix = `/api/zorvyn${prefix}`;
  const prefixes = [localPrefix, prefix, "assets/", "./assets/", "screenshots/", "./screenshots/"];
  const matched = prefixes.find((p) => source.startsWith(p));
  const filename = matched ? source.slice(matched.length) : null;
  // A single literal filename rejects traversal, URL parameters, percent-encoded
  // separators and active formats such as SVG before the browser sees a URL.
  if (!filename || !/^[a-zA-Z0-9][a-zA-Z0-9._-]*\.(?:png|jpe?g|webp|gif)$/i.test(filename)) {
    return null;
  }
  return `${localPrefix}${filename}`;
}
