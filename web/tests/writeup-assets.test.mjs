import assert from "node:assert/strict";
import test from "node:test";
import { writeupAssetUrl } from "../src/lib/writeup-assets.ts";

test("maps same-challenge screenshots to the byte-preserving local proxy", () => {
  assert.equal(
    writeupAssetUrl("/challenges/ch-1/writeup/assets/step-01.png", "ch-1"),
    "/api/zorvyn/challenges/ch-1/writeup/assets/step-01.png",
  );
  assert.equal(
    writeupAssetUrl("/api/zorvyn/challenges/ch-1/writeup/assets/evidence.jpeg", "ch-1"),
    "/api/zorvyn/challenges/ch-1/writeup/assets/evidence.jpeg",
  );
  assert.equal(
    writeupAssetUrl("assets/step-01.webp", "ch-1"),
    "/api/zorvyn/challenges/ch-1/writeup/assets/step-01.webp",
  );
});

test("blocks remote images, other challenges and ambiguous local paths", () => {
  for (const source of [
    "https://example.com/track.png",
    "//example.com/track.png",
    "data:image/png;base64,AAAA",
    "blob:https://example.com/image",
    "/challenges/ch-2/writeup/assets/step.png",
    "/challenges/ch-1/attachments/step.png",
    "/challenges/ch-1/writeup/assets/../step.png",
    "/challenges/ch-1/writeup/assets/%2e%2e%2fstep.png",
    "/challenges/ch-1/writeup/assets/%252e%252e%252fstep.png",
    "/challenges/ch-1/writeup/assets/step.png?redirect=https://example.com",
    "/challenges/ch-1/writeup/assets/step.png#fragment",
    "/challenges/ch-1/writeup/assets/step.svg",
    "assets/folder/step.png",
    "assets/step\\image.png",
    "assets/.hidden.png",
    "assets/step%00.png",
    "",
  ]) {
    assert.equal(writeupAssetUrl(source, "ch-1"), null, source);
  }
});
