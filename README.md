# Zorvyn CTF Workbench (`v1.0.0`)

**Zorvyn** 是一套面向 CTF 实战的 **AI 多智能体攻坚操作台**：以事实图（Fact Graph）驱动多模型协同推理与探索，结合隔离的 Docker 做题容器、平台自动同步、赛后 WP/复盘包导出与实时算力可观测性，打造开箱即用的现代 CTF 工作流。

---

## 演示视频

https://github.com/user-attachments/assets/1048c9b9-f6dd-4427-bfc2-2d7798cf1d1c

---

## 核心特性

- **双主题黑宝石 UI**：暗色「黑曜石 / Obsidian Gem」× 亮色「白玉瓷 / Frost Quartz」双主题，支持赛事归档、全称封面卡片、全局快捷键面板（`Ctrl+K`）。
- **多智能体协同调度**：支持 Claude Code / Codex / Pi 等多算力节点，按赛道（Web / Pwn / Crypto / Reverse / Misc）智能路由与并发攻坚。
- **隔离做题容器（`zorvyn-kali:v1`）**：内置全赛道 CTF 工具链，支持单容器 **CPU 核数 / 内存 / 进程数** 三重资源上限保护与一键清理。
- **平台联动与赛后复盘**：支持 CTFd / GZCTF 题目同步与 Flag 回传，一键导出 Word 版 WP 合集与含附件的 ZIP 复盘包。
- **可观测性与数据安全**：仪表盘实时展示各赛道解题率、算力节点有效率与平均耗时；后端每日自动执行在线 SQLite 快照备份（滚动保留最近 7 份）。

---

## 系统架构

```text
Browser (Next.js 15 :3000)
   │  /api/zorvyn/* + SSE
   ▼
Zorvyn Server (FastAPI :8000) ◄───► SQLite (zorvyn.db + daily backups/)
   ▲
   │  REST / Heartbeat
   ▼
Zorvyn Dispatcher ──► Docker Containers (zorvyn-kali:v1, CPU/RAM/PID limits)
```

---

## 5 分钟快速启动（Windows）

1. 确保已安装 **Docker Desktop**、**Node.js 20+** 与 **Python 3.12+**。
2. 双击根目录下的 **`start_zorvyn.bat`**，脚本将自动：
   - 检测并等待 Docker Desktop 就绪
   - 启动 Zorvyn 后端（`http://127.0.0.1:8000`）
   - 启动 Zorvyn 调度器（`zorvyn dispatch`）
   - 启动前端工作台（`http://localhost:3000`）并自动打开浏览器
3. 需要关闭时，双击 **`stop_zorvyn.bat`** 即可一键优雅停服。

---

## 开发与测试

```bash
# 后端测试
cd zorvyn && .\.venv\Scripts\python.exe -m pytest tests/ -q

# 前端测试与构建
cd web && npm test && npm run build
```
