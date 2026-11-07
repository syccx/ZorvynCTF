"""大附件预跑（attachment_probe）：阈值判定、幂等、命令正确性、异常兜底。"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from cairn.server import attachment_probe


@pytest.fixture
def big_file(tmp_path: Path) -> Path:
    path = tmp_path / "firmware.bin"
    path.write_bytes(b"0" * 1024)  # 内容无所谓，size 由参数传入
    return path


def test_schedule_probe_skips_small_files(big_file: Path, monkeypatch) -> None:
    started = []
    monkeypatch.setattr("threading.Thread", lambda *a, **k: started.append(a) or SimpleNamespace(start=lambda: None))
    calls: list[tuple[str, str]] = []
    attachment_probe.schedule_probe("proj_001", big_file, 1024, lambda pid, text: calls.append((pid, text)))
    assert started == []  # 小于阈值：不起线程
    assert big_file.parent.joinpath("firmware.bin.probe").exists() is False


def test_schedule_probe_marker_makes_idempotent(big_file: Path, monkeypatch) -> None:
    started = []
    monkeypatch.setattr(
        "threading.Thread",
        lambda *a, **k: started.append(k) or SimpleNamespace(start=lambda: None),
    )
    big_file.parent.joinpath("firmware.bin.probe").touch()  # 预置 marker
    attachment_probe.schedule_probe("proj_001", big_file, 200 * 1024 * 1024, lambda *a: None)
    assert started == []  # 已预跑过：不再起线程


def test_schedule_probe_starts_thread_and_writes_marker(big_file: Path, monkeypatch) -> None:
    big_file.write_bytes(b"x")
    started = []
    monkeypatch.setattr(
        "threading.Thread",
        lambda *a, **k: started.append(k) or SimpleNamespace(start=lambda: None),
    )
    attachment_probe.schedule_probe("proj_001", big_file, 200 * 1024 * 1024, lambda *a: None)
    assert len(started) == 1
    assert started[0]["name"] == "probe-proj_001"
    assert big_file.parent.joinpath("firmware.bin.probe").exists()  # marker 防重


def test_probe_writes_hint_with_signature_summary(big_file: Path, monkeypatch) -> None:
    scan_output = (
        "DECIMAL       HEX         DESCRIPTION\n"
        "0             0x0         uImage header, header size: 64 bytes\n"
        "64            0x40        SquashFS filesystem, big endian\n"
    ).encode()
    monkeypatch.setattr(attachment_probe, "_binwalk_scan", lambda path: scan_output.decode())
    detached = []
    monkeypatch.setattr(attachment_probe, "_binwalk_extract_detached", lambda path: detached.append(path))
    calls: list[tuple[str, str]] = []
    attachment_probe._probe("proj_001", big_file, lambda pid, text: calls.append((pid, text)))
    assert len(calls) == 1
    pid, text = calls[0]
    assert pid == "proj_001"
    assert "SquashFS" in text and "uImage" in text
    assert any("extracted/" in line for line in text.splitlines())  # 触发了后台提取说明
    assert len(detached) == 1


def test_probe_skips_extract_for_non_firmware_signatures(big_file: Path, monkeypatch) -> None:
    monkeypatch.setattr(attachment_probe, "_binwalk_scan", lambda path: "0  0x0  PNG image data")
    detached = []
    monkeypatch.setattr(attachment_probe, "_binwalk_extract_detached", lambda path: detached.append(path))
    calls: list[tuple[str, str]] = []
    attachment_probe._probe("proj_001", big_file, lambda pid, text: calls.append((pid, text)))
    text = calls[0][1]
    assert "PNG" in text
    assert "extracted/" not in text
    assert detached == []


def test_probe_never_raises_on_scan_failure(big_file: Path, monkeypatch) -> None:
    def boom(path):
        raise RuntimeError("docker not available")

    monkeypatch.setattr(attachment_probe, "_binwalk_scan", boom)
    calls: list[tuple[str, str]] = []
    attachment_probe._probe("proj_001", big_file, lambda pid, text: calls.append((pid, text)))  # 不应抛
    assert calls == []  # 扫描失败：不给 agent 注入半截信息


def test_probe_report_is_truncated(big_file: Path, monkeypatch) -> None:
    many = "\n".join(f"{i}  0x{i:x}  SquashFS node" for i in range(attachment_probe._REPORT_MAX_LINES + 50))
    monkeypatch.setattr(attachment_probe, "_binwalk_scan", lambda path: many)
    monkeypatch.setattr(attachment_probe, "_binwalk_extract_detached", lambda path: None)
    calls: list[tuple[str, str]] = []
    attachment_probe._probe("proj_001", big_file, lambda pid, text: calls.append((pid, text)))
    text = calls[0][1]
    assert f"共 {attachment_probe._REPORT_MAX_LINES + 50} 条签名" in text
    assert text.count("\n") < attachment_probe._REPORT_MAX_LINES + 5  # hint 不被撑爆


def test_size_label() -> None:
    assert attachment_probe.size_label(9 * 1024 * 1024 * 1024) == "9.0GB"
    assert attachment_probe.size_label(300 * 1024 * 1024) == "300MB"
