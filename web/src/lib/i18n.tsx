"use client";

import * as React from "react";

export type Lang = "zh" | "en";

/**
 * Flat dictionary: key → [zh, en]. `t()` is typed against the zh-side keys so
 * a missing entry fails at compile time instead of leaking raw keys into UI.
 */
const DICT = {
  // ---- shell ----
  "nav.group.ops": ["作战 · OPS", "OPS"],
  "nav.group.system": ["系统 · SYSTEM", "SYSTEM"],
  "nav.dashboard": ["仪表盘", "Dashboard"],
  "nav.challenges": ["题目", "Challenges"],
  "nav.workers": ["算力", "Models"],
  "nav.settings": ["设置", "Settings"],
  "nav.knowledge": ["知识库", "Knowledge"],
  "shell.subtitle": ["autonomous pwn console", "autonomous pwn console"],
  "shell.fork": ["fork of oritera/Cairn · AGPL-3.0", "fork of oritera/Cairn · AGPL-3.0"],
  "shell.localOnly": ["纯本地运行：数据不出本机", "local only: data never leaves this machine"],

  // ---- dashboard ----
  "dash.title": ["仪表盘", "Dashboard"],
  "dash.subtitle": [
    "全局攻坚进度与实时动态，每 {n}s 自动刷新",
    "Global progress & live activity, refreshed every {n}s",
  ],
  "dash.scope": ["比赛范围", "Competition scope"],
  "dash.scope.all": ["全部比赛", "All competitions"],
  "dash.solvedOf": ["已解", "solved"],
  "dash.card.progress": ["比赛进度", "Progress"],
  "dash.card.progress.link": ["前往题目 →", "Go to challenges →"],
  "dash.card.feed": ["实时动态", "Live feed"],
  "dash.card.tasks": ["运行中任务", "Running tasks"],
  "dash.empty.progress": ["还没有任何题目", "No challenges yet"],
  "dash.empty.progress.link": ["创建比赛并添加题目 →", "Create a competition & add challenges →"],
  "dash.empty.feed": [
    "暂无动态，创建题目或启动任务后这里会实时滚动",
    "No activity yet — it streams here once challenges start running",
  ],
  "dash.empty.tasks": ["当前没有执行中的 Agent 任务", "No agent tasks running"],
  "dash.solvedCount": ["已解", "solved"],
  "dash.tasksCount": ["{n} 个", "{n} active"],
  "stat.total": ["题目总数", "Total"],
  "stat.solved": ["已解决", "Solved"],
  "stat.running": ["进行中", "Running"],
  "stat.paused": ["已暂停", "Paused"],
  "stat.tokens": ["Tokens 用量", "Token usage"],
  "stat.stagnant": ["停滞中", "Stagnant"],
  "stat.tokens.calls": ["Tokens · {n} 次调用", "Tokens · {n} calls"],

  // ---- challenges list ----
  "ch.title": ["题目", "Challenges"],
  "ch.subtitle.has": [
    "已解 {solved}/{total} · 实时跟踪每道题的攻击进度",
    "{solved}/{total} solved · live attack progress per challenge",
  ],
  "ch.subtitle.empty": [
    "为每道题创建攻击图，Agent 自动开始攻坚",
    "Create an attack graph per challenge; agents start automatically",
  ],
  "ch.btn.newCompetition": ["新建比赛", "New competition"],
  "ch.btn.import": ["批量导入", "Import"],
  "ch.btn.newChallenge": ["新建题目", "New challenge"],
  "ch.hub.title": ["赛事", "Competitions"],
  "ch.hub.subtitle": [
    "选择一场比赛，进入它的题目墙。",
    "Pick a competition to open its challenge board.",
  ],
  "ch.hub.challenges": ["{n} 道题目", "{n} challenges"],
  "ch.hub.open": ["进入比赛", "Open competition"],
  "ch.hub.exportWp": [
    "导出 WP 合集（已解决题目的 writeup 打包成 Word）",
    "Export writeups (bundle solved challenges' writeups into one Word file)",
  ],
  "ch.hub.exportWpDone": ["WP 合集已导出", "Writeup bundle exported"],
  "ch.hub.exportWpFailed": ["WP 合集导出失败", "Writeup export failed"],
  "ch.hub.exportArchive": [
    "导出复盘包（按题目分文件夹，含附件与 WP，ZIP）",
    "Export replay archive (per-challenge folders with attachments & writeups, ZIP)",
  ],
  "ch.hub.exportArchiveDone": ["复盘包已导出", "Replay archive exported"],
  "ch.hub.exportArchiveFailed": ["复盘包导出失败", "Replay archive export failed"],
  "ch.back": ["返回赛事", "Back to competitions"],
  "ch.tab.all": ["全部", "All"],
  "ch.deleteCompetition": ["删除这场比赛", "Delete this competition"],
  "ch.search": ["搜索题目…", "Search challenges…"],
  "ch.filter.allStatus": ["全部状态", "All statuses"],
  "ch.filter.clear": ["清除筛选", "Clear filters"],
  "ch.card.attachTip": ["{n} 个附件（详情页可管理）", "{n} attachment(s) — manage in the detail page"],
  "ch.card.graphStats": ["事实 {f} · 意图 {i} · 提示 {h}", "{f} facts · {i} intents · {h} hints"],
  "ch.card.points": ["{n} 分", "{n} pts"],
  "ch.bulk.pause": ["全部暂停", "Pause all"],
  "ch.bulk.resume": ["恢复全部", "Resume all"],
  "ch.err.server": ["无法连接 cairn-server", "Cannot reach cairn-server"],
  "ch.err.server.hint": [
    "请确认服务已启动：uv run cairn serve（默认 127.0.0.1:8000）",
    "Make sure the server is running: uv run cairn serve (default 127.0.0.1:8000)",
  ],
  "ch.err.load": ["题目列表加载失败", "Failed to load challenges"],
  "ch.empty.competitions": ["还没有比赛", "No competitions yet"],
  "ch.empty.competitions.hint": ["先创建一场比赛，再往里面添加题目", "Create a competition first, then add challenges"],
  "ch.empty.competitions.btn": ["创建第一场比赛", "Create your first competition"],
  "ch.empty.challenges": ["还没有题目", "No challenges yet"],
  "ch.empty.challenges.hint": ["手动新建，或从 JSON 批量导入", "Create one manually, or bulk-import from JSON"],
  "ch.empty.filtered": ["没有匹配的题目", "No matching challenges"],
  "ch.empty.filtered.hint": ["换个关键词，或清除筛选条件", "Try another keyword, or clear the filters"],
  "ch.noProject": ["无关联攻击图", "No attack graph"],
  "ch.noDesc": ["（无描述）", "(no description)"],
  "ch.difficulty": ["难度 {n}/10", "Difficulty {n}/10"],
  "ch.card.diffLabel": ["难度", "DIFF"],
  "ch.executing": ["执行中", "running"],
  "ch.card.detail": ["详情", "Details"],
  "ch.card.pause": ["暂停", "Pause"],
  "ch.card.resume": ["恢复", "Resume"],
  "ch.card.restart": ["重开", "Restart"],
  "ch.card.container": [
    "删除容器（下次任务自动重建全新容器）",
    "Delete container (a fresh one is created on the next task)",
  ],
  "ch.card.delete": ["删除", "Delete"],
  "ch.card.copyEnv": ["点击复制靶机地址", "Click to copy the target URL"],
  "ch.card.envCopied": ["靶机地址已复制", "Target URL copied"],
  "ch.card.copyFlag": ["点击复制 flag", "Click to copy the flag"],
  "ch.card.flagCopied": ["flag 已复制", "Flag copied"],
  "ch.card.deleteTitle": ["删除这道题？", "Delete this challenge?"],
  "ch.card.deleteDesc": [
    "「{title}」将连同项目、攻击图、flag 记录和 WP 一起删除，操作不可恢复。",
    "“{title}” will be deleted together with its project, attack graph, flag records and writeup. This cannot be undone.",
  ],
  "ch.toast.toggled": ["已恢复攻击", "Attack resumed"],
  "ch.toast.paused": ["已暂停", "Paused"],
  "ch.toast.restarted": ["已重开，继续攻坚", "Restarted — keep pushing"],
  "ch.toast.containerCleaned": [
    "已请求删除容器，调度器将在数秒内回收",
    "Container deletion requested — the dispatcher will reclaim it shortly",
  ],
  "ch.toast.deleted": ["已删除题目及其攻击图", "Challenge and its attack graph deleted"],
  "ch.toast.actionFailed": ["操作失败", "Action failed"],
  "ch.toast.confirmDelete": ["确认删除 {title}？攻击图数据将一并删除。", "Delete “{title}”? Its attack graph data will be removed too."],
  "ch.bulk.pauseTitle": ["确认全部暂停？", "Pause everything?"],
  "ch.bulk.resumeTitle": ["确认全部恢复？", "Resume everything?"],
  "ch.bulk.pauseDesc": [
    "将暂停 {n} 道运行中的题目，正在执行的 Agent 任务会被安全取消。",
    "{n} running challenges will be paused; in-flight agent tasks are cancelled gracefully.",
  ],
  "ch.bulk.resumeDesc": [
    "将恢复 {n} 道已暂停的题目，Agent 从上次进度继续。",
    "{n} paused challenges will resume where the agents left off.",
  ],
  "ch.bulk.more": ["…等 {n} 道", "…and {n} more"],
  "ch.notify.flagTitle": ["🎯 {title} 出现 flag 候选", "🎯 Flag candidate on {title}"],
  "ch.notify.copy": ["复制", "Copy"],
  "ch.notify.copied": ["已复制到剪贴板", "Copied to clipboard"],
  "ch.notify.copyFailed": ["复制失败，请手动选中复制", "Copy failed — select it manually"],
  "ch.notify.enableDesktop": ["开启桌面通知", "Enable desktop notifications"],
  "ch.notify.desktopOn": ["桌面通知已开启", "Desktop notifications enabled"],
  "ch.notify.desktopBlocked": [
    "浏览器已阻止通知权限，请在地址栏设置中允许",
    "Notifications are blocked — allow them in the browser's site settings",
  ],
  "ch.notify.desktopUnsupported": [
    "当前浏览器不支持桌面通知",
    "This browser does not support desktop notifications",
  ],
  "ch.platform.title": ["平台绑定", "Platform binding"],
  "ch.platform.desc": [
    "绑定 CTFd / GZCTF 后，导入题目免填地址，验证正确的 flag 可自动回传计分。",
    "Bind CTFd / GZCTF so imports skip the address form and verified flags are submitted back automatically.",
  ],
  "ch.platform.type": ["平台类型", "Platform type"],
  "ch.platform.none": ["不绑定", "None"],
  "ch.platform.url": ["平台地址", "Platform URL"],
  "ch.platform.urlHint": ["如 https://ctf.example.com", "e.g. https://ctf.example.com"],
  "ch.platform.token": ["访问 Token", "Access token"],
  "ch.platform.tokenHint": [
    "CTFd：管理员 API Key；GZCTF：个人访问令牌",
    "CTFd: admin API key; GZCTF: personal access token",
  ],
  "ch.platform.tokenKeep": ["留空保持原 Token 不变", "Leave empty to keep the current token"],
  "ch.platform.autoSubmit": ["flag 验证正确后自动回传平台", "Auto-submit verified flags to the platform"],
  "ch.platform.save": ["保存绑定", "Save binding"],
  "ch.platform.saved": ["平台绑定已保存", "Platform binding saved"],
  "ch.platform.submitFlag": ["回传平台", "Submit to platform"],
  "ch.platform.submitting": ["回传中…", "Submitting…"],
  "ch.platform.submitOk": ["平台已接受：correct", "Platform accepted: correct"],
  "ch.platform.submitWrong": ["平台判定未通过", "Platform rejected the flag"],
  "ch.platform.submitFail": ["回传失败", "Submission failed"],
  "ch.platform.notBound": ["未绑定平台", "No platform bound"],
  "ch.platform.test": ["测试连接", "Test connection"],
  "ch.platform.testing": ["测试中…", "Testing…"],
  "ch.platform.testOk": ["平台连接成功", "Platform connection OK"],
  "ch.platform.testFail": ["连接失败", "Connection failed"],
  "dash.live": ["实时", "LIVE"],
  "dash.polling": ["轮询中", "POLLING"],
  "ch.toast.bulkDone": ["已暂停 {n} 道题目", "Paused {n} challenges"],
  "ch.toast.bulkResumed": ["已恢复 {n} 道题目", "Resumed {n} challenges"],
  "ch.toast.bulkPartial": ["已{verb} {ok} 道，{failed} 道失败", "{verb} {ok} OK, {failed} failed"],
  "ch.toast.bulkVerbPause": ["暂停", "paused"],
  "ch.toast.bulkVerbResume": ["恢复", "resumed"],
  "ch.toast.confirmDeleteCompetition": [
    "确认删除比赛 {name}？其中题目与攻击图将全部删除。",
    "Delete competition “{name}”? All its challenges and attack graphs will be removed.",
  ],
  "ch.toast.competitionDeleted": ["已删除比赛 {name}", "Competition “{name}” deleted"],
  "ch.toast.deleteFailed": ["删除失败", "Delete failed"],

  // ---- status / category metas ----
  "status.pending": ["待开始", "Pending"],
  "status.running": ["进行中", "Running"],
  "status.paused": ["已暂停", "Paused"],
  "status.solved": ["已解决", "Solved"],
  "cat.web": ["Web", "Web"],
  "cat.pwn": ["Pwn", "Pwn"],
  "cat.crypto": ["Crypto", "Crypto"],
  "cat.reverse": ["Reverse", "Reverse"],
  "cat.misc": ["Misc", "Misc"],
  "cat.other": ["Other", "Other"],

  // ---- challenge detail ----
  "cd.back": ["返回题目列表", "Back to challenges"],
  "cd.loading": ["加载中…", "Loading…"],
  "cd.loadFailed": ["题目加载失败", "Failed to load challenge"],
  "cd.notFound": ["题目不存在", "Challenge not found"],
  "cd.liveProcess": ["实时过程", "Live output"],
  "cd.restart": ["重开", "Restart"],
  "cd.delete": ["删除题目", "Delete challenge"],
  "cd.deleteContainer": ["删除容器", "Delete container"],
  "cd.flagPlaceholder": [
    "flag{...}  拿到 flag 后在此记录（回车=标记正确）",
    "flag{...}  record the flag here (Enter = mark correct)",
  ],
  "cd.flag.needInput": ["请先输入 flag", "Enter a flag first"],
  "cd.flag.dup": ["该 flag 已记录过相同结果", "This flag already has the same result recorded"],
  "cd.flag.dupCorrect": ["正确", "correct"],
  "cd.flag.dupWrong": ["错误", "wrong"],
  "cd.flag.dupPending": ["待验证", "unverified"],
  "cd.flag.recordedCorrect": ["已标记正确，题目解决", "Marked correct — challenge solved"],
  "cd.flag.recordedWrong": ["已标记错误", "Marked wrong"],
  "cd.flag.recorded": ["已记录", "Recorded"],
  "cd.flag.wpHint": [
    "正在后台自动撰写通俗版 WP，稍后在「WP」标签页查看并下载 Word 文档",
    "A plain-language write-up is being generated in the background — check the WP tab later to view and download the Word doc",
  ],
  "cd.flag.recordFailed": ["记录失败", "Failed to record"],
  "cd.flag.hist": ["提交记录", "Submissions"],
  "cd.flag.histEmpty": ["还没有提交记录", "No submissions yet"],
  "cd.flag.histRefill": ["点击回填到输入框", "Click to refill the input"],
  "cd.flag.injectedToast": ["提示已注入攻击图", "Hint injected into the attack graph"],
  "cd.hints.injectFailed": ["注入失败", "Injection failed"],
  "cd.detail.saved": ["详情已保存", "Details saved"],
  "cd.detail.savedHint": [
    "题目文本有变化时已作为 Hint 注入攻击图",
    "Text changes were injected into the attack graph as a hint",
  ],
  "cd.detail.saveFailed": ["保存失败", "Save failed"],
  "cd.exportFailed": ["导出失败", "Export failed"],
  "cd.timeline.copied": ["时间线已复制", "Timeline copied"],
  "cd.timeline.copyFailed": ["复制失败", "Copy failed"],
  "cd.tab.graph": ["攻击图", "Graph"],
  "cd.tab.timeline": ["时间线", "Timeline"],
  "cd.tab.activity": ["动态", "Activity"],
  "cd.tab.hints": ["提示", "Hints"],
  "cd.tab.qa": ["AI 问答", "Ask AI"],
  "cd.tab.writeup": ["WP", "Write-up"],
  "cd.tab.detail": ["详情", "Details"],
  "cd.qa.title": ["实时问答", "Live Q&A"],
  "cd.qa.hint": [
    "带着这道题的完整进度（描述、攻击图、时间线、提示、flag 记录）向 AI 提问；Enter 发送，Shift+Enter 换行",
    "Ask AI with the challenge's full progress (description, graph, timeline, hints, flags); Enter to send, Shift+Enter for newline",
  ],
  "cd.qa.placeholder": [
    "针对这道题提问，如：这个报错说明什么？下一步该试什么？",
    "Ask about this challenge, e.g. what does this error mean? What should I try next?",
  ],
  "cd.qa.ask": ["提问", "Ask"],
  "cd.qa.thinking": ["模型思考中…", "Thinking…"],
  "cd.qa.empty": [
    "还没有问答。针对题目描述、已知线索或卡住的步骤，直接开问。",
    "No Q&A yet. Ask about the description, clues, or wherever you're stuck.",
  ],
  "cd.qa.clear": ["清空", "Clear"],
  "cd.qa.clearFailed": ["清空失败", "Failed to clear"],
  "cd.qa.failed": ["这次回答失败", "This answer failed"],
  "cd.graph.none": ["该题目没有关联的攻击图项目", "No attack-graph project linked to this challenge"],
  "cd.graph.hint": [
    "点击节点查看全文 · 绿色终点线 = 直达 GOAL · 右下角小地图可拖拽缩放",
    "Click a node for full text · green edge into GOAL = direct hit · pan/zoom via the minimap bottom-right",
  ],
  "cd.timeline.title": ["攻坚时间线", "Attack timeline"],
  "cd.timeline.copy": ["复制", "Copy"],
  "cd.timeline.download": ["下载", "Download"],
  "cd.feed.empty": ["暂无动态", "No activity"],
  "cd.hints.injected": ["已注入提示", "Injected hints"],
  "cd.hints.empty": ["暂无提示", "No hints yet"],
  "cd.hints.new": ["注入新提示", "Inject a hint"],
  "cd.hints.desc": [
    "提示会出现在 Agent 的下一次决策上下文中，用于纠偏或补充情报。",
    "Hints enter the agent's next decision context — use them to correct course or add intel.",
  ],
  "cd.hints.placeholder": [
    "如：waf 过滤了 union，试试双写绕过",
    "e.g. the WAF filters UNION — try doubled-letter bypass",
  ],
  "cd.hints.inject": ["注入", "Inject"],
  "cd.detail.info": ["题目信息", "Challenge info"],
  "cd.detail.save": ["保存", "Save"],
  "cd.detail.title": ["标题", "Title"],
  "cd.detail.category": ["分类", "Category"],
  "cd.detail.difficulty": ["难度（0-10）", "Difficulty (0-10)"],
  "cd.detail.points": ["分值", "Points"],
  "cd.detail.description": ["题目描述", "Description"],
  "cd.detail.env": ["远程环境地址", "Remote environment URL"],
  "cd.detail.goal": ["目标说明", "Goal"],
  "cd.detail.hintNote": [
    "文本变化会以 Hint 形式追加进攻击图（事实不可变哲学）。",
    "Text changes are appended to the attack graph as hints (facts are immutable).",
  ],
  "cd.detail.project": ["攻击图项目", "Attack-graph project"],
  "cd.detail.projectId": ["项目 ID：", "Project ID: "],
  "cd.detail.status": ["状态：", "Status: "],
  "cd.detail.size": ["规模：", "Size: "],
  "cd.detail.exportYaml": ["导出 YAML", "Export YAML"],
  "cd.detail.exportTimeline": ["导出时间线", "Export timeline"],
  "cd.detail.noProject": ["无关联项目", "No linked project"],
  "cd.usage.title": ["Token 用量（本题）", "Token usage (this challenge)"],
  "cd.usage.calls": ["调用次数", "Calls"],
  "cd.usage.in": ["输入 tokens", "Input tokens"],
  "cd.usage.out": ["输出 tokens", "Output tokens"],
  "cd.usage.cache": ["缓存命中", "Cache hits"],
  "cd.usage.cost": ["费用 (USD)", "Cost (USD)"],
  "cd.usage.note": [
    "数据来自 agent 每轮任务的 result 消息采样；兼容网关未回传 usage 时相应项为 0。",
    "Sampled from each agent task's result message; entries stay 0 when the gateway doesn't report usage.",
  ],
  "cd.candidates.banner": [
    "检测到疑似 flag · 来自 agent 输出（点击整行填入上方输入框）",
    "Suspected flags from agent output — click a row to fill the input above",
  ],
  "cd.candidates.title": ["点击填入上方 flag 输入框", "Click to fill the flag input above"],
  "cd.candidates.filled": ["已填入 flag", "Flag filled in"],
  "cd.candidates.filledHint": [
    "确认无误后点击「标记正确」即可记录并触发自动 WP",
    "Once verified, hit “Correct” to record it and trigger the auto write-up",
  ],
  "cd.candidates.fill": ["填入", "Fill"],
  "cd.drawer.fact": ["事实 {id}", "Fact {id}"],
  "cd.drawer.intent": ["意图 {id}", "Intent {id}"],
  "cd.drawer.factDesc": ["攻击图中的一个事实节点", "A fact node in the attack graph"],
  "cd.drawer.intentDesc": ["由事实推导出的意图及其执行状态", "An intent derived from facts, with its execution state"],
  "cd.drawer.unconcluded": ["（未结论）", "(unconcluded)"],
  "cd.drawer.running": ["（执行中）", "(running)"],
  "cd.drawer.unclaimed": ["（待认领）", "(unclaimed)"],
  "cd.drawer.process": ["过程轨", "Process trail"],
  "cd.drawer.processDesc": [
    "该意图执行期间 agent 的思考与命令（按时间）",
    "Agent's thinking and commands during this intent (chronological)",
  ],
  "cd.drawer.processEmpty": ["暂无过程记录", "No process records"],
  "cd.drawer.processMore": ["还有 {n} 条更早的过程，到「实时过程」里看全量", "{n} earlier records — see the live process view"],

  // ---- attack graph ----
  "cd.filter.all": ["全部", "All"],
  "cd.filter.running": ["进行中", "Running"],
  "cd.filter.concluded": ["已结论", "Concluded"],
  "graph.node.origin": ["起点 ORIGIN", "ORIGIN"],
  "graph.node.goal": ["目标 GOAL", "GOAL"],
  "graph.node.fact": ["情报 FACT", "FACT"],
  "graph.legend.origin": ["起点", "Origin"],
  "graph.legend.goal": ["目标", "Goal"],
  "graph.legend.fact": ["情报", "Fact"],
  "graph.legend.pending": ["待认领", "Pending"],
  "graph.legend.running": ["执行中", "Running"],
  "graph.state.concluded": ["已结论", "Concluded"],
  "graph.state.running": ["执行中", "Running"],
  "graph.state.pending": ["待认领", "Pending"],
  "graph.state.arrived": ["到达", "Arrived"],
  "graph.minimap": ["小地图", "Minimap"],
  "graph.idle": [
    "Agent 启动后，攻击路径会在这里实时生长",
    "The attack path grows here live once the agent starts",
  ],

  // ---- workers ----
  "wk.title": ["算力 / 模型配置", "Models / Provider config"],
  "wk.subtitle": [
    "配置执行攻击任务的 AI 模型。保存后 Dispatcher 约 {n}s 自动热加载，无需重启。",
    "Configure the AI models that run attack tasks. The dispatcher hot-reloads in ~{n}s after saving.",
  ],
  "wk.btn.add": ["添加模型", "Add model"],
  "wk.empty": ["还没有配置任何模型", "No models configured"],
  "wk.empty.hint": ["添加第一个模型后，Dispatcher 会自动开始调度任务", "Add a model and the dispatcher starts scheduling automatically"],
  "wk.empty.btn": ["添加第一个模型", "Add the first model"],
  "wk.err.server": ["无法连接 cairn-server", "Cannot reach cairn-server"],
  "wk.err.server.hint": [
    "请确认服务已启动：uv run cairn serve（默认 127.0.0.1:8000）",
    "Make sure the server is running: uv run cairn serve (default 127.0.0.1:8000)",
  ],
  "wk.concurrency": ["并发 {n} · 优先级 {p}", "concurrency {n} · priority {p}"],

  // ---- worker form ----
  "wf.edit": ["编辑 · {name}", "Edit · {name}"],
  "wf.add": ["添加模型", "Add model"],
  "wf.desc": [
    "配置一个执行攻击任务的 AI 模型端点，保存后 Dispatcher 自动热加载。",
    "Configure an AI model endpoint for attack tasks — the dispatcher hot-reloads it automatically.",
  ],
  "wf.preset": ["供应商", "Provider"],
  "wf.preset.anthropic": ["Anthropic 官方", "Anthropic official"],
  "wf.preset.deepseek": ["DeepSeek（Anthropic 兼容）", "DeepSeek (Anthropic-compatible)"],
  "wf.preset.kimi": ["Kimi / Moonshot（Anthropic 兼容）", "Kimi / Moonshot (Anthropic-compatible)"],
  "wf.preset.glm": ["智谱 GLM（Anthropic 兼容）", "Zhipu GLM (Anthropic-compatible)"],
  "wf.preset.openai": ["OpenAI / 兼容（Codex）", "OpenAI / compatible (Codex)"],
  "wf.preset.ollama": ["Ollama（本地离线）", "Ollama (local, offline)"],
  "wf.preset.pi": ["Pi（多供应商路由）", "Pi (multi-provider router)"],
  "wf.preset.mock": ["Mock（本地联调，无需 Key）", "Mock (local testing, no key needed)"],
  "wf.preset.hint.pi": [
    "Pi 支持 PI_PROVIDER_API 指定供应商，可在额外环境变量里配置",
    "Pi supports PI_PROVIDER_API to select a provider — configure it under extra env vars",
  ],
  "wf.preset.hint.ollama": [
    "本地模型完全断网可用。容器内解题必须用 host.docker.internal:11434（localhost 指向容器自己）；API 密钥随便填非空字符串（如 ollama），Ollama 不校验",
    "Fully offline. Inside containers use host.docker.internal:11434 (localhost is the container itself); the API key is unchecked by Ollama — any non-empty value works",
  ],
  "wf.name": ["名称", "Name"],
  "wf.name.placeholder": ["如 deepseek-vdk", "e.g. deepseek-vdk"],
  "wf.model": ["模型", "Model"],
  "wf.baseUrl": ["接口地址", "Base URL"],
  "wf.apiKey": ["API 密钥", "API key"],
  "wf.apiKey.keep": ["留空保持不变", "Leave blank to keep current"],
  "wf.taskTypes": ["任务类型", "Task types"],
  "wf.task.bootstrap": ["引导", "Bootstrap"],
  "wf.task.reason": ["推理", "Reason"],
  "wf.task.explore": ["探索", "Explore"],
  "wf.categories": ["擅长分类", "Specialties"],
  "wf.categories.desc": ["不选 = 万能 worker；选中后同类题目优先派给它", "None = generalist; tagged categories are dispatched to this worker first"],
  "wf.maxRunning": ["并发上限", "Max concurrency"],
  "wf.priority": ["优先级", "Priority"],
  "wf.enabled": ["启用", "Enabled"],
  "wf.enabled.desc": ["关闭后不再参与调度", "When off it won't be scheduled"],
  "wf.extraEnv": ["额外环境变量", "Extra env vars"],
  "wf.addRow": ["添加", "Add"],
  "wf.save": ["保存", "Save"],
  "wf.err.name": ["名称不能为空", "Name can't be empty"],
  "wf.err.taskTypes": ["至少选择一个任务类型", "Pick at least one task type"],
  "wf.toast.updated": [
    "已更新 {name}，Dispatcher 约 {n}s 内自动加载",
    "Updated {name} — the dispatcher hot-reloads within ~{n}s",
  ],
  "wf.toast.added": [
    "已添加 {name}，Dispatcher 约 {n}s 内自动加载",
    "Added {name} — the dispatcher hot-reloads within ~{n}s",
  ],
  "wf.toast.saveFailed": ["保存失败", "Save failed"],

  // ---- worker card ----
  "wc.test.ok": ["{name} 连接正常", "{name} connection OK"],
  "wc.test.fail": ["{name} 连接失败", "{name} connection failed"],
  "wc.test.failed": ["测试请求失败", "Test request failed"],
  "wc.toast.toggled": ["切换失败", "Toggle failed"],
  "wc.toast.deleted": ["已删除 {name}", "Deleted {name}"],
  "wc.toast.deleteFailed": ["删除失败", "Delete failed"],
  "wc.toggleAria": ["{name} 启用开关", "Toggle {name}"],
  "wc.btn.test": ["测试连接", "Test connection"],
  "wc.btn.edit": ["编辑", "Edit"],
  "wc.btn.delete": ["删除", "Delete"],
  "wc.confirmDelete": ["确认删除 {name}？", "Delete {name}?"],

  // ---- settings ----
  "st.title": ["设置 / 系统参数", "Settings / System"],
  "st.versionLine": [
    "当前配置版本 v{v} · 更新于 {time}",
    "Config version v{v} · updated {time}",
  ],
  "st.card.runtime": ["运行时", "Runtime"],
  "st.card.timeouts": ["任务超时", "Task timeouts"],
  "st.card.container": ["攻击容器", "Attack containers"],
  "st.card.env": ["公共环境变量", "Common env vars"],
  "st.card.backup": ["数据与备份", "Data & backup"],
  "st.card.maintenance": ["事件日志维护", "Event-log maintenance"],
  "st.card.language": ["界面语言", "Interface language"],
  "st.language.desc": [
    "切换控制台界面显示语言（中文 / English），仅影响本机界面，立即生效。",
    "Switch the console UI language (中文 / English). Affects this browser's UI only, takes effect immediately.",
  ],
  "st.lang.zh": ["中文", "中文"],
  "st.lang.en": ["English", "English"],
  "st.hot": ["热生效", "hot reload"],
  "st.needsRestart": ["需重启 Dispatcher", "dispatcher restart required"],
  "st.save": ["保存全部", "Save all"],
  "st.reset": ["重置", "Reset"],
  "st.saving": ["保存中…", "Saving…"],
  "st.downloadBackup": ["下载数据库备份", "Download database backup"],
  "st.backup.desc": [
    "全部数据（题目/攻击图/配置）都在单个 SQLite 文件里（compose 用户为 datas/cairn/cairn.db）。做危险操作或比赛结束后下载一份快照。",
    "All data (challenges / attack graphs / config) lives in one SQLite file (compose users: datas/cairn/cairn.db). Grab a snapshot before risky ops or after the CTF ends.",
  ],
  "st.maintenance.desc": [
    "当前 {count} 条事件 · 数据库 {size}。agent 输出与调度心跳会让日志持续膨胀（服务每次启动也会自动清理 14 天前的事件）；裁剪只影响活动日志，攻击图、flag、WP 不受影响。",
    "Currently {count} events · database {size}. Agent output and scheduler heartbeats keep growing the log (startup also auto-prunes events older than 14 days); pruning only touches the activity log — graphs, flags and write-ups are untouched.",
  ],
  "st.keepDays": ["保留 {n} 天", "Keep {n} days"],
  "st.prune": ["清理旧事件", "Prune old events"],
  "st.pruning": ["清理中…", "Pruning…"],
  "st.pruned": ["已清理 {n} 条 {d} 天前的旧事件", "Pruned {n} events older than {d} days"],
  "st.prunedNone": ["没有 {d} 天前的旧事件", "No events older than {d} days"],
  "st.pruneFailed": ["清理失败", "Prune failed"],
  "st.err.server": ["无法连接 cairn-server", "Cannot reach cairn-server"],
  "st.err.server.hint": [
    "请确认服务已启动：uv run cairn serve（默认 127.0.0.1:8000）",
    "Make sure the server is running: uv run cairn serve (default 127.0.0.1:8000)",
  ],
  "st.unit.seconds": ["秒", "s"],
  "st.unit.minutes": ["分钟", "min"],
  "st.wd.title": ["看门狗 · 停滞检测与通知", "Watchdog · stagnation & notifications"],
  "st.wd.desc": [
    "项目长时间无新 Fact 时自动告警、注入换思路提示，并把关键事件推送到你的手机/群。",
    "Alerts on stalled projects, injects a course-correct hint, and pushes key events to your phone/chat.",
  ],
  "st.wd.enabled": ["启用停滞检测", "Enable stagnation detection"],
  "st.wd.minutes": ["无进展阈值", "No-progress threshold"],
  "st.wd.injectHint": ["自动注入换思路 Hint", "Auto-inject course-correct hint"],
  "st.wd.targets": ["通知渠道", "Notification targets"],
  "st.wd.type.ntfy": ["ntfy", "ntfy"],
  "st.wd.type.bark": ["Bark (iOS)", "Bark (iOS)"],
  "st.wd.type.wecom": ["企业微信", "WeCom bot"],
  "st.wd.type.webhook": ["Webhook", "Webhook"],
  "st.wd.addTarget": ["添加渠道", "Add target"],
  "st.wd.test": ["发送测试", "Send test"],
  "st.wd.save": ["保存看门狗配置", "Save watchdog config"],
  "st.wd.toast.saved": ["看门狗配置已保存", "Watchdog config saved"],
  "st.wd.toast.saveFailed": ["保存失败", "Save failed"],
  "st.wd.toast.testOk": ["测试消息已发送，查收", "Test sent — check your device"],
  "st.wd.toast.testFailed": ["测试发送失败", "Test failed"],
  "st.wd.loadFailed": ["看门狗配置加载失败", "Failed to load watchdog config"],
  "kb.title": ["技法卡 · 复盘知识库", "Technique cards · knowledge base"],
  "kb.desc": [
    "解过的题自动沉淀成可复用打法，下次同类题自动注入给 agent。",
    "Solved challenges distill into reusable playbooks, injected into future challenges of the same category.",
  ],
  "kb.add": ["新增技法卡", "Add card"],
  "kb.edit": ["编辑技法卡", "Edit card"],
  "kb.all": ["全部", "All"],
  "kb.empty": ["还没有技法卡——解出题目并生成 WP 后会自动沉淀，也可以手动添加。", "No cards yet — they distill automatically when a writeup is generated, or add one manually."],
  "kb.loadFailed": ["技法卡加载失败", "Failed to load technique cards"],
  "kb.field.category": ["分类", "Category"],
  "kb.field.title": ["打法名", "Title"],
  "kb.field.title.placeholder": ["如：小 e 直接开方", "e.g. small-e cube root"],
  "kb.field.points": ["要点", "Points"],
  "kb.field.points.placeholder": ["2-4 条要点，每条一行；可含命令与工具名", "2-4 lines; commands and tool names welcome"],
  "kb.save": ["保存", "Save"],
  "kb.source": ["来自「{title}」", "from \"{title}\""],
  "kb.origin.manual": ["手动添加", "manual"],
  "kb.err.required": ["打法名和要点不能为空", "Title and points are required"],
  "kb.toast.saved": ["技法卡已保存", "Card saved"],
  "kb.toast.saveFailed": ["保存失败", "Save failed"],
  "kb.toast.deleted": ["技法卡已删除", "Card deleted"],
  "kb.toast.deleteFailed": ["删除失败", "Delete failed"],

  // ---- knowledge 页（Des-CTF-Knowledge 桥）----
  "kn.title": ["知识库", "Knowledge base"],
  "kn.subtitle": [
    "Des-CTF-Knowledge 实战知识库：{cards} 张技法卡 · {wps} 篇 WP · payload 速查，比赛中自动注入给 agent",
    "Des-CTF-Knowledge: {cards} technique cards · {wps} writeups · payload cheatsheet, auto-injected mid-game",
  ],
  "kn.stat.distilled": ["蒸馏 {n}", "distilled {n}"],
  "kn.tab.search": ["检索台", "Search"],
  "kn.tab.payload": ["Payload 速查", "Payloads"],
  "kn.tab.cards": ["技法卡", "Technique cards"],
  "kn.search.placeholder": [
    "输入题面信号，如：jwt 双 token、堆溢出 tcache、频谱图隐写…",
    "Enter challenge signals, e.g. jwt dual token, tcache heap overflow, spectrogram stego…",
  ],
  "kn.search.button": ["检索", "Search"],
  "kn.search.searching": ["检索中…", "Searching…"],
  "kn.search.hint": [
    "与比赛中 agent 收到的 {kb_section} 同源：按信号词在专题章节 + 历史 WP + 陷阱信号里混合检索。",
    "Same source as the agent's {kb_section}: hybrid search across guide sections, past writeups and trap signals.",
  ],
  "kn.search.empty": ["输入信号词开始检索", "Enter signals to search"],
  "kn.search.noHits": ["没有命中——换个更具体的信号词试试", "No hits — try more specific signal words"],
  "kn.search.loadFailed": ["检索失败", "Search failed"],
  "kn.domainGuess": ["领域判定", "Domain"],
  "kn.search.workerView": ["agent 注入视角（{n} 字符预算块）", "agent injection view ({n}-char budget block)"],
  "kn.search.showBlock": ["查看注入块", "View injection block"],
  "kn.search.hideBlock": ["收起注入块", "Hide injection block"],
  "kn.payload.desc": [
    "按漏洞类型速查 PAYLOAD-CHEATSHEET 正文，worker 也可 curl /kb/payload?vuln=<类型> 自取。",
    "Look up PAYLOAD-CHEATSHEET sections by vuln type; workers can also curl /kb/payload?vuln=<type>.",
  ],
  "kn.payload.placeholder": ["选择或输入漏洞类型，如 ssti / deser / sql", "Pick or type a vuln type, e.g. ssti / deser / sql"],
  "kn.payload.notFound": ["未命中。可用类型：", "Not found. Available types:"],
  "kn.payload.loadFailed": ["payload 取用失败", "Failed to fetch payload"],
  "kn.cards.hint": [
    "含 KB 导入卡（kb_ 前缀）、比赛蒸馏卡与手动卡；佐证行是蒸馏去重后并进来的实战记录。",
    "Includes KB-imported (kb_ prefix), distilled and manual cards; evidence lines are field records merged in by distill-dedup.",
  ],
  "kn.cards.evidence": ["实战佐证", "Field evidence"],
  "kn.origin.kb_import": ["KB 导入", "KB import"],
  "kn.cards.count": ["{n} 张卡", "{n} cards"],
  "st.toast.saved": ["配置已保存", "Config saved"],
  "st.toast.saved.desc": [
    "除标注「需重启」的项外，Dispatcher 将自动热加载",
    "The dispatcher hot-reloads everything except items marked restart-required",
  ],
  "st.toast.saveFailed": ["保存失败", "Save failed"],
  "st.toast.backedUp": ["数据库备份已下载", "Database backup downloaded"],
  "st.toast.backupFailed": ["备份失败", "Backup failed"],
  "st.statsLoading": ["统计加载中…", "Loading stats…"],

  // ---- settings: runtime ----
  "st.rt.maxWorkers": ["全局最大并发任务", "Max concurrent tasks"],
  "st.rt.maxProjects": ["最大并行项目数", "Max parallel projects"],
  "st.rt.maxProjectWorkers": ["单项目最大并发", "Concurrency per project"],
  "st.rt.interval": ["调度间隔", "Scheduling interval"],
  "st.rt.healthcheck": ["健康检查超时", "Health-check timeout"],
  "st.rt.startupHealthcheck": ["启动健康检查", "Startup health check"],
  "st.rt.startupOnly": ["仅启动时", "Startup only"],
  "st.rt.disabledOpt": ["禁用", "Disabled"],
  "st.rt.execution": ["执行模式", "Execution mode"],
  "st.rt.exec.container": ["container（Kali 容器）", "container (Kali container)"],
  "st.rt.exec.local": ["local（本机 CLI）", "local (host CLI)"],
  "st.rt.promptGroup": ["Prompt 组", "Prompt group"],

  // ---- settings: task timeouts ----
  "st.task.bootstrapTimeout": ["Bootstrap 超时", "Bootstrap timeout"],
  "st.task.bootstrapConclude": ["Bootstrap 总结超时", "Bootstrap conclude timeout"],
  "st.task.reasonTimeout": ["Reason 超时", "Reason timeout"],
  "st.task.reasonIntents": ["Reason 最大意图数", "Reason max intents"],
  "st.task.exploreTimeout": ["Explore 超时", "Explore timeout"],
  "st.task.exploreConclude": ["Explore 总结超时", "Explore conclude timeout"],

  // ---- settings: container ----
  "st.ct.image": ["镜像", "Image"],
  "st.ct.network": ["网络模式", "Network mode"],
  "st.ct.completedAction": ["完成后动作", "On-completion action"],
  "st.ct.act.stop": ["stop（保留容器）", "stop (keep container)"],
  "st.ct.act.remove": ["remove（删除容器）", "remove (delete container)"],
  "st.ct.act.keep": ["keep（保持运行）", "keep (leave running)"],
  "st.ct.attachmentsDir": [
    "附件目录（留空 = 默认 ~/.local/share/cairn/attachments）",
    "Attachments dir (blank = default ~/.local/share/cairn/attachments)",
  ],
  "st.ct.attachmentsDir.hint": [
    "每道题的附件会只读挂载到容器 /home/kali/attachments；目录挂载实时生效，题目进行中也能传。",
    "Per-challenge attachments mount read-only at /home/kali/attachments; the bind updates live — uploads work mid-run.",
  ],
  "st.ct.mem": [
    "内存上限（留空不限制，如 4g / 2048m）",
    "Memory limit (blank = unlimited, e.g. 4g / 2048m)",
  ],
  "st.ct.pids": ["进程数上限（留空不限制）", "PIDs limit (blank = unlimited)"],
  "st.ct.pids.hint": [
    "防止 agent 编译/扫描吃满宿主机资源；重启 Dispatcher 后对新容器生效。",
    "Keeps the agent from exhausting host resources; applies to new containers after a dispatcher restart.",
  ],
  "st.ct.caps": ["额外 Linux 权限（逗号分隔）", "Extra Linux capabilities (comma-separated)"],
  "st.ct.caps.placeholder": ["如 SYS_PTRACE", "e.g. SYS_PTRACE"],
  "st.ct.noContainer": ["local 模式下不使用容器配置", "No container config in local mode"],

  // ---- settings: common env ----
  "st.env.desc": [
    "合并进每个 worker 的环境变量（worker 自身的值优先）",
    "Merged into every worker's env (per-worker values win)",
  ],
  "st.env.add": ["添加", "Add"],

  // ---- error / 404 ----
  "err.title": ["系统发生异常", "Something went wrong"],
  "err.unknown": ["渲染过程中出现未知错误", "Unknown error during render"],
  "err.retry": ["重试", "Retry"],
  "err.home": ["返回首页", "Back home"],
  "nf.body": ["这里没有 flag，换个路径找找", "No flags here — try another path"],

  // ---- competition dialog ----
  "cmp.title": ["新建比赛", "New competition"],
  "cmp.desc": ["一次 CTF 赛事对应一个题目集合。", "One CTF event = one challenge collection."],
  "cmp.name": ["比赛名称", "Competition name"],
  "cmp.name.placeholder": ["如 XCTF 2026 Finals", "e.g. XCTF 2026 Finals"],
  "cmp.notes": ["备注（可选）", "Notes (optional)"],
  "cmp.notes.placeholder": ["队伍、时间、平台链接…", "Team, schedule, platform link…"],
  "cmp.btn.create": ["创建", "Create"],
  "cmp.err.name": ["请填写比赛名称", "Competition name is required"],
  "cmp.toast.created": ["已创建比赛 {name}", "Competition {name} created"],
  "cmp.toast.failed": ["创建失败", "Create failed"],

  // ---- challenge wizard ----
  "cw.title": ["新建题目", "New challenge"],
  "cw.desc": [
    "创建后会生成对应的攻击图项目，Agent 自动开始分析。",
    "A matching attack-graph project is created and the agent starts analyzing right away.",
  ],
  "cw.f.title": ["题目名称", "Title"],
  "cw.f.title.placeholder": ["如 Baby SQLi", "e.g. Baby SQLi"],
  "cw.f.category": ["分类", "Category"],
  "cw.f.difficulty": ["难度（0-10）", "Difficulty (0-10)"],
  "cw.f.points": ["分值", "Points"],
  "cw.f.description": ["题目描述", "Description"],
  "cw.f.description.placeholder": ["粘贴题目附件描述、登录入口等信息…", "Paste the brief, login info, etc…"],
  "cw.f.env": ["远程环境地址", "Remote environment"],
  "cw.f.env.placeholder": [
    "http://xx.example.com:8080 或 nc 1.2.3.4 9999",
    "http://chall.example.com:8080 or nc 1.2.3.4 9999",
  ],
  "cw.f.env.hint": [
    "HTTP 页面、nc 连接信息等，会一并提供给 Agent。",
    "HTTP pages, nc connection info etc. are handed to the agent.",
  ],
  "cw.f.goal": ["目标说明（可选）", "Goal (optional)"],
  "cw.f.goal.placeholder": [
    "留空则默认目标：解出题目并捕获 flag",
    "Blank = default goal: solve the challenge and capture the flag",
  ],
  "cw.f.hint": ["初始提示（可选）", "Initial hint (optional)"],
  "cw.f.hint.placeholder": [
    "已知的入手思路，将以 Hint 形式注入攻击图",
    "Known starting angles — injected into the graph as a hint",
  ],
  "cw.btn.create": ["创建并启动", "Create & start"],
  "cw.err.title": ["请填写题目名称", "Challenge title is required"],
  "cw.toast.created": ["已创建 {title}", "{title} created"],
  "cw.toast.created.desc": [
    "攻击图已初始化，Dispatcher 将自动开始调度 Agent；有附件的题记得去详情页「题目附件」上传（容器内自动挂载）",
    "Attack graph initialized — the dispatcher starts scheduling agents automatically. For challenges with files, upload them under \"Attachments\" in the detail page (auto-mounted in the container).",
  ],
  "cw.toast.failed": ["创建失败", "Create failed"],

  // ---- import dialog ----
  "im.title": ["批量导入题目", "Bulk import challenges"],
  "im.desc": [
    "支持直接从 CTFd / GZCTF 平台拉取（含附件自动下载挂载），或粘贴 JSON 手动导入。",
    "Pull directly from CTFd / GZCTF (attachments auto-downloaded & mounted) or paste JSON.",
  ],
  "im.tab.platform": ["从平台拉取", "From platform"],
  "im.tab.json": ["粘贴 JSON", "Paste JSON"],
  "im.platformType": ["平台类型", "Platform"],
  "im.platform.ctfd": ["CTFd（含 BUUCTF 等）", "CTFd (incl. BUUCTF)"],
  "im.platform.gzctf": ["GZCTF（含 DASCTF 等）", "GZCTF (incl. DASCTF)"],
  "im.limit": ["拉取数量上限", "Max challenges to pull"],
  "im.baseUrl": ["平台地址", "Platform URL"],
  "im.token": ["API Token", "API Token"],
  "im.token.placeholder": [
    "平台「设置 → 个人 API」里生成",
    "Generate under the platform's settings → personal API",
  ],
  "im.token.hintPre": ["CTFd 用 ", "CTFd uses "],
  "im.token.hintPost": [
    "，GZCTF 用 Bearer token；仅在本机后端调用，不会离开你的电脑。",
    " while GZCTF uses a Bearer token — calls stay on your machine.",
  ],
  "im.json": ["JSON 内容", "JSON content"],
  "im.sample": ["填入示例", "Fill sample"],
  "im.pulling": [
    "正在拉取平台数据并下载附件，可能需要一点时间…",
    "Pulling platform data & downloading attachments — this can take a moment…",
  ],
  "im.btn.start": ["开始导入", "Start import"],
  "im.btn.pull": ["拉取并导入", "Pull & import"],
  "im.parse.err.array": [
    "格式错误：应为题目对象数组",
    "Invalid format: expected an array of challenge objects",
  ],
  "im.parse.err.title": ["第 {n} 题缺少 title 字段", "Item {n} is missing the title field"],
  "im.toast.jsonFailed": ["JSON 解析失败", "Failed to parse JSON"],
  "im.toast.done": ["导入完成：{n} 道题已创建", "Import complete: {n} challenges created"],
  "im.toast.partial": ["部分导入成功（{s}/{total}）", "Partially imported ({s}/{total})"],
  "im.toast.failed": ["导入失败", "Import failed"],
  "im.err.url": [
    "平台地址需以 http:// 或 https:// 开头",
    "Platform URL must start with http:// or https://",
  ],
  "im.toast.platformOk.desc": [
    "附件已自动下载挂载，去题目列表看看吧",
    "Attachments downloaded & mounted — check the challenge list",
  ],
  "im.toast.none": ["没有导入任何题目", "No challenges imported"],
  "im.toast.none.desc": [
    "平台返回了空列表（检查 token 是否有效、比赛是否已开放题目）",
    "The platform returned an empty list (check the token and that challenges are visible)",
  ],
  "im.toast.platformFailed": ["平台导入失败", "Platform import failed"],
  "im.summary": ["导入 {n} 题 · 附件 {a} 个", "Imported {n} challenges · {a} attachments"],
  "im.summary.errors": ["{n} 条失败", "{n} failed"],
  "im.summary.combined": ["{main}，{extra}", "{main}; {extra}"],

  // ---- dispatcher status ----
  "ds.online": ["Dispatcher 在线", "Dispatcher online"],
  "ds.offline": ["Dispatcher 离线", "Dispatcher offline"],
  "ds.unknown": ["Dispatcher 状态未知", "Dispatcher status unknown"],
  "ds.word.online": ["在线", "online"],
  "ds.word.offline": ["离线", "offline"],
  "ds.heartbeat": [
    "上次心跳：{n}s 前 · 启用模型 {m} 个",
    "last heartbeat: {n}s ago · {m} model(s) enabled",
  ],
  "ds.banner.noModels": [
    "尚未配置任何模型，Agent 不会执行攻坚任务。",
    "No models configured yet — agents can't run attack tasks.",
  ],
  "ds.banner.goWorkers": ["前往算力页配置 →", "Configure in Models →"],
  "ds.banner.offline": [
    "Dispatcher 离线（超过 {n}s 未心跳），任务不会调度。",
    "Dispatcher offline (no heartbeat for {n}s) — tasks won't be scheduled.",
  ],

  // ---- event kinds ----
  "ev.competition.created": ["创建比赛", "Competition created"],
  "ev.competition.updated": ["更新比赛", "Competition updated"],
  "ev.competition.deleted": ["删除比赛", "Competition deleted"],
  "ev.challenge.created": ["创建题目", "Challenge created"],
  "ev.challenge.updated": ["更新题目", "Challenge updated"],
  "ev.challenge.deleted": ["删除题目", "Challenge deleted"],
  "ev.challenge.status_changed": ["题目启停", "Challenge toggled"],
  "ev.challenge.restarted": ["重开题目", "Challenge restarted"],
  "ev.challenge.flag_recorded": ["记录 Flag", "Flag recorded"],
  "ev.challenge.imported": ["平台导入", "Platform import"],
  "ev.competition.platform_updated": ["更新平台绑定", "Platform binding updated"],
  "ev.platform.submitted": ["回传平台", "Flag submitted to platform"],
  "ev.writeup.generating": ["撰写 WP", "Writing write-up"],
  "ev.writeup.generated": ["生成 WP", "Write-up ready"],
  "ev.attachment.created": ["上传附件", "Attachment uploaded"],
  "ev.attachment.deleted": ["删除附件", "Attachment deleted"],
  "ev.task.usage": ["Token 消耗", "Token usage"],
  "ev.project.created": ["创建项目", "Project created"],
  "ev.project.status_changed": ["项目启停", "Project toggled"],
  "ev.project.completed": ["达成目标", "Goal reached"],
  "ev.project.reopened": ["重开项目", "Project reopened"],
  "ev.project.stagnant": ["项目停滞", "Project stagnant"],
  "ev.stagnant.summary": ["{minutes} 分钟无进展 · 剩余意图 {intents}", "{minutes} min without progress · {intents} open intents"],
  "ev.project.deleted": ["删除项目", "Project deleted"],
  "ev.intent.created": ["生成意图", "Intent created"],
  "ev.intent.concluded": ["产出事实", "Fact produced"],
  "ev.hint.created": ["注入提示", "Hint injected"],
  "ev.task.dispatched": ["派发任务", "Task dispatched"],
  "ev.task.finished": ["任务完成", "Task finished"],
  "ev.task.output": ["过程输出", "Process output"],
  "ev.config.updated": ["更新配置", "Config updated"],
  "ev.status.paused": ["已暂停", "paused"],
  "ev.status.resumed": ["已恢复", "resumed"],
  "ev.flag.correct": ["flag 正确", "flag correct"],
  "ev.flag.wrong": ["flag 错误", "flag wrong"],
  "ev.flag.pending": ["flag 待验证", "flag unverified"],
  "ev.writeup.ai": ["AI 撰写 · {model}", "AI-written · {model}"],
  "ev.writeup.auto": ["自动整理模式", "auto-compiled"],

  // ---- write-up panel ----
  "wp.title": ["Writeup · 通俗攻略", "Write-up · plain-language walkthrough"],
  "wp.autoBadge": ["自动整理", "auto-compiled"],
  "wp.generating": ["生成中 · {t}（可离开页面）", "Generating · {t} (safe to leave)"],
  "wp.regenerate": ["重新生成", "Regenerate"],
  "wp.generate": ["AI 生成 WP", "Generate write-up"],
  "wp.download": ["下载 Word 文档", "Download Word doc"],
  "wp.generatedAt": [
    "生成于 {time} · 可直接下载提交到比赛平台",
    "Generated {time} · ready to download and submit",
  ],
  "wp.done": ["WP 已生成", "Write-up ready"],
  "wp.doneGeneric": ["生成结束", "Generation finished"],
  "wp.modelBy": ["模型：{model}", "Model: {model}"],
  "wp.autoMode": ["本次为自动整理（模型调用未成功，可点「重新生成」重试）", "auto-compiled (model call failed — Regenerate to retry)"],
  "wp.alreadyRunning": ["已在生成中，请稍候", "Already generating — hang tight"],
  "wp.genFailed": ["WP 生成失败", "Write-up generation failed"],
  "wp.pendingHint": [
    "AI 正在通读攻击图撰写攻略，通常需要 1~3 分钟…",
    "The AI is reading the attack graph and writing — usually 1–3 minutes…",
  ],
  "wp.hintSolved": [
    "flag 确认后会自动生成；也可以现在就让 AI 根据攻击图先写一版。",
    "Generates automatically once the flag is confirmed; you can also have the AI draft one from the attack graph now.",
  ],
  "wp.hintUnsolved": [
    "拿到 flag 并标记正确后会自动生成；也可以现在就让 AI 根据攻击图先写一版。",
    "Generates automatically once you record a correct flag; you can also have the AI draft one from the attack graph now.",
  ],

  // ---- live process ----
  "lp.title": ["实时过程 · {name}", "Live output · {name}"],
  "lp.count": ["{n} 条 · 实时流", "{n} lines · live stream"],
  "lp.count.polling": ["{n} 条 · 轮询中", "{n} lines · polling"],
  "lp.desc": [
    "Claude 的思考、工具调用与结论实时滚动；任务未运行时显示最近一次输出",
    "Claude's thinking, tool calls and verdict stream live; shows the latest output when idle",
  ],
  "lp.waiting": [
    "等待任务输出…启动题目后，agent 的思考与工具调用会实时显示在这里",
    "Waiting for task output… once the challenge starts, the agent's thinking and tool calls stream here",
  ],
  "lp.follow": [
    "滚动到底部自动跟随 · 上滚即暂停跟随",
    "Auto-follows at the bottom · scrolling up pauses follow",
  ],
  "lp.clear": ["清屏", "Clear"],
  "lp.type.assistant": ["输出", "LLM"],
  "lp.type.thinking": ["推理", "Thinking"],
  "lp.type.tool": ["工具", "Tool"],
  "lp.type.system": ["系统", "System"],
  "lp.type.result": ["结论", "Result"],

  // ---- attachments ----
  "att.title": ["题目附件", "Attachments"],
  "att.descPre": [
    "zip / pcap / apk 等文件上传后自动只读挂载到 worker 容器 ",
    "zip / pcap / apk uploads are mounted read-only into the worker container at ",
  ],
  "att.descPost": [
    " 目录，并注入提示告知 agent。容器创建前后上传都有效。",
    ", with a hint injected so the agent knows. Works before or after container creation.",
  ],
  "att.upload": ["上传附件", "Upload"],
  "att.empty": [
    "暂无附件 —— 有附件的题（pwn / reverse / misc）建议先在这里上传",
    "No attachments — for challenges that ship files (pwn / reverse / misc), upload them here first",
  ],
  "att.uploadedToast": ["已上传 {n} 个附件", "Uploaded {n} attachment(s)"],
  "att.uploadedDesc": [
    "文件已挂载进 worker 容器 {mount}/，并自动注入提示让 agent 知情",
    "Mounted into the worker container at {mount}/, with a hint auto-injected so the agent knows",
  ],
  "att.uploadFailed": ["上传失败：{name}", "Upload failed: {name}"],
  "att.deletedToast": ["附件已删除", "Attachment deleted"],
  "att.deleteFailed": ["删除失败", "Delete failed"],
  "att.deleteAria": ["删除附件 {name}", "Delete attachment {name}"],

  // ---- shared ----
  "c.confirm": ["确认", "Confirm"],
  "c.cancel": ["取消", "Cancel"],
  "c.delete": ["删除", "Delete"],
  "c.close": ["关闭", "Close"],
  "c.error": ["错误", "Error"],
} as const;

export type DictKey = keyof typeof DICT;

type Params = Record<string, string | number>;

function translate(key: DictKey, lang: Lang, params?: Params): string {
  const entry = DICT[key];
  // 防御：热更新瞬间或动态 key 未命中时退回原 key，避免整页崩进错误边界。
  if (!entry) return key;
  let text: string = lang === "zh" ? entry[0] : entry[1];
  if (params) {
    for (const [name, value] of Object.entries(params)) {
      text = text.replaceAll(`{${name}}`, String(value));
    }
  }
  return text;
}

const STORAGE_KEY = "cairn-lang";

const LangContext = React.createContext<{
  lang: Lang;
  setLang: (lang: Lang) => void;
  t: (key: DictKey, params?: Params) => string;
}>({ lang: "zh", setLang: () => {}, t: (key) => DICT[key]?.[0] ?? key });

export function LanguageProvider({ children }: { children: React.ReactNode }) {
  const [lang, setLangState] = React.useState<Lang>("zh");

  React.useEffect(() => {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (saved === "en" || saved === "zh") setLangState(saved);
  }, []);

  const setLang = React.useCallback((next: Lang) => {
    setLangState(next);
    window.localStorage.setItem(STORAGE_KEY, next);
  }, []);

  const t = React.useCallback(
    (key: DictKey, params?: Params) => translate(key, lang, params),
    [lang],
  );

  const value = React.useMemo(() => ({ lang, setLang, t }), [lang, setLang, t]);
  return <LangContext.Provider value={value}>{children}</LangContext.Provider>;
}

export function useLang() {
  return React.useContext(LangContext);
}
