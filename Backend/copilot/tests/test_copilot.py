"""Run from the Backend folder:  python -m pytest copilot/tests -v
Uses a fake copy of the demo data, so no database or internet is needed.
"""
import asyncio

import pytest

from copilot import data as store, tools

P1, P2 = "p1", "p2"


def exp(n, project, version, acc, model="Neural Network (MLP)", epochs=50, lr=0.01, ds="d1", **extra):
    params = [{"name": "task_type", "value": "classification"}, {"name": "seed", "value": 42}]
    return {"id": f"e{n}", "user_id": "me", "project_id": project, "dataset_id": ds,
            "name": f"Experiment {n}", "model": model, "dataset_version": version,
            "accuracy": acc, "epochs": epochs, "learning_rate": lr, "batch_size": 32,
            "hyperparams": params, "status": "completed", **extra}


def node(node_id, label, **meta):
    return {"user_id": "me", "node_id": node_id, "label": label, "metadata": {"project_id": P1, **meta}}


def edge(a, b, label):
    return {"user_id": "me", "from_node": a, "to_node": b, "label": label}


def tables():
    return {
        "projects": [{"id": P1, "user_id": "me", "name": "Alpha"}, {"id": P2, "user_id": "me", "name": "Beta"}],
        "datasets": [{"id": "d1", "user_id": "me", "project_id": P1, "name": "Churn"},
                     {"id": "d2", "user_id": "me", "project_id": P2}],
        "dataset_versions": [
            {"dataset_id": "d1", "version": "v2", "note": "Applied feature scaling."},
            {"dataset_id": "d1", "version": "v3", "note": "Removed 400 noisy rows."}],
        "experiments": [
            exp(20, P1, "v2", 88), exp(23, P1, "v3", 92),
            exp(25, P1, "v3", 94, epochs=100), exp(27, P1, "v3", 83, epochs=100, lr=0.1),
            exp(40, P2, "v1", 97, model="Random Forest", ds="d2")],
        "tracking_sessions": [
            {"user_id": "me", "project_id": P1, "experiment_id": "e27",
             "logs": [{"message": "Learning rate 0.1: validation accuracy fell while training rose (overfitting)."}]},
            {"user_id": "me", "project_id": P1, "experiment_id": "e20", "logs": [{"message": "Baseline run."}]},
            {"user_id": "me", "project_id": P2, "experiment_id": "e40", "logs": [{"message": "Other team secret."}]}],
        "lineage_nodes": [node("v1", "Churn v1"), node("v2", "Churn v2"), node("v3", "Churn v3"),
                          node("x25", "Experiment 25")],
        "lineage_edges": [edge("v1", "v2", "feature scaling"), edge("v2", "v3", "removed noisy rows"),
                          edge("v3", "x25", "used in")],
    }


def load(monkeypatch, db, project=P1, user="me"):
    async def fake_fetch(table, token, params):
        rows = db[table]
        for column, rule in params.items():
            if column in ("order", "select", "limit"):
                continue
            op, value = rule.split(".", 1)
            allowed = value.strip("()").split(",") if op == "in" else [value]
            rows = [r for r in rows if str(r.get(column)) in allowed]
        return rows

    monkeypatch.setattr(store, "fetch", fake_fetch)
    return asyncio.run(store.load_project(project, user, "token"))


@pytest.fixture
def project(monkeypatch):
    return load(monkeypatch, tables())


def names(rows):
    return [r["name"] for r in rows]


def test_best_ignores_other_projects(project):
    assert names(tools.best_experiment(project)["best"]) == ["Experiment 25"]


def test_other_users_get_nothing(monkeypatch):
    assert load(monkeypatch, tables(), user="stranger") is None


def test_find_by_learning_rate(project):
    result = tools.find_experiments(project, learning_rate=0.01)
    assert names(result["matches"]) == ["Experiment 20", "Experiment 23", "Experiment 25"]


def test_compare_separates_the_two_changes(project):
    result = tools.compare_experiments(project, "20", "25")
    assert result["accuracy_change"] == 6
    assert set(result["changed"]) == {"dataset_version", "epochs"}
    [step] = result["steps"]
    assert step["via"] == "Experiment 23"
    assert step["first_change"] == {"what": "dataset_version", "points": 4}
    assert step["second_change"] == {"what": "epochs", "points": 2}


def test_unknown_experiment(project):
    result = tools.compare_experiments(project, "25", "99")
    assert not result["ok"] and "99" in result["message"]


def test_lineage_is_oldest_first(project):
    result = tools.trace_lineage(project, "Experiment 25")
    assert [s["step"] for s in result["steps"]] == ["feature scaling", "removed noisy rows", "used in"]
    assert result["version_note"] == "Removed 400 noisy rows."


# ---- messy data, as expected while the project is still being built ----

def test_missing_accuracy_is_reported(monkeypatch):
    db = tables()
    db["experiments"][2]["accuracy"] = None
    result = tools.best_experiment(load(monkeypatch, db))
    assert names(result["best"]) == ["Experiment 23"]
    assert "no accuracy" in result["warnings"][0]


def test_database_defaults_are_not_trusted(monkeypatch):
    db = tables()
    db["experiments"] = [exp(1, P1, "v3", None, lr=0.001, hyperparams=[])]
    result = tools.find_experiments(load(monkeypatch, db), learning_rate=0.001)
    assert result["matches"] == [] and names(result["unverified_matches"]) == ["Experiment 1"]


def test_logged_value_beats_default_column(monkeypatch):
    db = tables()
    db["experiments"] = [exp(1, P1, "v3", 90, lr=0.001, hyperparams=[{"key": "lr", "value": "0.05"}])]
    result = tools.find_experiments(load(monkeypatch, db), learning_rate=0.05)
    assert names(result["matches"]) == ["Experiment 1"]


def test_broken_and_circular_lineage(monkeypatch):
    db = tables()
    db["lineage_edges"] += [edge("ghost", "v1", "?"), edge("v3", "v1", "loop")]
    result = tools.trace_lineage(load(monkeypatch, db), "25")
    assert any("ghost" in w for w in result["warnings"])


def test_empty_project(monkeypatch):
    db = tables()
    db["datasets"], db["experiments"] = [], []
    assert tools.best_experiment(load(monkeypatch, db))["ok"] is False


def test_compare_includes_what_changed_in_the_data(project):
    changes = tools.compare_experiments(project, "20", "25")["data_changes"]
    assert changes["v3"]["note"] == "Removed 400 noisy rows."
    assert "data_changes" not in tools.compare_experiments(project, "23", "25")
