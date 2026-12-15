/**
 * Typed client for the zorvyn-server REST API, reached through the Next.js BFF
 * proxy at /api/zorvyn/* so the browser never talks to :8000 directly.
 */

export type WorkerType = "claudecode" | "codex" | "pi" | "mock";
export type TaskType = "bootstrap" | "reason" | "explore";
export type ExecutionMode = "container" | "local";

export type WorkerCategory = "web" | "pwn" | "crypto" | "reverse" | "misc" | "other";

export interface WorkerConfigOut {
  id: string;
  name: string;
  type: WorkerType;
  task_types: TaskType[];
  /** 擅长的 CTF 分类；空 = 万能 worker。 */
  categories: WorkerCategory[];
  max_running: number;
  priority: number;
  enabled: boolean;
  env: Record<string, string>;
  created_at: string;
  updated_at: string;
}

export interface WorkerUpsert {
  name: string;
  type: WorkerType;
  task_types: TaskType[];
  categories?: WorkerCategory[];
  max_running: number;
  priority: number;
  enabled: boolean;
  env: Record<string, string>;
}

export interface RuntimeConfig {
  max_workers: number;
  max_running_projects: number;
  max_project_workers: number;
  interval: number;
  healthcheck_timeout: number;
  worker_healthcheck: "startup_only" | "disabled";
  execution: ExecutionMode;
  prompt_group: string;
}

export interface TasksConfig {
  bootstrap: { timeout: number; conclude_timeout: number };
  reason: { timeout: number; max_intents: number };
  explore: { timeout: number; conclude_timeout: number };
}

export interface ContainerConfig {
  image: string;
  network_mode: string;
  completed_action: "stop" | "remove" | "keep";
  cap_add: string[];
  /** 题目附件宿主机根目录；空 = 默认 ~/.local/share/zorvyn/attachments */
  attachments_dir?: string | null;
  /** CPU 核数上限（如 2.0）；空 = 不限制 */
  cpu_limit?: number | null;
  /** 内存上限（如 4g / 2048m）；空 = 不限制 */
  mem_limit?: string | null;
  /** 进程数上限；空 = 不限制 */
  pids_limit?: number | null;
}

export interface LocalConfig {
  workspace_root: string;
}

export interface AppConfig {
  config_version: number;
  runtime: RuntimeConfig;
  tasks: TasksConfig;
  container: ContainerConfig | null;
  local: LocalConfig | null;
  common_env: Record<string, string>;
  workers: WorkerConfigOut[];
  updated_at: string;
}

export interface AppConfigUpdate {
  runtime: RuntimeConfig;
  tasks: TasksConfig;
  container: ContainerConfig | null;
  local: LocalConfig | null;
  common_env: Record<string, string>;
}

export interface WorkerTestResult {
  ok: boolean;
  status: number;
  detail: string;
  latency_ms: number;
}

export interface DispatcherStatus {
  online: boolean;
  last_poll_at: string | null;
  seconds_since_poll: number | null;
  interval: number;
  enabled_workers: number;
}

export interface ZorvynEvent {
  id: number;
  project_id: string | null;
  challenge_id: string | null;
  kind: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface ProjectMeta {
  id: string;
  title: string;
  status: "active" | "stopped" | "completed";
  bootstrap_enabled: boolean;
  created_at: string;
  reason: { worker: string; trigger: string; started_at: string; last_heartbeat_at: string } | null;
  /** CTF 分类（challenge 冗余写入）；纯 agent 项目为 null。 */
  category?: string | null;
}

export interface ProjectSummary extends ProjectMeta {
  fact_count: number;
  intent_count: number;
  working_intent_count: number;
  unclaimed_intent_count: number;
  hint_count: number;
}

export interface Fact {
  id: string;
  description: string;
}

export interface ZorvynIntent {
  id: string;
  from: string[];
  to: string | null;
  description: string;
  creator: string;
  worker: string | null;
  last_heartbeat_at: string | null;
  created_at: string;
  concluded_at: string | null;
  /** 最近一次 task.dispatched 的时间（过程轨时间窗起点；未派发为 null）。 */
  dispatched_at: string | null;
}

export interface ZorvynHint {
  id: string;
  content: string;
  creator: string;
  created_at: string;
}

export interface ProjectDetail {
  project: ProjectMeta;
  facts: Fact[];
  intents: ZorvynIntent[];
  hints: ZorvynHint[];
}

export class ZorvynApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** 从错误响应体提取人话：FastAPI 422 的 detail 是 {loc,msg}[]，直接 String() 会显示 "[object Object]"。 */
function extractDetail(data: unknown, fallback: string): string {
  if (data && typeof data === "object" && "detail" in data) {
    const raw = (data as { detail: unknown }).detail;
    if (typeof raw === "string") return raw;
    if (Array.isArray(raw)) {
      return raw
        .map((item) =>
          item && typeof item === "object" && "msg" in item
            ? String((item as { msg: unknown }).msg)
            : String(item),
        )
        .join("; ");
    }
    if (raw != null) return String(raw);
  }
  return fallback;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/zorvyn${path}`, {
    ...init,
    headers: { "content-type": "application/json", ...(init?.headers ?? {}) },
  });
  const text = await response.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }
  if (!response.ok) {
    throw new ZorvynApiError(response.status, extractDetail(data, `HTTP ${response.status}`));
  }
  return data as T;
}

export const fetchConfig = () => request<AppConfig>("/config");

export const fetchConfigVersion = () =>
  request<{ config_version: number }>("/config/version");

export const updateConfig = (body: AppConfigUpdate) =>
  request<AppConfig>("/config", { method: "PUT", body: JSON.stringify(body) });

export const createWorker = (body: WorkerUpsert) =>
  request<WorkerConfigOut>("/config/workers", { method: "POST", body: JSON.stringify(body) });

export const updateWorker = (id: string, body: WorkerUpsert) =>
  request<WorkerConfigOut>(`/config/workers/${id}`, {
    method: "PUT",
    body: JSON.stringify(body),
  });

export const deleteWorker = (id: string) =>
  request<void>(`/config/workers/${id}`, { method: "DELETE" });

export const testWorker = (id: string, timeout = 15) =>
  request<WorkerTestResult>(`/config/workers/${id}/test?timeout=${timeout}`, { method: "POST" });

export const resetWorkerCooldown = (id: string) =>
  request<{ ok: boolean; worker: string; cleared: number }>(
    `/config/workers/${id}/reset-cooldown`,
    { method: "POST" },
  );

export const fetchDispatcherStatus = () =>
  request<DispatcherStatus>("/config/dispatcher-status");

export interface WorkerRuntimeTask {
  project_id: string;
  title: string;
  task_type: "explore" | "reason";
  intent_id?: string;
}

export interface WorkerRuntimeStatus {
  id: string;
  name: string;
  enabled: boolean;
  max_running: number;
  categories: string[];
  task_types: string[];
  running_slots: number;
  active_tasks: WorkerRuntimeTask[];
  health: "healthy" | "unhealthy" | "quota_error";
  cooldown_seconds: number;
  failure_streak: number;
}

export const fetchWorkersRuntime = () =>
  request<WorkerRuntimeStatus[]>("/config/workers/runtime");

export const fetchEvents = (params: {
  since_id?: number;
  before_id?: number;
  limit?: number;
  project_id?: string;
  challenge_id?: string;
  latest?: boolean;
  exclude_kind?: string;
  include_kind?: string;
} = {}) => {
  const search = new URLSearchParams();
  if (params.since_id !== undefined) search.set("since_id", String(params.since_id));
  if (params.before_id !== undefined) search.set("before_id", String(params.before_id));
  if (params.limit !== undefined) search.set("limit", String(params.limit));
  if (params.project_id) search.set("project_id", params.project_id);
  if (params.challenge_id) search.set("challenge_id", params.challenge_id);
  if (params.latest) search.set("latest", "true");
  if (params.exclude_kind) search.set("exclude_kind", params.exclude_kind);
  if (params.include_kind) search.set("include_kind", params.include_kind);
  const query = search.toString();
  return request<ZorvynEvent[]>(`/events${query ? `?${query}` : ""}`);
};

export const fetchProjects = () => request<ProjectSummary[]>("/projects");

export interface StagnantProjectsResponse {
  project_ids: string[];
  entries: { project_id: string; title: string; minutes_idle: number; open_intents: number }[];
}

/** 当前判定为停滞的项目（服务端判定，粘性状态不随事件窗口挤压丢失）。 */
export const fetchStagnantProjects = () =>
  request<StagnantProjectsResponse>("/projects/stagnant");

export const fetchProject = (id: string) =>
  request<ProjectDetail>(`/projects/${id}`);

export const createHint = (projectId: string, content: string, creator = "human") =>
  request<ZorvynHint>(`/projects/${projectId}/hints`, {
    method: "POST",
    body: JSON.stringify({ content, creator }),
  });

export const fetchProjectExport = (
  projectId: string,
  format: "yaml" | "timeline" = "yaml",
) => request<string>(`/projects/${projectId}/export?format=${format}`);

// --------------------------------------------------------------------- CTF domain

export type ChallengeCategory = "web" | "pwn" | "crypto" | "reverse" | "misc" | "other";
export type ChallengeStatus = "running" | "paused" | "solved";
export type FlagResult = "pending" | "correct" | "wrong";

export interface Competition {
  id: string;
  name: string;
  notes: string;
  flag_prefix?: string;
  auto_writeup?: boolean;
  auto_cleanup_container?: boolean;
  archived_at?: string | null;
  created_at: string;
}

export interface CompetitionSummary extends Competition {
  challenge_count: number;
  solved_count: number;
}

export interface Challenge {
  id: string;
  competition_id: string;
  project_id: string | null;
  title: string;
  category: ChallengeCategory;
  difficulty: number;
  points: number;
  priority?: number;
  description: string;
  env_url: string;
  goal_text: string;
  solved_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ChallengeSummary extends Challenge {
  status: ChallengeStatus;
  project: ProjectSummary | null;
  attachment_count: number;
  /** 最新一条验证正确的 flag（后端旧版本可能不带）。 */
  flag?: string | null;
}

export interface ChallengeUpsert {
  competition_id: string;
  title: string;
  category: ChallengeCategory;
  difficulty: number;
  points: number;
  priority?: number;
  initial_status?: "active" | "stopped";
  description: string;
  env_url: string;
  goal_text: string;
  hints?: { content: string; creator: string }[];
}

export interface ChallengeFlag {
  id: number;
  challenge_id: string;
  flag: string;
  result: FlagResult;
  source: string;
  note: string;
  created_at: string;
}

export const fetchCompetitions = () =>
  request<CompetitionSummary[]>("/competitions");

export const createCompetition = (body: {
  name: string;
  notes?: string;
  flag_prefix?: string;
  auto_writeup?: boolean;
  auto_cleanup_container?: boolean;
}) =>
  request<Competition>("/competitions", { method: "POST", body: JSON.stringify(body) });

export const updateCompetition = (
  id: string,
  body: {
    name?: string;
    notes?: string;
    flag_prefix?: string;
    auto_writeup?: boolean;
    auto_cleanup_container?: boolean;
    archived?: boolean;
  },
) =>
  request<Competition>(`/competitions/${id}`, {
    method: "PUT",
    body: JSON.stringify(body),
  });

export const deleteCompetition = (id: string) =>
  request<void>(`/competitions/${id}`, { method: "DELETE" });

export const fetchChallenges = (competitionId?: string) =>
  request<ChallengeSummary[]>(
    `/challenges${competitionId ? `?competition_id=${competitionId}` : ""}`,
  );

export const fetchChallenge = (id: string) =>
  request<ChallengeSummary>(`/challenges/${id}`);

export const createChallenge = (body: ChallengeUpsert) =>
  request<ChallengeSummary>("/challenges", {
    method: "POST",
    body: JSON.stringify(body),
  });

export const updateChallenge = (
  id: string,
  body: Partial<Omit<ChallengeUpsert, "competition_id">>,
) =>
  request<ChallengeSummary>(`/challenges/${id}`, {
    method: "PUT",
    body: JSON.stringify(body),
  });

export const deleteChallenge = (id: string) =>
  request<void>(`/challenges/${id}`, { method: "DELETE" });

export const updateChallengeStatus = (
  id: string,
  status: "active" | "stopped",
) =>
  request<ChallengeSummary>(`/challenges/${id}/status`, {
    method: "PUT",
    body: JSON.stringify({ status }),
  });

export const bulkUpdateCompetitionChallengesStatus = (
  competitionId: string,
  status: "active" | "stopped",
  challengeIds?: string[],
) =>
  request<{ updated: number; status: "active" | "stopped" }>(
    `/competitions/${competitionId}/challenges/status`,
    {
      method: "PUT",
      body: JSON.stringify(
        challengeIds ? { status, challenge_ids: challengeIds } : { status },
      ),
    },
  );

export const restartChallenge = (id: string, description?: string) =>
  request<ChallengeSummary>(`/challenges/${id}/restart`, {
    method: "POST",
    body: description ? JSON.stringify({ description }) : undefined,
  });

export const requestContainerCleanup = (id: string) =>
  request<{ status: string; challenge_id: string }>(
    `/challenges/${id}/container/cleanup`,
    { method: "POST" },
  );

export const fetchChallengeFlags = (id: string) =>
  request<ChallengeFlag[]>(`/challenges/${id}/flags`);

export const createChallengeFlag = (
  id: string,
  body: { flag: string; result: FlagResult; note?: string },
) =>
  request<ChallengeFlag>(`/challenges/${id}/flags`, {
    method: "POST",
    body: JSON.stringify(body),
  });

export type WriteupMode = "submit" | "rookie";
export type WriteupGenerationMode = WriteupMode | "both";

export interface WriteupVariant {
  challenge_id: string;
  mode: WriteupMode;
  markdown: string;
  model: string;
  generated_by: "llm" | "fallback" | "manual";
  created_at: string;
  updated_at: string;
  status?: "ready" | "generating" | "error" | "missing";
  error?: string;
}

export interface ChallengeWriteup extends WriteupVariant {
  variants: Partial<Record<WriteupMode, WriteupVariant>>;
}

export interface WriteupStatus {
  status: "idle" | "generating";
  has_writeup: boolean;
  generating_modes: WriteupMode[];
  variants: Partial<Record<WriteupMode, WriteupVariant>>;
}

export const fetchWriteup = async (id: string, mode: WriteupMode = "submit") => {
  try {
    return await request<ChallengeWriteup>(`/challenges/${id}/writeup?mode=${mode}`);
  } catch (err) {
    // 尚未生成时后端返回 404 —— 这是「没有 WP」的正常状态，不是错误。
    if (err instanceof ZorvynApiError && err.status === 404) return null;
    throw err;
  }
};

export const updateWriteup = (id: string, mode: WriteupMode, markdown: string) =>
  request<ChallengeWriteup>(`/challenges/${id}/writeup`, {
    method: "PUT",
    body: JSON.stringify({ mode, markdown }),
  });

// 生成是后台任务：POST 只入队，前端轮询 status 直到 idle 再取正文。
export const generateWriteup = (id: string, mode: WriteupGenerationMode = "submit") =>
  request<{ status: string; already_running: boolean; generating_modes?: WriteupMode[] }>(`/challenges/${id}/writeup`, {
    method: "POST",
    body: JSON.stringify({ mode }),
  });

export const fetchWriteupStatus = (id: string) =>
  request<WriteupStatus>(
    `/challenges/${id}/writeup/status`,
  );

// ---------------------------------------------------------------- AI 问答

export interface ChallengeQa {
  id: number;
  question: string;
  answer: string;
  model: string;
  created_at: string;
}

export interface AskResult {
  question: string;
  answer: string;
  model: string;
}

// 同步问答：模型通常几秒内回答，前端用 pending 态等待。
export const askChallenge = (id: string, question: string) =>
  request<AskResult>(`/challenges/${id}/ask`, {
    method: "POST",
    body: JSON.stringify({ question }),
  });

export const fetchChallengeQa = (id: string) =>
  request<ChallengeQa[]>(`/challenges/${id}/qa`);

export const clearChallengeQa = (id: string) =>
  request<void>(`/challenges/${id}/qa`, { method: "DELETE" });


export interface FlagCandidate {
  flag: string;
  source: string;
  found_at: string;
}

export const fetchFlagCandidates = (id: string) =>
  request<FlagCandidate[]>(`/challenges/${id}/flag-candidates`);

export const fetchAllFlagCandidates = (competitionId?: string) => {
  const query = competitionId ? `?competition_id=${encodeURIComponent(competitionId)}` : "";
  return request<Record<string, FlagCandidate[]>>(`/challenges/flag-candidates${query}`);
};

// ---------------------------------------------------------------- 附件系统

export interface ChallengeAttachment {
  id: string;
  challenge_id: string;
  project_id: string | null;
  filename: string;
  size: number;
  sha256: string;
  created_at: string;
}

export const fetchAttachments = (challengeId: string) =>
  request<ChallengeAttachment[]>(`/challenges/${challengeId}/attachments`);

// FormData 上传：不能手工设置 content-type（浏览器要自动带 multipart boundary）。
export async function uploadAttachment(challengeId: string, file: File) {
  const form = new FormData();
  form.append("file", file);
  const response = await fetch(`/api/zorvyn/challenges/${challengeId}/attachments`, {
    method: "POST",
    body: form,
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    throw new ZorvynApiError(response.status, extractDetail(data, `HTTP ${response.status}`));
  }
  return data as ChallengeAttachment;
}

export const deleteAttachment = (attachmentId: string) =>
  request<void>(`/attachments/${attachmentId}`, { method: "DELETE" });

export interface WorkspaceFile {
  path: string;
  size: number;
  modified_at: string;
}

export interface WorkspaceFilesResponse {
  available: boolean;
  backend: "container" | "local";
  reason?: string;
  files: WorkspaceFile[];
}

export const fetchWorkspaceFiles = (challengeId: string) =>
  request<WorkspaceFilesResponse>(`/challenges/${challengeId}/workspace/files`);

export interface WorkspacePreviewResponse {
  path: string;
  size: number;
  truncated: boolean;
  binary: boolean;
  content: string;
}

export const fetchWorkspacePreview = (challengeId: string, path: string) =>
  request<WorkspacePreviewResponse>(
    `/challenges/${challengeId}/workspace/preview?path=${encodeURIComponent(path)}`,
  );

export interface SystemLogsResponse {
  file: string;
  filename: string;
  exists: boolean;
  size_bytes: number;
  lines: string[];
  content: string;
}

export const fetchSystemLogs = (file: string, lines = 200) =>
  request<SystemLogsResponse>(
    `/system/logs?file=${encodeURIComponent(file)}&lines=${lines}`,
  );

export interface LlmRecord {
  id: number;
  kind: string;
  project_id: string | null;
  challenge_id: string | null;
  worker: string | null;
  task_type: string | null;
  intent_id: string | null;
  cost_usd: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  terminal_reason: string | null;
  error: string | null;
  created_at: string;
}

export const fetchLlmRecords = (limit = 80, projectId?: string) => {
  const qs = new URLSearchParams({ limit: String(limit) });
  if (projectId) qs.set("project_id", projectId);
  return request<{ records: LlmRecord[] }>(`/system/llm-records?${qs.toString()}`);
};

export interface TrafficSummary {
  id: number;
  project_id: string | null;
  challenge_id: string | null;
  method: string;
  url: string;
  host: string;
  path: string;
  status_code: number;
  resp_length: number;
  duration_ms: number;
  created_at: string;
}

export interface TrafficDetail extends TrafficSummary {
  req_headers: string;
  req_body: string;
  resp_headers: string;
  resp_body: string;
}

export const fetchTrafficList = (opts?: { q?: string; status?: string; limit?: number }) => {
  const qs = new URLSearchParams();
  if (opts?.q) qs.set("q", opts.q);
  if (opts?.status) qs.set("status", opts.status);
  if (opts?.limit) qs.set("limit", String(opts.limit));
  return request<{ items: TrafficSummary[] }>(`/traffic?${qs.toString()}`);
};

export const fetchTrafficDetail = (id: number) =>
  request<TrafficDetail>(`/traffic/${id}`);

export const clearTrafficRecords = (projectId?: string) =>
  request<{ deleted: number }>(
    projectId ? `/traffic?project_id=${encodeURIComponent(projectId)}` : "/traffic",
    { method: "DELETE" },
  );

export interface RetestResult {
  ok: boolean;
  exit_code: number;
  script_path: string;
  env_url: string;
  stdout: string;
  stderr: string;
  detected_flags: string[];
  duration_ms: number;
}

export const retestChallengeExploit = (
  challengeId: string,
  body?: { env_url?: string; script_path?: string; timeout_seconds?: number },
) =>
  request<RetestResult>(`/challenges/${challengeId}/retest`, {
    method: "POST",
    body: JSON.stringify(body ?? {}),
  });

export const adoptQaAsHint = (challengeId: string, content: string) =>
  request<{ id: string; project_id: string; created_at: string }>(
    `/challenges/${challengeId}/ask/adopt-hint`,
    {
      method: "POST",
      body: JSON.stringify({ content }),
    },
  );

export interface ChallengeContainerStatus {
  exists: boolean;
  state: string;
  container_name: string;
}

export const fetchChallengeContainerStatus = (challengeId: string) =>
  request<ChallengeContainerStatus>(`/challenges/${challengeId}/container-status`);

export interface CompetitionContainersStatus {
  competition_id: string;
  total_challenges: number;
  existing_count: number;
  running_count: number;
  stopped_count: number;
  deleted_count: number;
  by_challenge: Record<string, string>;
  items: { challenge_id: string; title: string; state: string }[];
}

export const fetchCompetitionContainers = (competitionId: string) =>
  request<CompetitionContainersStatus>(`/competitions/${competitionId}/containers`);

export const deleteCompetitionContainers = (competitionId: string) =>
  request<{ competition_id: string; removed: number; failed: number; total: number }>(
    `/competitions/${competitionId}/containers`,
    { method: "DELETE" },
  );

// ---------------------------------------------------------------- Token 用量

export interface UsageStats {
  calls: number;
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  cache_creation_tokens: number;
  cost_usd: number;
  by_challenge: {
    challenge_id: string;
    title: string;
    calls: number;
    input_tokens: number;
    output_tokens: number;
    cache_read_tokens: number;
    cost_usd: number;
  }[];
}

export const fetchUsageStats = (scope?: { projectId?: string; competitionId?: string }) => {
  const params = new URLSearchParams();
  if (scope?.projectId) params.set("project_id", scope.projectId);
  if (scope?.competitionId) params.set("competition_id", scope.competitionId);
  const qs = params.toString();
  return request<UsageStats>(`/stats/usage${qs ? `?${qs}` : ""}`);
};

// ---------------------------------------------------------------- 平台导入

export interface ImportFromPlatformRequest {
  platform: "ctfd" | "gzctf";
  base_url: string;
  token: string;
  limit: number;
  start_paused?: boolean;
  skip_existing?: boolean;
  update_existing?: boolean;
}

export interface ImportFromPlatformResult {
  platform: string;
  fetched: number;
  imported_count: number;
  skipped_count?: number;
  updated_count?: number;
  attachment_count: number;
  imported: { title: string; attachments: string[] }[];
  skipped?: { id: string; title: string }[];
  updated?: { id: string; title: string }[];
  errors: { title: string; detail: string }[];
}

export const importFromPlatform = (competitionId: string, body: ImportFromPlatformRequest) =>
  request<ImportFromPlatformResult>(`/competitions/${competitionId}/import`, {
    method: "POST",
    body: JSON.stringify(body),
  });

// ---------------------------------------------------------------- 平台绑定与回传

export type PlatformType = "none" | "ctfd" | "gzctf" | "ctfplus";

export interface PlatformConfigView {
  platform: PlatformType;
  base_url: string;
  token_masked: string;
  auto_submit: boolean;
  auto_sync_minutes?: number;
  last_sync_at?: string | null;
}

export interface PlatformConfigUpsert {
  platform: PlatformType;
  base_url: string;
  /** 传回 token_masked 的哨兵 "***" = 保留旧值；空串 = 清除。 */
  token: string | null;
  auto_submit: boolean;
  auto_sync_minutes?: number;
}

export interface PlatformSubmitResult {
  ok: boolean;
  status: string;
  detail: string;
  synced_result?: "correct" | "wrong" | null;
}

export const fetchPlatformConfig = (competitionId: string) =>
  request<PlatformConfigView>(`/competitions/${competitionId}/platform`);

export interface PlatformTestResult {
  ok: boolean;
  detail: string;
  auth_mode?: string;
  challenge_count?: number;
}

export const testPlatformConnection = (
  competitionId: string,
  body: { platform?: PlatformType | null; base_url?: string; token?: string } = {},
) =>
  request<PlatformTestResult>(`/competitions/${competitionId}/platform/test`, {
    method: "POST",
    body: JSON.stringify(body),
  });

export const updatePlatformConfig = (competitionId: string, body: PlatformConfigUpsert) =>
  request<PlatformConfigView>(`/competitions/${competitionId}/platform`, {
    method: "PUT",
    body: JSON.stringify(body),
  });

export const submitFlagToPlatform = (challengeId: string, flag?: string) =>
  request<PlatformSubmitResult>(`/challenges/${challengeId}/platform/submit`, {
    method: "POST",
    body: JSON.stringify(flag ? { flag } : {}),
  });

// ---------------------------------------------------------------- 系统维护

export interface MaintenanceStats {
  events_total: number;
  oldest_event_at: string | null;
  db_size_bytes: number;
}

export const fetchMaintenanceStats = () =>
  request<MaintenanceStats>("/system/maintenance");

export const pruneEvents = (keepDays: number) =>
  request<{ deleted: number; cutoff: string; keep_days: number }>(
    "/system/maintenance/prune-events",
    { method: "POST", body: JSON.stringify({ keep_days: keepDays }) },
  );

// ---------------------------------------------------------------- 看门狗（停滞检测 + 通知）

export interface StagnationConfig {
  enabled: boolean;
  no_progress_minutes: number;
  inject_hint: boolean;
  max_cost_usd_per_challenge?: number;
  max_intents_per_challenge?: number;
}

export type NotifyTargetType = "ntfy" | "bark" | "wecom" | "feishu" | "dingtalk" | "discord" | "webhook";

export interface NotifyTarget {
  type: NotifyTargetType;
  url: string;
  enabled: boolean;
}

export interface WatchdogConfig {
  stagnation: StagnationConfig;
  notifications: { targets: NotifyTarget[] };
}

export const fetchWatchdogConfig = () =>
  request<WatchdogConfig>("/settings/watchdog");

export const updateWatchdogConfig = (body: {
  stagnation?: StagnationConfig;
  notifications?: { targets: NotifyTarget[] };
}) =>
  request<WatchdogConfig>("/settings/watchdog", {
    method: "PUT",
    body: JSON.stringify(body),
  });

export const testNotifyTarget = (body: { type: NotifyTargetType; url: string }) =>
  request<{ ok: boolean }>("/settings/watchdog/test", {
    method: "POST",
    body: JSON.stringify(body),
  });

// ---------------------------------------------------------------- 技法卡（M8 知识库）

export interface TechniqueCard {
  id: string;
  category: string;
  title: string;
  points: string;
  source_challenge_id: string | null;
  source_title: string;
  origin: "llm" | "manual" | "kb_import";
  times_used: number;
  created_at: string;
}

export interface TechniqueCardUpsert {
  category: string;
  title: string;
  points: string;
  source_title?: string;
}

export const fetchTechniqueCards = (category?: string) => {
  const query = category ? `?category=${encodeURIComponent(category)}` : "";
  return request<TechniqueCard[]>(`/techniques${query}`);
};

export const createTechniqueCard = (body: TechniqueCardUpsert) =>
  request<TechniqueCard>("/techniques", { method: "POST", body: JSON.stringify(body) });

export const updateTechniqueCard = (id: string, body: TechniqueCardUpsert) =>
  request<TechniqueCard>(`/techniques/${id}`, { method: "PUT", body: JSON.stringify(body) });

export const deleteTechniqueCard = (id: string) =>
  request<void>(`/techniques/${id}`, { method: "DELETE" });

export const distillChallengeCard = (challengeId: string) =>
  request<{ ok: boolean; challenge_id: string; created: number }>(
    `/challenges/${challengeId}/distill-card`,
    { method: "POST" },
  );

// ---------------------------------------------------------------- 知识库桥（Des-CTF-Knowledge）

export interface KbHit {
  kind: "section" | "wp" | "trap";
  file: string;
  source: string;
  section?: string;
  score: number;
  snippet: string;
  // wp 命中独有
  contest?: string;
  year?: number;
  one_liner?: string;
}

export interface KbSearchResult {
  query: string;
  scope?: "all" | "sections";
  domain_guess: string | null;
  results: KbHit[];
  error: string | null;
}

export interface KbHintResult extends KbSearchResult {
  kb_hint_available: boolean;
  block: string;
  reason?: string;
}

export interface KbPayloadResult {
  vuln: string;
  found: boolean;
  title?: string;
  source?: string;
  content?: string;
  available?: string[];
  error?: string;
}

export interface KbStats {
  available: boolean;
  section_files: number;
  wp_count: number;
  trap_count: number;
}

export const fetchKbStats = () => request<KbStats>("/kb/stats");

export const kbSearch = (q: string, category?: string, limit = 8) => {
  const params = new URLSearchParams({ q, limit: String(limit) });
  if (category) params.set("category", category);
  return request<KbSearchResult>(`/kb/search?${params.toString()}`);
};

export const kbHint = (q: string) =>
  request<KbHintResult>(`/kb/hint?q=${encodeURIComponent(q)}`);

export const kbPayload = (vuln: string) =>
  request<KbPayloadResult>(`/kb/payload?vuln=${encodeURIComponent(vuln)}`);

export interface StatsOverview {
  by_category: { category: string; total: number; solved: number }[];
  by_worker: { worker: string; tasks: number; succeeded: number; avg_duration_s: number }[];
}

export const fetchStatsOverview = () =>
  request<StatsOverview>("/stats/overview");
