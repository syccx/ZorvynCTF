# -*- coding: utf-8 -*-
"""One-shot i18n patch: providers.ts, workers page, worker-form, worker-card."""
import io, sys

ROOT = r"C:\Users\30357\OneDrive\Desktop\CTF项目\CairnCTF\web\src"

def patch(rel, pairs):
    path = ROOT + "\\" + rel
    with io.open(path, "r", encoding="utf-8") as f:
        s = f.read()
    for old, new in pairs:
        assert s.count(old) == 1, "anchor %d hits in %s: %r" % (s.count(old), rel, old[:70])
        s = s.replace(old, new)
    with io.open(path, "w", encoding="utf-8", newline="") as f:
        f.write(s)
    print("ok", rel)

# ---------------- providers.ts ----------------
patch("lib\\providers.ts", [
    (
        'import type { WorkerType } from "@/lib/cairn";',
        'import type { WorkerType } from "@/lib/cairn";\nimport type { DictKey } from "@/lib/i18n";',
    ),
    (
        "const KNOWN_ENV_KEYS = new Set(",
        "/** Preset display names resolved through i18n at render time. */\n"
        "export const PRESET_LABEL_KEYS: Record<string, DictKey> = {\n"
        '  anthropic: "wf.preset.anthropic",\n'
        '  deepseek: "wf.preset.deepseek",\n'
        '  kimi: "wf.preset.kimi",\n'
        '  glm: "wf.preset.glm",\n'
        '  openai: "wf.preset.openai",\n'
        '  pi: "wf.preset.pi",\n'
        '  mock: "wf.preset.mock",\n'
        "};\n\n"
        "export const PRESET_HINT_KEYS: Record<string, DictKey> = {\n"
        '  pi: "wf.preset.hint.pi",\n'
        "};\n\n"
        "const KNOWN_ENV_KEYS = new Set(",
    ),
])

# ---------------- app/workers/page.tsx ----------------
patch("app\\workers\\page.tsx", [
    (
        'import { WorkerForm } from "@/components/workers/worker-form";',
        'import { WorkerForm } from "@/components/workers/worker-form";\nimport { useLang } from "@/lib/i18n";',
    ),
    (
        '  const [editing, setEditing] = React.useState<WorkerConfigOut | null>(null);',
        '  const [editing, setEditing] = React.useState<WorkerConfigOut | null>(null);\n  const { t } = useLang();',
    ),
    (
        '          <h1 className="font-mono text-lg font-bold">\n'
        "            算力 <span className=\"text-muted-foreground\">/ 模型配置</span>\n"
        "          </h1>\n"
        "          <p className=\"mt-1 text-sm text-muted-foreground\">\n"
        "            配置执行攻击任务的 AI 模型。保存后 Dispatcher 约 {intervalSeconds}s 自动热加载，无需重启。\n"
        "          </p>",
        '          <h1 className="font-mono text-lg font-bold">{t("wk.title")}</h1>\n'
        "          <p className=\"mt-1 text-sm text-muted-foreground\">\n"
        '            {t("wk.subtitle", { n: intervalSeconds })}\n'
        "          </p>",
    ),
    (
        "          <Plus className=\"size-4\" />\n          添加模型\n",
        "          <Plus className=\"size-4\" />\n          {t(\"wk.btn.add\")}\n",
    ),
    (
        '            <p className="font-mono text-sm text-destructive">无法连接 cairn-server</p>',
        '            <p className="font-mono text-sm text-destructive">{t("wk.err.server")}</p>',
    ),
    (
        "            <p className=\"mt-2 text-xs text-muted-foreground\">\n"
        "              请确认服务已启动：uv run cairn serve（默认 127.0.0.1:8000）\n"
        "            </p>",
        "            <p className=\"mt-2 text-xs text-muted-foreground\">\n"
        '              {t("wk.err.server.hint")}\n'
        "            </p>",
    ),
    (
        "            <p className=\"mt-4 font-mono text-sm text-muted-foreground\">\n"
        "              还没有配置任何模型\n"
        "            </p>",
        "            <p className=\"mt-4 font-mono text-sm text-muted-foreground\">\n"
        '              {t("wk.empty")}\n'
        "            </p>",
    ),
    (
        "            <p className=\"mt-1 text-xs text-muted-foreground/70\">\n"
        "              添加第一个模型后，Dispatcher 会自动开始调度任务\n"
        "            </p>",
        "            <p className=\"mt-1 text-xs text-muted-foreground/70\">\n"
        '              {t("wk.empty.hint")}\n'
        "            </p>",
    ),
    (
        "              <Plus className=\"size-4\" />\n              添加第一个模型\n",
        "              <Plus className=\"size-4\" />\n              {t(\"wk.empty.btn\")}\n",
    ),
])

# ---------------- components/workers/worker-form.tsx ----------------
patch("components\\workers\\worker-form.tsx", [
    (
        'import { PROVIDER_PRESETS, inferPreset, isKnownEnvKey } from "@/lib/providers";',
        'import { PROVIDER_PRESETS, PRESET_HINT_KEYS, PRESET_LABEL_KEYS, inferPreset, isKnownEnvKey } from "@/lib/providers";\nimport { useLang, type DictKey } from "@/lib/i18n";',
    ),
    (
        'const TASK_TYPE_LABELS: Record<TaskType, string> = {\n'
        '  bootstrap: "引导 Bootstrap",\n'
        '  reason: "推理 Reason",\n'
        '  explore: "探索 Explore",\n'
        "};",
        'const TASK_TYPE_KEYS: Record<TaskType, DictKey> = {\n'
        '  bootstrap: "wf.task.bootstrap",\n'
        '  reason: "wf.task.reason",\n'
        '  explore: "wf.task.explore",\n'
        "};",
    ),
    (
        "  const [saving, setSaving] = React.useState(false);",
        "  const [saving, setSaving] = React.useState(false);\n  const { t } = useLang();",
    ),
    (
        '      toast.error("名称不能为空");',
        '      toast.error(t("wf.err.name"));',
    ),
    (
        '      toast.error("至少选择一个任务类型");',
        '      toast.error(t("wf.err.taskTypes"));',
    ),
    (
        '        toast.success(`已更新 ${body.name}，Dispatcher 约 ${intervalSeconds}s 内自动加载`);',
        '        toast.success(t("wf.toast.updated", { name: body.name, n: intervalSeconds }));',
    ),
    (
        '        toast.success(`已添加 ${body.name}，Dispatcher 约 ${intervalSeconds}s 内自动加载`);',
        '        toast.success(t("wf.toast.added", { name: body.name, n: intervalSeconds }));',
    ),
    (
        '      toast.error("保存失败", {',
        '      toast.error(t("wf.toast.saveFailed"), {',
    ),
    (
        "            <DrawerTitle className=\"font-mono\">\n"
        "              {worker ? `编辑 · ${worker.name}` : \"添加模型\"}\n"
        "            </DrawerTitle>\n"
        "            <DrawerDescription>\n"
        "              配置一个执行攻击任务的 AI 模型端点，保存后 Dispatcher 自动热加载。\n"
        "            </DrawerDescription>",
        "            <DrawerTitle className=\"font-mono\">\n"
        "              {worker ? t(\"wf.edit\", { name: worker.name }) : t(\"wf.add\")}\n"
        "            </DrawerTitle>\n"
        "            <DrawerDescription>{t(\"wf.desc\")}</DrawerDescription>",
    ),
    (
        '              <Label htmlFor="worker-preset">供应商</Label>',
        '              <Label htmlFor="worker-preset">{t("wf.preset")}</Label>',
    ),
    (
        "                  {PROVIDER_PRESETS.map((p) => (\n"
        "                    <SelectItem key={p.id} value={p.id}>\n"
        "                      {p.label}\n"
        "                    </SelectItem>\n"
        "                  ))}",
        "                  {PROVIDER_PRESETS.map((p) => (\n"
        "                    <SelectItem key={p.id} value={p.id}>\n"
        "                      {t(PRESET_LABEL_KEYS[p.id])}\n"
        "                    </SelectItem>\n"
        "                  ))}",
    ),
    (
        "              {preset.hint && (\n"
        "                <p className=\"text-xs text-muted-foreground\">{preset.hint}</p>\n"
        "              )}",
        "              {PRESET_HINT_KEYS[preset.id] && (\n"
        "                <p className=\"text-xs text-muted-foreground\">{t(PRESET_HINT_KEYS[preset.id])}</p>\n"
        "              )}",
    ),
    (
        '              <Label htmlFor="worker-name">名称</Label>',
        '              <Label htmlFor="worker-name">{t("wf.name")}</Label>',
    ),
    (
        '                placeholder="如 deepseek-vdk"',
        '                placeholder={t("wf.name.placeholder")}',
    ),
    (
        '                  <Label htmlFor="worker-model">模型</Label>',
        '                  <Label htmlFor="worker-model">{t("wf.model")}</Label>',
    ),
    (
        '                    <Label htmlFor="worker-baseurl">Base URL</Label>',
        '                    <Label htmlFor="worker-baseurl">{t("wf.baseUrl")}</Label>',
    ),
    (
        '                    <Label htmlFor="worker-apikey">API Key</Label>',
        '                    <Label htmlFor="worker-apikey">{t("wf.apiKey")}</Label>',
    ),
    (
        '                      placeholder={worker ? "留空保持不变" : "sk-…"}',
        '                      placeholder={worker ? t("wf.apiKey.keep") : "sk-…"}',
    ),
    (
        '              <Label>任务类型</Label>',
        '              <Label>{t("wf.taskTypes")}</Label>',
    ),
    (
        "                      {TASK_TYPE_LABELS[taskType]}",
        "                      {t(TASK_TYPE_KEYS[taskType])}",
    ),
    (
        '                <Label htmlFor="worker-max">并发上限</Label>',
        '                <Label htmlFor="worker-max">{t("wf.maxRunning")}</Label>',
    ),
    (
        '                <Label htmlFor="worker-priority">优先级</Label>',
        '                <Label htmlFor="worker-priority">{t("wf.priority")}</Label>',
    ),
    (
        '                <div className="text-sm">启用</div>',
        '                <div className="text-sm">{t("wf.enabled")}</div>',
    ),
    (
        '                <div className="text-xs text-muted-foreground">关闭后不再参与调度</div>',
        '                <div className="text-xs text-muted-foreground">{t("wf.enabled.desc")}</div>',
    ),
    (
        '                <Label>额外环境变量</Label>',
        '                <Label>{t("wf.extraEnv")}</Label>',
    ),
    (
        "                  <Plus className=\"size-3.5\" /> 添加\n",
        "                  <Plus className=\"size-3.5\" /> {t(\"wf.addRow\")}\n",
    ),
    (
        "              <Save className=\"size-4\" />\n              保存\n",
        "              <Save className=\"size-4\" />\n              {t(\"wf.save\")}\n",
    ),
])

# ---------------- components/workers/worker-card.tsx ----------------
patch("components\\workers\\worker-card.tsx", [
    (
        'import { inferPreset } from "@/lib/providers";',
        'import { PRESET_LABEL_KEYS, inferPreset } from "@/lib/providers";\nimport { useLang } from "@/lib/i18n";',
    ),
    (
        "  const [toggling, setToggling] = React.useState(false);",
        "  const [toggling, setToggling] = React.useState(false);\n  const { t } = useLang();",
    ),
    (
        '        toast.success(`${worker.name} 连接正常`, {',
        '        toast.success(t("wc.test.ok", { name: worker.name }), {',
    ),
    (
        '        toast.error(`${worker.name} 连接失败`, { description: testResult.detail });',
        '        toast.error(t("wc.test.fail", { name: worker.name }), { description: testResult.detail });',
    ),
    (
        '      toast.error("测试请求失败", {',
        '      toast.error(t("wc.test.failed"), {',
    ),
    (
        '      toast.error("切换失败", {',
        '      toast.error(t("wc.toast.toggled"), {',
    ),
    (
        '      toast.success(`已删除 ${worker.name}`);',
        '      toast.success(t("wc.toast.deleted", { name: worker.name }));',
    ),
    (
        '      toast.error("删除失败", {',
        '      toast.error(t("wc.toast.deleteFailed"), {',
    ),
    (
        '              {preset.label.split("（")[0]}',
        "              {t(PRESET_LABEL_KEYS[preset.id])}",
    ),
    (
        '              aria-label={`${worker.name} 启用开关`}',
        '              aria-label={t("wc.toggleAria", { name: worker.name })}',
    ),
    (
        "          测试连接\n",
        "          {t(\"wc.btn.test\")}\n",
    ),
    (
        '          aria-label="编辑"',
        '          aria-label={t("wc.btn.edit")}',
    ),
    (
        "            toast(\n"
        "              `确认删除 ${worker.name}？`,\n"
        "              {\n"
        '                action: { label: "删除", onClick: handleDelete },\n'
        "              }\n"
        "            );",
        "            toast(t(\"wc.confirmDelete\", { name: worker.name }), {\n"
        "              action: { label: t(\"wc.btn.delete\"), onClick: handleDelete },\n"
        "            });",
    ),
    (
        '          aria-label="删除"',
        '          aria-label={t("wc.btn.delete")}',
    ),
])

print("ALL DONE")
