<div align="center">

# Zorvyn CTF 操作台

### AI 多智能体 CTF 攻坚控制台

基于 [oritera/Cairn](https://github.com/oritera/Cairn) 二开的 CTF 比赛专用版本：

**保留** Cairn 的黑板（Fact / Intent / Hint）+ OODA 循环多智能体引擎，**新增** CTF 题目域、暗色赛博风 Web 控制台、UI 直接配置模型、Docker 一键部署。

</div>

---

## 功能总览

| 模块 | 说明 |
| --- | --- |
| 🎯 题目管理 | 按比赛建题（web / pwn / crypto / reverse / misc），支持 JSON 批量导入，卡片墙 + 分类色标 + 状态徽章 |
| 🕸️ 攻击图 | 每题自动创建攻击图项目，react-flow 可视化 Fact→Intent→Fact 推进链，running 意图呼吸动画 |
| 🚩 Flag 流程 | 提交 flag 标记正确 → 自动结题归档；错误 → 一键重开新一轮攻坚 |
| 💬 Hint 注入 | 人类随时向攻击图注入提示（题目修改也以 Hint 追加，保持 Fact 不可变哲学） |
| 📊 仪表盘 | 比赛进度环、分类进度条、运行中任务、实时动态流（5s 轮询） |
| 🤖 算力配置 | Anthropic / DeepSeek / Kimi / GLM / OpenAI 兼容 / **Ollama 本地离线** 等预设，API Key 在 UI 配置，**约 5 秒热生效**，无需重启 Dispatcher |
| ⏯️ 生命周期 | 每题独立 启动 / 暂停 / 恢复 / 重开 / 删除，映射底层项目状态 |
| 📝 WP 自动生成 | 提交版 / 内部教学版 / 双版本独立生成，纳入有效步骤、实际 EXP、Flag 回显与截图；单题 Word、赛事 DOCX 与含图片的 ZIP 导出，详见 [WP 使用说明](docs/writeup-upgrade.md) |
| 💬 AI 实时问答 | 题目详情页「AI 问答」标签：带着该题完整进度（描述/攻击图/时间线/提示/flag）向模型提问，历史持久化、支持追问（独立 120s 超时） |
| 🐳 容器治理 | WP 完成自动删容器 + 详情页手动删除按钮 + 完成后动作 remove；启动健康检查失败**自动重试而非退出**（云 worker 断网/抖动自恢复） |
| 🛡️ 数据安全 | SQLite WAL + busy_timeout；事件表 14 天保留期 + 每 6 小时周期清理；启动器每日自动备份数据库（保留 7 份） |

## 架构

```
浏览器 ──► cairn-web (3000, Next.js 15 + shadcn/ui 暗色)
             │ BFF 代理 /api/cairn/*（规避 CORS）
             ▼
          cairn-server (8000, FastAPI + SQLite)  ← 唯一数据源
             │ ▲ GET /config/dispatch（配置热加载）  ▲ POST /events（任务事件）
             ▼
          cairn-dispatcher ──docker.sock──► Kali worker 容器（每题一个）
```

## 快速开始（Docker Compose）

前置要求：Docker Desktop（含 WSL2）或任意 Docker 环境。

```bash
cd ZorvynCTF
docker compose up -d --build
```

启动完成后：

| 服务 | 地址 |
| --- | --- |
| Web 控制台 | http://localhost:3000 |
| 引擎 API（一般无需直连） | http://localhost:8000/docs |

首次使用流程：

1. 打开 http://localhost:3000/workers ，添加模型（选供应商预设 → 填 API Key → 测试连接 → 保存）
2. 打开 /challenges ，创建比赛 → 手动建题或粘贴 JSON 批量导入
3. Dispatcher 每 5 秒拉取一次配置，配置好模型后自动开始调度攻坚
4. 在题目详情页查看攻击图、注入 Hint、记录 flag

数据持久化在 `./datas/cairn/cairn.db`（SQLite）。

## Windows / 本机开发流

不需要 Docker。最简单的方式是一键脚本（自动开三个窗口）：

```bat
scripts\dev.bat                     :: server + web
scripts\dev.bat --with-dispatcher   :: 再加 dispatcher
```

或手动分三终端运行：

```bash
# 终端 1：引擎（uv）
cd ZorvynCTF/cairn
uv run cairn serve --host 127.0.0.1

# 终端 2：Web（pnpm）
cd ZorvynCTF/web
pnpm install
pnpm dev          # http://localhost:3000

# 终端 3：Dispatcher（配置已入数据库，无需 dispatch.yaml）
cd ZorvynCTF/cairn
uv run cairn dispatch --server http://127.0.0.1:8000
```

模型同样在 http://localhost:3000/workers 配置。容器执行模式需要 Docker Desktop；本机开发若要用本地执行模式，可在 /settings 切换 execution 为 `local`。

Windows 也可以一键拉起/停止（自动跳过已在运行的组件，可安全重复执行）：

```powershell
ZorvynCTF\scripts\start-cairnctf.ps1   # server + dispatcher + web 三个窗口
ZorvynCTF\scripts\stop-cairnctf.ps1    # 全部停止
```

### Worker 镜像（容器模式必读）

Dispatcher 首次启动题目时会拉取 `ghcr.io/oritera/cairn-worker-container:latest`（Kali 全量镜像，约十几 GB）。
**国内网络 ghcr.io 直连经常超时**，推荐二选一：

```bash
# 方案 A：本地构建精简镜像（tag 与上游同名，dispatcher 零配置改动）
#   只含常用 CTF 工具 + claude CLI，走 kali/npmmirror/清华 pypi 源，约 1-2 GB
docker build -f container/Dockerfile.slim -t ghcr.io/oritera/cairn-worker-container:latest container/

# 方案 B：走镜像加速拉全量（可用性随网络波动）
docker pull ghcr.nju.edu.cn/oritera/cairn-worker-container:latest
docker tag ghcr.nju.edu.cn/oritera/cairn-worker-container:latest ghcr.io/oritera/cairn-worker-container:latest
```

题目任务执行时 agent 运行在持久容器里，缺的工具可在任务中 `sudo apt install` 即装即用。

## 与上游 Cairn 的主要差异

- 新增 CTF 域：`competitions` / `challenges` / `challenge_flags` 表与 REST 路由（`server/routers/ctf.py`）
- 模型配置从 `dispatch.yaml` 迁移到数据库配置中心，UI 编辑、`GET /config/dispatch` 下发、Dispatcher 热加载
- 新增事件流 `events` 表：题目/任务/项目事件统一入库，前端轮询展示；dispatcher 将 claude 的 stream-json 输出实时上报为 `task.output` 事件，题目详情页「实时过程」抽屉可实时观看 agent 思考与工具调用
- AI Writeup：flag 标记正确后默认生成 `submit` 提交版；题目详情页可选择 `rookie` 内部教学版或 `both` 双版本。两份写作规则独立调用模型，按版本保存到 `challenge_writeup_versions`，旧单篇 WP 迁移为 `rookie`，`challenge_writeups` 保留兼容投影。支持截图预览、单题 Word 与赛事双版本导出，无可用模型时生成明确标注的证据摘录；参见 [WP 使用说明](docs/writeup-upgrade.md)。
- 新增疑似 Flag 捕获：`GET /challenges/{id}/flag-candidates` 扫描 agent 实时输出与攻击图事实中的 flag 形态字符串，题目页自动浮出候选条，点击一键填入
- 新增 `web/`：Next.js 15 + Tailwind v4 + shadcn/ui 暗色赛博风控制台（仪表盘 / 题目 / 算力 / 设置）
- 新增 `scripts/start-cairnctf.ps1` / `stop-cairnctf.ps1`：Windows 一键拉起/停止 server + dispatcher + web（可重复执行，已在跑的组件自动跳过）
- 新增题目附件系统：`POST/GET /challenges/{id}/attachments` + `DELETE /attachments/{id}`（multipart 上传，≤200MB，sha256 校验）；文件存放在 `<数据目录>/attachments/<project_id>/`，dispatcher 建容器时把该目录**只读挂载**到 `/home/kali/attachments`——目录级挂载意味着题目进行中上传的文件也实时可见；上传自动注入 hint 告知 agent 附件位置。容器根目录可在「设置 → 容器配置 → 附件目录」自定义
- 新增 CTFd / GZCTF 平台导入：题目页「批量导入 → 从平台拉取」，填平台地址 + API Token 即可批量建题，HTML 描述自动转纯文本、分类自动归一化、附件自动下载并挂载（`POST /competitions/{id}/import`）
- 新增 Token 用量统计：dispatcher 从 claude CLI 的 result 消息采样 usage/费用上报为 `task.usage` 事件，`GET /stats/usage` 按题目/比赛/全局聚合；仪表盘显示 Tokens 总量，题目详情页显示本题消耗明细
- 攻击图支持按状态过滤聚焦：图右上角「全部 / 进行中 / 已结论」三档切换，聚焦时保留 origin/goal 及相关事实
- 运维与防护：事件日志自动裁剪（启动时清 14 天前 + 设置页手动清理，攻击图/flag/WP 不受影响）；容器支持内存/进程数上限（防 agent 编译吃满宿主机）；挑战卡片显示附件数量角标；`GET /system/backup` 一键下载数据库快照
- Dispatcher 支持 `cairn dispatch --server URL`（配置中心模式），`--config` 变为可选兜底

原版说明见 [README.cairn.md](./README.cairn.md)。

## 环境变量参考

| 变量 | 作用 | 默认值 |
| --- | --- | --- |
| `CAIRN_ACCESS_TOKEN` | 可选访问口令；设置后开启服务端鉴权与 Web 解锁页，Dispatcher 自动携带 Bearer 凭证 | 空（本地免登录） |
| `CAIRN_KB_ROOT` | 外挂 `Des-CTF-Knowledge` 知识库目录 | `~/.local/share/cairn/kb` |
| `CAIRN_KB_WARMUP` | 设为 `0` 关闭启动时知识库索引预热（测试常用） | `1`（开启） |
| `CAIRN_HOST_ATTACHMENTS_DIR` | Docker Compose 场景下宿主机侧附件目录路径，用于挂载给同级 Worker 容器 | 空（直用本地路径） |
| `CAIRN_SERVER_URL` | Next.js BFF 代理上游地址 | `http://127.0.0.1:8000` |

## 目录结构

```
Zorvyn CTF 操作台/
├── cairn/               # Python 引擎（FastAPI server + dispatcher）
│   └── src/cairn/
│       ├── server/      #   API、SQLite、CTF/配置/事件路由
│       └── dispatcher/  #   调度循环、worker 运行时
├── web/                 # Next.js 控制台
│   └── src/app/         #   /dashboard /challenges /workers /settings
├── docker-compose.yaml  # server + web + dispatcher 一键编排
└── dispatch.example.yaml  # 上游文件模式配置示例（可选兜底）
```

## 许可证

本项目是 [oritera/Cairn](https://github.com/oritera/Cairn) 的衍生作品，沿用 **AGPL-3.0** 许可证（见 [LICENSE](./LICENSE)）。

```
Zorvyn CTF 操作台 — AI multi-agent CTF console
Copyright (C) 2025 Zorvyn CTF 操作台 contributors
Copyright (C) 2025 oritera / Cairn contributors

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU Affero General Public License as published
by the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.
```

安全提示：本工具仅用于合法授权的 CTF 比赛与安全学习场景。
