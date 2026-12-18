import asyncio

import pytest

from copilot import agent, data as store, sqltool, tools
from .test_agent import call, prompts, say, script
from .test_copilot import load, tables


def workspace(monkeypatch, user="me", db=None):
    load(monkeypatch, db or tables())            # installs the fake database
    return asyncio.run(store.load_workspace(user, "token"))


def test_workspace_sees_all_of_the_users_projects(monkeypatch):
    ws = workspace(monkeypatch)
    assert ws["workspace"] and {p["name"] for p in ws["projects"]} == {"Alpha", "Beta"}
    assert {e["project_name"] for e in ws["experiments"]} == {"Alpha", "Beta"}
    assert all(v["project_name"] for v in ws["versions"])


def test_other_users_workspace_is_empty(monkeypatch):
    ws = workspace(monkeypatch, user="stranger")
    assert ws["projects"] == [] and ws["experiments"] == []
    assert tools.project_overview(ws)["ok"] is False


def test_overview_ranks_projects_and_labels_proxies(monkeypatch):
    out = tools.project_overview(workspace(monkeypatch))
    assert out["ranked_by_best_accuracy"] == ["Beta", "Alpha"]          # 97 vs 94
    assert out["ranked_by_activity"][0] == "Alpha"                      # far more runs and notes
    alpha = next(r for r in out["projects"] if r["project"] == "Alpha")
    assert alpha["best_experiment"] == "Experiment 25" and alpha["experiments"] == 4
    assert "proxy" in out["warnings"][0]


def test_project_argument_focuses_any_tool(monkeypatch):
    ws = workspace(monkeypatch)
    assert tools.best_experiment(ws)["best"][0]["name"] == "Experiment 40"          # across everything
    for name, expected in (("alph", "Experiment 25"), ("Beta", "Experiment 40")):
        result = agent.run_tool(ws, "best_experiment", {"project": name})
        assert result["best"][0]["name"] == expected
    assert "No project matches" in agent.run_tool(ws, "best_experiment", {"project": "zzz"})["message"]
    assert agent.run_tool(ws, "best_experiment", {"project": None})["ok"]            # null = no focus


def test_lineage_works_when_a_project_is_chosen(monkeypatch):
    ws = workspace(monkeypatch)
    assert len(agent.run_tool(ws, "trace_lineage", {"experiment": "25", "project": "Alpha"})["steps"]) == 3


def test_sql_can_group_by_project(monkeypatch):
    out = sqltool.query_database(workspace(monkeypatch),
                                 "select project, count(*), max(accuracy) from experiments group by project order by 1")
    assert out["rows"] == [["Alpha", 4, 94.0], ["Beta", 1, 97.0]]
    assert sqltool.query_database(workspace(monkeypatch), "select name from projects order by 1")["rows"] == [["Alpha"], ["Beta"]]


def test_single_project_mode_is_unchanged(monkeypatch):
    one = load(monkeypatch, tables())
    assert not one["workspace"] and tools.best_experiment(one)["best"][0]["name"] == "Experiment 25"


def test_agent_gets_scope_note_only_in_workspace_mode(monkeypatch):
    script(monkeypatch, call("project_overview"), say("Beta is best."))
    asyncio.run(agent.ask(workspace(monkeypatch), "which project is best?"))
    assert "ALL of the user's projects" in prompts[0]
    script(monkeypatch, say("x"))
    asyncio.run(agent.ask(load(monkeypatch, tables()), "hi"))
    assert "ALL of the user's projects" not in prompts[0]


def test_project_param_is_offered_but_not_required():
    best = next(d for d in agent.DECLARATIONS if d["name"] == "best_experiment")
    assert best["parameters"]["properties"]["project"]["type"] == ["string", "null"]
    assert "project" not in best["parameters"]["required"]
    assert "project" not in next(d for d in agent.DECLARATIONS if d["name"] == "project_overview").get("parameters", {}).get("properties", {})
