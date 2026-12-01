import subprocess
from pathlib import Path

from starlette.testclient import TestClient

from tinyfactory.agent import stub_runner
from tinyfactory.config import Config, Project
from tinyfactory.dashboard import create_app
from tinyfactory.factory import Factory
from memory_provider import MemoryProvider
from tinyfactory.router import route


def git(cwd, *a):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, check=True, capture_output=True)


def make_repo(root: Path, name: str, desc: str = "") -> Project:
    p = root / name
    p.mkdir()
    git(p, "init", "-q")
    (p / "a.txt").write_text("hi\n")
    git(p, "add", "-A")
    git(p, "commit", "-qm", "init")
    return Project(name=name, path=p, description=desc)


def setup(tmp_path, *names, labels=("ai-implement",)):
    projects = [make_repo(tmp_path, n, f"{n} project") for n in names]
    cfg = Config(tmp_path, projects, db_path=tmp_path / "f.db")
    prov = MemoryProvider()
    key = prov.create("s", "d", list(labels))
    return cfg, prov, key


def writer(prompt, opts):
    (Path(opts["workspace"]) / "new.txt").write_text("feature\n")
    return "added new.txt"


def test_label_routing(tmp_path):
    cfg, prov, key = setup(tmp_path, "api", "web", labels=["project:web"])
    assert route(prov.get_issue(key), cfg, lambda *_: 1 / 0).project.name == "web"


def test_llm_threshold(tmp_path):
    cfg, prov, key = setup(tmp_path, "api", "web")
    i = prov.get_issue(key)
    assert route(i, cfg, lambda p, o: 'ok {"project":"api","confidence":0.95,"reasoning":"x"}').ok
    assert not route(i, cfg, lambda p, o: '{"project":"api","confidence":0.4,"reasoning":"x"}').ok
    assert not route(i, cfg, lambda p, o: "no idea").ok


def test_triage_does_not_implement(tmp_path):
    cfg, prov, key = setup(tmp_path, "api", "web")
    f = Factory(cfg, prov, lambda p, o: '{"project":null,"confidence":0.1}')
    assert f.process(prov.get_issue(key)) == "triage"
    assert "ai-needs-triage" in prov.get_issue(key).labels
    assert "ai-implement" not in prov.get_issue(key).labels
    assert f.store.status(key) == "triage"


def test_end_to_end_poll(tmp_path):
    cfg, prov, key = setup(tmp_path, "api")
    f = Factory(cfg, prov, writer)
    assert f.poll_once() == [key]
    assert f.poll_once() == []  # label flow prevents reprocessing
    assert prov.attachments(key) == [f"{key}-report.md", f"{key}.diff"]
    assert "ai-done" in prov.get_issue(key).labels
    t = f.store.get(key)
    assert t["status"] == "done" and "new.txt" in t["diff"]
    assert [e["kind"] for e in f.store.events(key)][-1] == "done"


def test_no_changes_fails(tmp_path):
    cfg, prov, key = setup(tmp_path, "api")
    f = Factory(cfg, prov, lambda p, o: "nothing")
    assert f.process(prov.get_issue(key)) == "failed"
    assert "ai-failed" in prov.get_issue(key).labels


def test_recovery_after_restart(tmp_path):
    cfg, prov, key = setup(tmp_path, "api")

    class Crash(BaseException):
        pass

    def crash(p, o):
        raise Crash()

    f1 = Factory(cfg, prov, crash)
    try:
        f1.process(prov.get_issue(key))
    except Crash:
        pass
    assert f1.store.status(key) == "running"  # interrupted mid-flight
    prompts = []

    def resumed_writer(p, o):
        prompts.append(p)
        return writer(p, o)

    wt = cfg.worktree_dir / "api" / key
    (wt / "half.txt").write_text("partial\n")  # work left by the interrupted run
    f2 = Factory(cfg, prov, resumed_writer)  # "restart": new objects, same db files
    assert f2.recover() == [key]
    assert f2.store.status(key) == "done"
    assert "RESUMING" in prompts[0] and "half.txt" in prompts[0] and "ORIGINAL TASK" in prompts[0]
    assert "Implement the following" in prompts[0]
    assert any(e["kind"] == "recovered" for e in f2.store.events(key))


def test_stub_agent_and_dashboard(tmp_path):
    cfg, prov, key = setup(tmp_path, "calc")
    f = Factory(cfg, prov, stub_runner(0))
    f.poll_once()
    c = TestClient(create_app(cfg, f.store))
    rows = c.get("/api/tasks").json()["tasks"]
    assert rows[0]["key"] == key and rows[0]["status"] == "done"
    d = c.get(f"/api/tasks/{key}").json()
    assert d["events"] and "CHANGELOG.md" in d["task"]["diff"]
    assert prov.comments(key) and c.get("/api/tasks/NOPE-1").status_code == 404
    assert c.get("/").status_code == 200 and b"New fake" not in c.get("/").content


def test_workspace_context_reaches_worktree_agent(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HARNESS_SKILLS_DIR", str(tmp_path / "nope"))
    cfg, prov, key = setup(tmp_path, "api")
    (tmp_path / "AGENTS.md").write_text("Always use tabs.")
    ws_skills = tmp_path / ".agents" / "skills"
    ws_skills.mkdir(parents=True)
    seen = {}

    def spy(p, o):
        seen.update(prompt=p, opts=o)
        return writer(p, o)

    Factory(cfg, prov, spy).process(prov.get_issue(key))
    assert "Always use tabs." in seen["prompt"]
    assert seen["opts"]["skill_dirs"] == [str(ws_skills)]  # only existing roots
    assert seen["opts"]["workspace"].endswith(f"api/{key}")

    cfg.inherit_workspace_context = False
    k2 = prov.create("t", "d", ["ai-implement"])
    Factory(cfg, prov, spy).process(prov.get_issue(k2))
    assert "Always use tabs." not in seen["prompt"] and "skill_dirs" not in seen["opts"]
