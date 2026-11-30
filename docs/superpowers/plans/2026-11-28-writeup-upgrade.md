# CTF Writeup Upgrade Implementation Plan

> **For agentic workers:** Use subagent-driven-development to implement the approved plan. Preserve the current uncommitted workspace changes; do not commit or reset them.

**Goal:** Generate independent submit/rookie writeups from actual solve evidence, display challenge screenshots, and export both versions with images.

**Architecture:** Keep the legacy writeup table as a compatibility projection and add versioned storage. Store bounded structured evidence and raster assets beside the database. Dispatcher uploads evidence before cleanup; generation uses immutable evidence snapshots and separate model requests per mode.

**Tech Stack:** FastAPI, SQLite, Python, Next.js, python-docx, existing Worker CLI/browser tooling.

### Server and model generation

- [x] Add failing integration tests for idempotent historical-to-rookie migration, separate system prompts, dual storage, evidence isolation, and invalid modes.
- [x] Add version/evidence tables and a migration which only imports legacy rows without any versioned records.
- [x] Package both supplied SKILL.md files byte-for-byte as server resources.
- [x] Extend generation with submit/rookie/both; preserve legacy call signatures and route aliases where practical. Both mode performs independent calls and saves results separately.
- [x] Add bounded JSON evidence ingestion and challenge-scoped raster serving. Build structured context from evidence, attachments and verified flags; label missing evidence explicitly.
- [x] Refresh solved WP when evidence arrives after automatic generation; persist generation error state.

### Worker evidence (parallel agent)

- [x] Verify existing Playwright CLI screenshot integration and adapt the kit to that runtime.
- [x] Prompt bootstrap/explore to save effective steps, actual EXP, flag output and init/trigger/flag screenshot manifest.
- [x] Collect evidence before worker/task cleanup; upload failures remain nonfatal. Cover behavior with Worker tests.

### Exports (parallel agent)

- [x] Add failing tests for DOCX embedded images and ZIP variant/asset paths.
- [x] Add strict image resolver, DOCX raster embedding and offline markdown asset rewriting.
- [x] Export selected mode or both modes through existing competition routes.

### Frontend (parallel agent)

- [x] Add generation mode picker (default submit), independent version switching and generation polling.
- [x] Render only same-challenge raster assets and preserve binary API proxy responses.
- [x] Pass selected mode to DOCX and competition export routes.

### Verification

- [x] Baseline: `.venv/Scripts/python.exe -m pytest tests/test_writeup.py tests/test_db_migrations.py -q` — 28 passed.
- [x] Run new focused tests, existing relevant suites and TypeScript/build checks.
- [x] Review integration contracts, evidence/cleanup timing, migration restart behavior, and artifact paths; document material limits.


## Verification results

- Final full backend suite: **419 passed, 5 skipped** (40.32s).
- Fresh Worker-focused suite after its final change: **45 passed, 5 skipped**.
- Fresh frontend ESLint, TypeScript and screenshot source tests: passed (2 source tests).
- Frontend production build and isolated desktop/mobile browser checks: passed.
- LocalBackend helper execution, bounded Unicode transfer, actual Playwright CLI screenshot and BFF binary round trip: passed.
- Offline Python wheel build: passed; both skill files are packaged byte-for-byte.
- Independent review fixes: refresh both stored modes for late evidence, recover interrupted generation status on restart, prefer confirmed-flag evidence, degrade malformed DOCX images, enforce Worker wire/schema bounds, and wait for task finalizers before cleanup.
- Worker Docker image build/container screenshot execution remains unverified: Docker daemon unavailable. No production model calls or service restarts performed.
