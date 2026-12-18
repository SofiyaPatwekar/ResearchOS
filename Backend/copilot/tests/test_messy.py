"""Records as they may really look while the project is still being built: gaps, odd types,
broken links. Nothing here may crash; missing facts must be reported, not invented."""
import asyncio

import pytest

from copilot import agent, rag, sqltool, tools
from .test_copilot import P1, edge, exp, load, node, tables

TOOL_CALLS = [
    ("list_experiments", {}), ("best_experiment", {}), ("best_experiment", {"task_type": "classification"}),
    ("find_experiments", {"learning_rate": 0.01, "epochs": 50, "dataset_version": "v3", "model": "x"}),
    ("compare_experiments", {"first": "1", "second": "2"}), ("compare_experiments", {"first": "Messy", "second": "3"}),
    ("compare_versions", {"first": "v1", "second": "v2"}), ("trace_lineage", {"experiment": "1"}),
    ("trace_lineage", {"experiment": "Messy"}), ("search_notes", {"query": "anything"}),
    ("query_database", {"sql": "select * from experiments"}),
    ("query_database", {"sql": "select avg(accuracy), model from experiments group by model"}),
]


def messy():
    db = tables()
    odd = dict(id="x", user_id="me", project_id=P1, dataset_id=None, status=None, model=None)
    db["experiments"] += [
        {**odd, "id": "e1", "name": "Experiment 1", "accuracy": None, "hyperparams": None,
         "metrics_history": None, "epochs": None, "learning_rate": None},
        {**odd, "id": "e2", "name": "Experiment 2", "accuracy": "N/A", "hyperparams": "not a list",
         "epochs": "fifty", "learning_rate": "0.01", "dataset_version": None},
        {**odd, "id": "e3", "name": "Experiment 3", "accuracy": "91.5", "hyperparams": ["oops", 3, None],
         "dataset_version": "V9", "status": "failed"},
        {**odd, "id": "e4", "name": None, "accuracy": 0.9, "hyperparams": [{"name": None, "value": 1}, {}]},
        {**odd, "id": "e5", "name": "Messy", "accuracy": 70}, {**odd, "id": "e6", "name": "Messy", "accuracy": 71},
        {**odd, "id": "e7", "name": "Ünïcode 实验 🚀", "accuracy": 60, "hyperparams": {"a": {"b": 1}}},
    ]
    db["dataset_versions"] += [
        {"dataset_id": None, "version": None, "note": None, "rows_count": "many"},
        {"dataset_id": "d1", "version": "v1", "note": 123, "rows_count": None},
        {"dataset_id": "d1", "version": "v1", "note": "duplicate version row"}]
    db["tracking_sessions"] += [
        {"user_id": "me", "project_id": P1, "experiment_id": None, "logs": None},
        {"user_id": "me", "project_id": P1, "experiment_id": "gone", "logs": "plain text log"},
        {"user_id": "me", "project_id": P1, "experiment_id": "e1", "logs": [["nested"], 5, None, {"x": 1}]},
        {"user_id": "me", "project_id": P1, "experiment_id": "e2", "logs": {"message": "x" * 5000}}]
    db["lineage_nodes"] += [
        {"user_id": "me", "node_id": "n-none", "label": None, "metadata": None},
        {"user_id": "me", "node_id": "e1-node", "label": "Experiment 1", "metadata": {"project_id": P1}}]
    db["lineage_edges"] += [edge("e1-node", "e1-node", "self loop"), edge("ghost", "e1-node", None),
                            edge("n-none", "e1-node", "from nowhere"), edge("e1-node", "n-none", "cycle")]
    return db


@pytest.fixture
def project(monkeypatch):
    monkeypatch.setattr(rag, "_embedder", False)
    return load(monkeypatch, messy())


@pytest.mark.parametrize("name,args", TOOL_CALLS)
def test_no_tool_crashes_on_messy_records(project, name, args):
    result = agent.run_tool(project, name, args)
    assert isinstance(result, dict) and "ok" in result
    assert "Wrong arguments" not in str(result.get("message", ""))      # that message hides a crash


def test_missing_values_stay_missing(project):
    rows = {r["name"]: r for r in tools.list_experiments(project)["experiments"]}
    assert rows["Experiment 1"]["accuracy"] is None and rows["Experiment 2"]["accuracy"] is None
    assert rows["Experiment 1"]["learning_rate"] is None


def test_ambiguous_name_is_refused_not_guessed(project):
    result = tools.compare_experiments(project, "Messy", "25")
    assert not result["ok"] and "2 experiments" in result["message"]


def test_best_skips_failed_and_unscored_runs(project):
    best = tools.best_experiment(project)
    assert best["ok"] and best["best"][0]["name"] == "Experiment 25"      # 91.5 (failed) is ignored
    assert any("no accuracy" in w for w in best["warnings"])


def test_mixed_accuracy_scales_are_flagged(project):
    assert any("scale" in w for w in tools.best_experiment(project)["warnings"])


def test_lineage_survives_loops_and_broken_links(project):
    result = tools.trace_lineage(project, "Experiment 1")
    assert result["ok"] and any("ghost" in w for w in result["warnings"])


def test_empty_project_everywhere(monkeypatch):
    monkeypatch.setattr(rag, "_embedder", False)
    db = tables()
    for key in ("datasets", "dataset_versions", "experiments", "tracking_sessions", "lineage_nodes", "lineage_edges"):
        db[key] = []
    empty = load(monkeypatch, db)
    for name, args in TOOL_CALLS:
        result = agent.run_tool(empty, name, args)
        assert isinstance(result, dict) and "Wrong arguments" not in str(result.get("message", ""))


def test_huge_log_is_cut_down(project):
    assert all(len(d["text"]) <= rag.MAX_CHARS for d in rag.documents(project))


def test_model_receives_json_for_odd_values(monkeypatch, project):
    from .test_agent import call, say, script
    script(monkeypatch, call("list_experiments"), say("ok"))
    assert asyncio.run(agent.ask(project, "list")) ["ok"]
