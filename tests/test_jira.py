import httpx
import pytest

from tinyfactory import config
from tinyfactory.config import Labels
from tinyfactory.jira import Jira


def jira(handler, **kw):
    c = httpx.Client(base_url="https://x.atlassian.net", transport=httpx.MockTransport(handler))
    return Jira("https://x.atlassian.net", "tok", "me@x.com", client=c, labels=Labels(trigger="build-it"), **kw)


def issue(n):
    return {"key": f"DIA-{n}", "fields": {"summary": "s", "description": None, "labels": ["build-it"],
            "components": [{"name": "Web"}], "project": {"key": "DIA"}, "status": {"name": "To Do"}}}


def test_jql_uses_project_and_configured_trigger():
    q = jira(None, projects=["DIA"], jql_extra="component = Web").jql()
    assert q.startswith('project in ("DIA") AND labels = "build-it" AND labels not in (')
    assert '"ai-done"' in q and "(component = Web)" in q and q.endswith("ORDER BY created ASC")


def test_poll_search_and_fallback():
    seen = []

    def h(req):
        seen.append(req.url.path)
        if req.url.path.endswith("/search/jql"):
            return httpx.Response(404)
        return httpx.Response(200, json={"issues": [issue(7)]})

    got = jira(h, projects=["DIA"]).poll(5)
    assert [i.key for i in got] == ["DIA-7"] and got[0].components == ["Web"] and got[0].project_key == "DIA"
    assert seen == ["/rest/api/2/search/jql", "/rest/api/2/search"]


def test_poll_board_sorted_and_no_order_by():
    def h(req):
        assert req.url.path == "/rest/agile/1.0/board/42/issue"
        assert "ORDER BY" not in req.url.params["jql"]
        return httpx.Response(200, json={"issues": [issue(10), issue(9)]})

    assert [i.key for i in jira(h, projects=["DIA"], board_id=42).poll(5)] == ["DIA-9", "DIA-10"]


def test_label_and_comment_writes():
    calls = []

    def h(req):
        calls.append((req.method, req.url.path, req.content))
        return httpx.Response(200, json={})

    j = jira(h)
    j.update_labels("DIA-1", add=["a"], remove=["b"])
    assert calls[0][:2] == ("PUT", "/rest/api/2/issue/DIA-1") and b'"add":"a"' in calls[0][2].replace(b" ", b"")


def test_config_jira_section_and_label_validation(tmp_path):
    f = tmp_path / "factory.toml"
    f.write_text('[jira]\nurl="https://x.atlassian.net/"\nemail="a@b.c"\nproject="DIA"\nboard_id=12\n[labels]\ntrigger="build-it"\n')
    c = config.load(f)
    assert c.jira_projects == ["DIA"] and c.jira_board_id == 12 and c.labels.trigger == "build-it"
    assert c.jira_url == "https://x.atlassian.net"
    f.write_text('[jira]\nurl="u"\n[labels]\ntrigger="needs ai"\n')
    with pytest.raises(ValueError):
        config.load(f)
    f.write_text('[jira]\nurl="https://x.atlassian.net"\nemail="a@b.c"\n')  # no trigger: required
    with pytest.raises(ValueError, match="trigger is required"):
        config.load(f)
    f.write_text('[jira]\nurl="https://x.atlassian.net"\n[labels]\ntrigger="t"\n')  # Cloud needs email
    with pytest.raises(ValueError, match="email is required"):
        config.load(f)


def test_cli_projects_smoke(tmp_path, capsys):
    from tinyfactory.cli import main

    (tmp_path / "api").mkdir()
    (tmp_path / "api" / ".git").mkdir()
    f = tmp_path / "factory.toml"
    f.write_text('[jira]\nurl="https://x"\nproject="DIA"\n[labels]\ntrigger="t"\n')
    assert main(["-c", str(f), "projects"]) == 0
    assert capsys.readouterr().out.startswith("api\t")
