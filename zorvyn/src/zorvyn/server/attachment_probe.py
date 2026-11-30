"""大附件预跑：binwalk 签名快扫（+ 可选提取），结果以 system hint 进黑板。

为什么存在（2026-11-07 鲲鹏杯 dir8888rid 教训）：9GB 固件附件，agent 的
bootstrap 花 958 秒自己跑 binwalk——这 16 分钟是纯机械等待，且挤占了比赛
窗口。建题/上传时预跑一次，签名摘要直接躺进黑板，agent 上来就知道固件
结构。

实现约束：
- server 跑在 Windows 宿主机，没有 binwalk；但 dispatcher 全靠 Docker，
  Docker Desktop 必在。用一次性容器跑预跑（复用 dispatcher 镜像），
  绝不污染宿主机。
- daemon 线程 + 全异常兜底：上传路径（HTTP 请求线程）绝不能被预跑拖住
  或打挂。docker 不可用时静默跳过，效果退化为「没有预跑」。
- 幂等：marker 文件（<附件名>.probe）防止同一附件重复预跑。
- 提取产物写进附件目录 → 现有容器 RO 挂载自动可见，无需新挂载。
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

LOG = logging.getLogger("zorvyn.server.attachment_probe")

# 超过该字节数才预跑（100MB）。小文件 agent 自己看比预跑调度还快。
PREPROBE_THRESHOLD = 100 * 1024 * 1024

# Phase 2（binwalk -Me 提取）的触发签名：固件类打包格式才有「提取成目录
# 再递归分析」的价值；gzip/zip 等通用压缩 agent 自己解更快。
_EXTRACT_SIGNATURES = ("SquashFS", "CramFS", "JFFS2", "cpio", "U-Boot", "uImage")

# 镜像与挂载点（与 dispatcher 侧约定一致）。
# 镜像不硬编码 tag：预跑容器需要 binwalk，dispatcher 现役 worker 镜像一定有
# （zorvyn-kali:v1 实测有，上游 ghcr 镜像也有）——从 app_config 读同一个 image，
# 镜像升级只改配置中心不改代码。读不到时退回最近的已知可用 tag。
IMAGE_FALLBACK = "zorvyn-kali:v1"
_MOUNT_INNER = "/data"

# 签名摘要最多保留的行数（hint 是给 LLM 读的，9GB 固件可能命中几百个签名）。
_REPORT_MAX_LINES = 40


def schedule_probe(project_id: str, path: Path, size: int, hint_writer) -> None:
    """附件超过阈值时起 daemon 线程预跑；否则无事发生。

    hint_writer(project_id: str, content: str) -> None 由调用方注入
    （写 hints 表 + hint.created 事件），本模块不直接碰 DB——线程里拿
    连接的时机由 writer 决定，避免与上传事务竞争写锁。
    """
    if size < PREPROBE_THRESHOLD:
        return
    if not path.is_file():
        LOG.info("probe skipped, attachment missing project=%s file=%s", project_id, path.name)
        return
    marker = path.parent / f"{path.name}.probe"
    if marker.exists():
        return
    try:
        marker.touch()
    except OSError as exc:
        LOG.warning("probe marker unavailable project=%s file=%s error=%s", project_id, path.name, exc)
        return
    thread = threading.Thread(
        target=_probe,
        daemon=True,
        name=f"probe-{project_id}",
        args=(project_id, path, hint_writer),
    )
    thread.start()
    LOG.info("probe scheduled project=%s file=%s size=%d", project_id, path.name, size)


def _resolve_image() -> str:
    """预跑镜像 = dispatcher 现役 worker 镜像（app_config.container_json.image）。

    server 与 dispatcher 共库；读不到/解析失败时退回 IMAGE_FALLBACK——
    总比因一次配置读取失败而放弃预跑好。
    """
    try:
        from zorvyn.server.db import get_conn

        with get_conn() as conn:
            row = conn.execute("SELECT container_json FROM app_config WHERE id = 1").fetchone()
        if row is not None and row["container_json"]:
            import json

            image = json.loads(row["container_json"]).get("image")
            if image:
                return str(image)
    except Exception:  # noqa: BLE001 — 预跑绝不影响上传路径
        pass
    return IMAGE_FALLBACK


def _probe(project_id: str, path: Path, hint_writer) -> None:
    marker = path.parent / f"{path.name}.probe"
    image = _resolve_image()
    try:
        report = _binwalk_scan(path, image)
    except Exception:
        LOG.warning("probe scan failed project=%s file=%s", project_id, path.name, exc_info=True)
        # 扫描失败（Docker 没起/镜像缺失）时清掉 marker：下次重传同一附件
        # 还能再试——失败是环境问题，不该永久禁用预跑。
        try:
            marker.unlink(missing_ok=True)
        except OSError:
            pass
        return
    lines = [line for line in report.splitlines() if line.strip()]
    summary = "\n".join(lines[:_REPORT_MAX_LINES])
    if len(lines) > _REPORT_MAX_LINES:
        summary += f"\n...（共 {len(lines)} 条签名，仅显示前 {_REPORT_MAX_LINES} 条）"
    needs_extract = any(sig in report for sig in _EXTRACT_SIGNATURES)
    extract_note = ""
    if needs_extract:
        try:
            _binwalk_extract_detached(path, image)
            extract_note = (
                f"\n命中固件打包格式，已后台 binwalk -Me 提取，产物将出现在 "
                f"{path.name}.extracted/（提取完成前该目录可能尚不存在）。"
            )
        except Exception:
            LOG.warning("probe extract failed project=%s file=%s", project_id, path.name, exc_info=True)
            extract_note = "\n命中固件打包格式，自动提取失败——请自行 binwalk -Me。"
    try:
        hint_writer(
            project_id,
            (
                f"[system] 大附件预跑（binwalk 签名扫描）完成：{path.name}"
                f"（{size_label(path.stat().st_size) if path.is_file() else '未知大小'}）。"
                f"签名摘要：\n{summary or '（未命中任何已知签名）'}{extract_note}"
            ),
        )
    except Exception:  # noqa: BLE001 — 扫描期间删题可能触发外键约束错误，静默忽略
        LOG.warning("probe hint write failed project=%s file=%s", project_id, path.name, exc_info=True)
        return
    LOG.info("probe done project=%s file=%s extract=%s", project_id, path.name, needs_extract)


def _binwalk_scan(path: Path, image: str) -> str:
    import docker

    client = docker.from_env()
    try:
        mounts = {str(path.parent): {"bind": _MOUNT_INNER, "mode": "ro"}}
        output = client.containers.run(
            image,
            ["timeout", "-k", "5s", "120s", "binwalk", f"{_MOUNT_INNER}/{path.name}"],
            volumes=mounts,
            mem_limit="1g",
            pids_limit=128,
            remove=True,
        )
        return output.decode("utf-8", "replace") if isinstance(output, bytes) else str(output)
    finally:
        client.close()


def _binwalk_extract_detached(path: Path, image: str) -> None:
    import docker

    client = docker.from_env()
    try:
        mounts = {str(path.parent): {"bind": _MOUNT_INNER, "mode": "rw"}}
        client.containers.run(
            image,
            [
                "timeout",
                "-k",
                "10s",
                "300s",
                "binwalk",
                "-Me",
                "--directory",
                _MOUNT_INNER,
                f"{_MOUNT_INNER}/{path.name}",
            ],
            volumes=mounts,
            mem_limit="1g",
            pids_limit=128,
            remove=True,
            detach=True,
        )
    finally:
        client.close()


def size_label(size: int) -> str:
    if size >= 1024 * 1024 * 1024:
        return f"{size / 1024 / 1024 / 1024:.1f}GB"
    return f"{size / 1024 / 1024:.0f}MB"
