import type { WorkerType } from "@/lib/zorvyn";
import type { DictKey } from "@/lib/i18n";

export interface ProviderPreset {
  id: string;
  label: string;
  type: WorkerType;
  /** Env key that carries the model name. */
  modelKey: string | null;
  /** Env key that carries the API base URL (null when the CLI has a fixed one). */
  baseUrlKey: string | null;
  /** Env key that carries the API key/secret. */
  apiKeyKey: string | null;
  baseUrlPlaceholder: string;
  modelPlaceholder: string;
  hint?: string;
}

export const PROVIDER_PRESETS: ProviderPreset[] = [
  {
    id: "anthropic",
    label: "Anthropic 官方",
    type: "claudecode",
    modelKey: "ANTHROPIC_MODEL",
    baseUrlKey: "ANTHROPIC_BASE_URL",
    apiKeyKey: "ANTHROPIC_AUTH_TOKEN",
    baseUrlPlaceholder: "https://api.anthropic.com",
    modelPlaceholder: "claude-sonnet-4-5",
  },
  {
    id: "deepseek",
    label: "DeepSeek（Anthropic 兼容）",
    type: "claudecode",
    modelKey: "ANTHROPIC_MODEL",
    baseUrlKey: "ANTHROPIC_BASE_URL",
    apiKeyKey: "ANTHROPIC_AUTH_TOKEN",
    baseUrlPlaceholder: "https://api.deepseek.com/anthropic",
    modelPlaceholder: "deepseek-chat",
  },
  {
    id: "kimi",
    label: "Kimi / Moonshot（Anthropic 兼容）",
    type: "claudecode",
    modelKey: "ANTHROPIC_MODEL",
    baseUrlKey: "ANTHROPIC_BASE_URL",
    apiKeyKey: "ANTHROPIC_AUTH_TOKEN",
    baseUrlPlaceholder: "https://api.moonshot.cn/anthropic",
    modelPlaceholder: "kimi-k2-turbo-preview",
  },
  {
    id: "glm",
    label: "智谱 GLM（Anthropic 兼容）",
    type: "claudecode",
    modelKey: "ANTHROPIC_MODEL",
    baseUrlKey: "ANTHROPIC_BASE_URL",
    apiKeyKey: "ANTHROPIC_AUTH_TOKEN",
    baseUrlPlaceholder: "https://open.bigmodel.cn/api/anthropic",
    modelPlaceholder: "glm-4.6",
  },
  {
    id: "openai",
    label: "OpenAI / 兼容（Codex）",
    type: "codex",
    modelKey: "CODEX_MODEL",
    baseUrlKey: "CODEX_BASE_URL",
    apiKeyKey: "OPENAI_API_KEY",
    baseUrlPlaceholder: "https://api.openai.com/v1",
    modelPlaceholder: "gpt-5-codex",
  },
  {
    id: "ollama",
    label: "Ollama（本地离线）",
    type: "claudecode",
    modelKey: "ANTHROPIC_MODEL",
    baseUrlKey: "ANTHROPIC_BASE_URL",
    apiKeyKey: "ANTHROPIC_AUTH_TOKEN",
    baseUrlPlaceholder: "http://host.docker.internal:11434",
    modelPlaceholder: "qwen3:14b",
    hint: "本地模型完全断网可用。容器内解题必须用 host.docker.internal:11434（localhost 指向容器自己）；API 密钥随便填非空字符串（如 ollama），Ollama 不校验",
  },
  {
    id: "pi",
    label: "Pi（多供应商路由）",
    type: "pi",
    modelKey: "PI_MODEL",
    baseUrlKey: "PI_BASE_URL",
    apiKeyKey: "PI_API_KEY",
    baseUrlPlaceholder: "https://api.pi.ai/v1",
    modelPlaceholder: "gpt-5",
    hint: "Pi 支持 PI_PROVIDER_API 指定供应商，可在额外环境变量里配置",
  },
  {
    id: "mock",
    label: "Mock（本地联调，无需 Key）",
    type: "mock",
    modelKey: null,
    baseUrlKey: null,
    apiKeyKey: null,
    baseUrlPlaceholder: "",
    modelPlaceholder: "",
  },
];

/** Preset display names resolved through i18n at render time. */
export const PRESET_LABEL_KEYS: Record<string, DictKey> = {
  anthropic: "wf.preset.anthropic",
  deepseek: "wf.preset.deepseek",
  kimi: "wf.preset.kimi",
  glm: "wf.preset.glm",
  openai: "wf.preset.openai",
  ollama: "wf.preset.ollama",
  pi: "wf.preset.pi",
  mock: "wf.preset.mock",
};

export const PRESET_HINT_KEYS: Record<string, DictKey> = {
  pi: "wf.preset.hint.pi",
  ollama: "wf.preset.hint.ollama",
};

const KNOWN_ENV_KEYS = new Set(
  PROVIDER_PRESETS.flatMap((preset) =>
    [preset.modelKey, preset.baseUrlKey, preset.apiKeyKey].filter(Boolean)
  )
);

/** Guess the preset for an existing worker from its type + env keys. */
export function inferPreset(
  type: WorkerType,
  env: Record<string, string>
): ProviderPreset {
  const matches = PROVIDER_PRESETS.filter((preset) => preset.type === type);
  if (matches.length <= 1) {
    return matches[0] ?? PROVIDER_PRESETS[0];
  }
  const baseUrl = env[matches[0].baseUrlKey ?? ""] ?? "";
  // Ollama runs on a fixed port; recognize it regardless of hostname spelling
  // (localhost / 127.0.0.1 / host.docker.internal) before the generic prefix match.
  if (baseUrl.includes(":11434")) {
    const ollama = matches.find((preset) => preset.id === "ollama");
    if (ollama) return ollama;
  }
  const exact = matches.find(
    (preset) =>
      preset.baseUrlPlaceholder &&
      baseUrl.startsWith(preset.baseUrlPlaceholder.replace(/\/$/, ""))
  );
  return exact ?? matches[0];
}

export function isKnownEnvKey(key: string): boolean {
  return KNOWN_ENV_KEYS.has(key);
}
