import assert from "node:assert/strict";
import test from "node:test";
import { extractFilename } from "../src/lib/download.ts";
import { deriveRunningTasks, eventLabelKey } from "../src/lib/events.ts";

test("extractFilename prefers UTF-8 filename* and falls back cleanly", () => {
  assert.equal(
    extractFilename(
      `attachment; filename="writeup-ch1.docx"; filename*=UTF-8''%E6%B5%8B%E8%AF%95-WP.docx`,
      "fallback.docx",
    ),
    "测试-WP.docx",
  );
  assert.equal(
    extractFilename(`attachment; filename="backup-2026.db"`, "fallback.db"),
    "backup-2026.db",
  );
  assert.equal(extractFilename(null, "fallback.zip"), "fallback.zip");
});

test("deriveRunningTasks pairs dispatched and finished task events", () => {
  const events = [
    {
      id: 1,
      project_id: "proj_001",
      challenge_id: "ch_001",
      kind: "task.dispatched",
      payload: { task_type: "explore", worker: "claude-a", intent_id: "i001" },
      created_at: "2026-11-28T10:00:00Z",
    },
    {
      id: 2,
      project_id: "proj_001",
      challenge_id: "ch_001",
      kind: "task.dispatched",
      payload: { task_type: "explore", worker: "claude-b", intent_id: "i002" },
      created_at: "2026-11-28T10:01:00Z",
    },
    {
      id: 3,
      project_id: "proj_001",
      challenge_id: "ch_001",
      kind: "task.finished",
      payload: { task_type: "explore", worker: "claude-a", intent_id: "i001", outcome: "success" },
      created_at: "2026-11-28T10:02:00Z",
    },
  ];
  const running = deriveRunningTasks(events);
  assert.equal(running.length, 1);
  assert.equal(running[0].worker, "claude-b");
  assert.equal(running[0].task_type, "explore");
  assert.equal(running[0].project_id, "proj_001");
});

test("eventLabelKey maps known events and returns null for unknown", () => {
  assert.equal(eventLabelKey("task.dispatched"), "ev.task.dispatched");
  assert.equal(eventLabelKey("unknown.custom"), null);
});
