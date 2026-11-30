"""M6 分类智能路由：project.category 透传 + worker categories 技能标签 + 技法注入。"""
from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

from zorvyn.dispatcher.config import DispatchConfig
from zorvyn.dispatcher.prompting import render_prompt, techniques_section
from zorvyn.dispatcher.scheduler.worker_select import choose_worker
from zorvyn.server import db
from zorvyn.server.app import app

from conftest import make_config


# --------------------------------------------------------------------- fixtures

@pytest.fixture
def client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setattr(db, "_db_path", None)
    db.configure(tmp_path / "zorvyn.db")
    with TestClient(app) as test_client:
        yield test_client


def _create_competition(client: TestClient) -> str:
    response = client.post("/competitions", json={"name": "Category CTF", "notes": ""})
    assert response.status_code == 201
    return response.json()["id"]


def _create_challenge(client: TestClient, competition_id: str, category: str = "crypto") -> dict:
    response = client.post(
        "/challenges",
        json={
            "competition_id": competition_id,
            "title": f"Challenge {category}",
            "category": category,
            "difficulty": 3,
            "points": 200,
            "description": "do the thing",
            "env_url": "http://target:8000",
            "goal_text": "get the flag",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _mock_worker(name: str, **overrides) -> dict:
    payload = {
        "name": name,
        "type": "mock",
        "task_types": ["bootstrap", "reason", "explore"],
        "max_running": 2,
        "priority": 0,
        "env": {},
        "enabled": True,
    }
    payload.update(overrides)
    return payload


# --------------------------------------------------------------------- server 侧

def test_challenge_category_flows_to_project(client: TestClient) -> None:
    competition_id = _create_competition(client)
    challenge = _create_challenge(client, competition_id, category="crypto")

    assert challenge["project"]["category"] == "crypto"

    # /projects 列表（dispatcher 的取题入口）
    projects = client.get("/projects").json()
    assert projects[0]["category"] == "crypto"

    # /projects/{id} 详情（run_*_task 的技法注入来源）
    detail = client.get(f"/projects/{challenge['project_id']}").json()
    assert detail["project"]["category"] == "crypto"


def test_plain_project_has_null_category(client: TestClient) -> None:
    response = client.post(
        "/projects",
        json={"title": "generic", "origin": "start", "goal": "finish"},
    )
    assert response.status_code == 201
    projects = client.get("/projects").json()
    assert projects[0]["category"] is None


def test_category_update_syncs_to_project(client: TestClient) -> None:
    competition_id = _create_competition(client)
    challenge = _create_challenge(client, competition_id, category="web")

    updated = client.put(
        f"/challenges/{challenge['id']}", json={"category": "pwn"}
    )
    assert updated.status_code == 200
    projects = client.get("/projects").json()
    assert projects[0]["category"] == "pwn"


def test_worker_categories_crud_and_dispatch_payload(client: TestClient) -> None:
    created = client.post(
        "/config/workers",
        json=_mock_worker("crypto-master", categories=["crypto", "reverse"]),
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["categories"] == ["crypto", "reverse"]

    updated = client.put(
        f"/config/workers/{body['id']}",
        json=_mock_worker("crypto-master", categories=["web"]),
    )
    assert updated.status_code == 200
    assert updated.json()["categories"] == ["web"]

    # 万能 worker：不传 categories 默认 []
    general = client.post("/config/workers", json=_mock_worker("generalist"))
    assert general.status_code == 201
    assert general.json()["categories"] == []

    # /config/dispatch 必须带出 categories（extra="forbid" 校验不过会被 422）
    dispatch = client.get("/config/dispatch")
    assert dispatch.status_code == 200
    workers = {w["name"]: w for w in dispatch.json()["workers"]}
    assert workers["crypto-master"]["categories"] == ["web"]
    assert workers["generalist"]["categories"] == []

    # DispatchConfig 能原样构造（server 字段由 dispatcher 拉取后自注入，端点会剥离）
    payload = dispatch.json()
    payload["server"] = "http://dispatcher.invalid"
    config = DispatchConfig.model_validate(payload)
    by_name = {w.name: w for w in config.workers}
    assert by_name["crypto-master"].categories == ["web"]


def test_worker_rejects_unknown_category(client: TestClient) -> None:
    response = client.post(
        "/config/workers",
        json=_mock_worker("bad", categories=["stego"]),
    )
    assert response.status_code == 422
    assert "unknown categories" in response.text


# --------------------------------------------------------------------- worker 选择

def test_choose_worker_prefers_category_match() -> None:
    config = make_config()
    specialist = config.workers[0].model_copy(
        update={"name": "crypto-master", "categories": ["crypto"], "priority": 5}
    )
    generalist = config.workers[0].model_copy(
        update={"name": "generalist", "priority": 0}
    )
    off_specialist = config.workers[0].model_copy(
        update={"name": "web-master", "categories": ["web"], "priority": 0}
    )

    # 专项优先：即使 priority 更差、负载更高
    ordered = choose_worker(
        [generalist, off_specialist, specialist], {}, category="crypto"
    )
    assert ordered[0].name == "crypto-master"
    # 错配的专项排在万能之后（降级不排除）
    assert [w.name for w in ordered].index("generalist") < [w.name for w in ordered].index("web-master")

    # 无分类（纯 agent 项目）：categories 完全不影响排序，priority 生效
    ordered = choose_worker([specialist, generalist], {}, category=None)
    assert ordered[0].name == "generalist"  # priority 0 < 5

    # 万能 worker（categories=[]）对任何分类都是 0 亲和
    ordered = choose_worker([off_specialist, generalist], {}, category="pwn")
    assert ordered[0].name == "generalist"


# --------------------------------------------------------------------- 技法注入

def test_techniques_section_renders_from_packaged_file() -> None:
    section = techniques_section("web")
    # 随 M6 打包的 web 技法文件存在
    assert "Category Techniques" in section
    # 无分类 / 未知分类 → 整段消失（模板里无痕）
    assert techniques_section(None) == ""
    assert techniques_section("nonexistent-cat") == ""
    assert "CTF 证据与结题纪律" in techniques_section("other")
    assert "APNG/透明图中的结构化数据" in techniques_section("misc")
    assert "glibc 2.34+" in techniques_section("pwn")
    assert "真实 route" in techniques_section("reverse")


def test_render_prompt_strips_empty_section() -> None:
    template = "# Context\n```\n{techniques_section}\n```\nbody"
    assert "{techniques_section}" not in render_prompt(template, {"techniques_section": ""})
    assert "TECH" in render_prompt(template, {"techniques_section": "TECH"})


def test_prompts_declare_techniques_placeholder() -> None:
    """default 组五个模板都带 {techniques_section} 占位，无分类时渲染为空尾巴。"""
    from importlib import resources

    prompts = resources.files("zorvyn.dispatcher.prompts").joinpath("default")
    for name in (
        "bootstrap.md",
        "bootstrap_conclude.md",
        "reason.md",
        "explore.md",
        "explore_conclude.md",
    ):
        content = prompts.joinpath(name).read_text(encoding="utf-8")
        assert "{techniques_section}" in content, f"{name} missing placeholder"
        rendered = render_prompt(content, {"techniques_section": ""})
        assert "{techniques_section}" not in rendered


# --------------------------------------------------------------------- 端到端

def test_end_to_end_category_dispatch_payload(client: TestClient) -> None:
    """建题 → 配置带分类的 worker → /config/dispatch 一起校验通过。"""
    competition_id = _create_competition(client)
    _create_challenge(client, competition_id, category="crypto")
    client.post("/config/workers", json=_mock_worker("crypto-master", categories=["crypto"]))

    projects = client.get("/projects").json()
    assert projects[0]["category"] == "crypto"

    dispatch = client.get("/config/dispatch")
    assert dispatch.status_code == 200
    payload = dispatch.json()
    payload["server"] = "http://dispatcher.invalid"
    config = DispatchConfig.model_validate(payload)
    assert config.workers[0].categories == ["crypto"]
