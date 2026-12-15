"""CTFd / GZCTF 平台客户端：flag 回传（导入逻辑在 routers.importer）。"""

from __future__ import annotations

import base64

import requests

_TIMEOUT = (10, 30)


def _headers(platform: str, token: str) -> dict[str, str]:
    headers = {"Accept": "application/json"}
    if token:
        # 与 importer 保持一致：CTFd 用 Token 头，GZCTF 用个人令牌 Bearer 头。
        if platform == "gzctf":
            headers["Authorization"] = f"Bearer {token}"
        else:
            headers["Authorization"] = f"Token {token}"
    return headers


def test_connection(platform: str, base_url: str, token: str) -> dict:
    """验证平台可达 + token 有效，返回 {ok, detail, auth_mode?, challenge_count?}。

    GZCTF 各版本令牌形态不一（个人令牌原串 / base64(user:pass) 的 Basic），
    依次探测并报告哪一种认证被接受；CTFd 只有一种 Token 头。
    """
    if platform == "ctfplus":
        from zorvyn.server import ctfplus

        return ctfplus.test_connection(base_url, token)
    if not base_url:
        return {"ok": False, "detail": "缺少平台地址"}
    attempts: list[tuple[str, dict[str, str]]]
    if platform == "gzctf":
        attempts = [
            ("bearer", _headers("gzctf", token)),
            ("basic", {"Accept": "application/json", "Authorization": "Basic " + base64.b64encode(token.encode()).decode()}),
        ]
        if not token:
            attempts = [("bearer", {"Accept": "application/json"})]
    else:
        attempts = [("token", _headers("ctfd", token))]

    last_detail = ""
    for mode, headers in attempts:
        try:
            resp = requests.get(f"{base_url}/api/v1/challenges", headers=headers, timeout=(8, 15))
        except requests.RequestException as exc:
            return {"ok": False, "detail": f"平台不可达：{exc}"}
        if resp.ok:
            count = 0
            try:
                payload = resp.json()
                data = payload.get("data") if isinstance(payload, dict) else None
                if isinstance(data, dict):
                    data = data.get("results") or []
                count = len(data) if isinstance(data, list) else 0
            except ValueError:
                pass
            suffix = f"，可见 {count} 道题" if count else ""
            return {"ok": True, "detail": f"连接成功（{mode} 认证{suffix}）", "auth_mode": mode, "challenge_count": count}
        last_detail = f"HTTP {resp.status_code}: {resp.text[:160]}"
    return {"ok": False, "detail": f"token 被拒绝（{last_detail}）"}


def _plain(resp: requests.Response, action: str) -> str:
    return f"{action} -> HTTP {resp.status_code}: {resp.text[:200]}"


def submit_flag(
    platform: str, base_url: str, token: str, remote_id: str, flag: str
) -> dict:
    """提交 flag 到远端平台，返回 {ok, status, detail}。

    CTFd 走 /challenges/attempt 能拿到 correct/incorrect；GZCTF 提交接口
    只有 2xx（接受）/4xx（拒绝，正文带原因）两种结果。失败抛 RuntimeError。
    """
    if platform == "ctfplus":
        from zorvyn.server import ctfplus

        return ctfplus.submit_flag(base_url, token, remote_id, flag)
    headers = _headers(platform, token)
    try:
        if platform == "ctfd":
            resp = requests.post(
                f"{base_url}/api/v1/challenges/attempt",
                headers=headers,
                json={"challenge_id": int(remote_id), "submission": flag},
                timeout=_TIMEOUT,
            )
            if not resp.ok:
                raise RuntimeError(_plain(resp, "CTFd 提交失败"))
            data = resp.json().get("data") or {}
            status = str(data.get("status") or "unknown")
            return {
                "ok": status == "correct",
                "status": status,
                "detail": str(data.get("message") or ""),
            }
        resp = requests.post(
            f"{base_url}/api/v1/challenges/{remote_id}/flags",
            headers=headers,
            json={"flag": flag},
            timeout=_TIMEOUT,
        )
        if not resp.ok:
            raise RuntimeError(_plain(resp, "GZCTF 提交失败"))
        return {"ok": True, "status": "correct", "detail": ""}
    except requests.RequestException as exc:
        raise RuntimeError(f"平台不可达：{exc}") from exc
