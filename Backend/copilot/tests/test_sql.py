import pytest

from copilot import agent, sqltool
from .test_agent import call, run, say, script
from .test_copilot import load, tables


@pytest.fixture
def project(monkeypatch):
    return load(monkeypatch, tables())


def q(project, sql):
    return sqltool.query_database(project, sql)


def test_aggregate_sees_only_this_project(project):
    result = q(project, "select model, count(*), max(accuracy) from experiments group by model")
    assert result["rows"] == [["Neural Network (MLP)", 4, 94.0]]          # Random Forest is project 2


def test_defaults_are_null_not_values(project):
    assert q(project, "select distinct batch_size from experiments")["rows"] == [[None]]
    assert q(project, "select name from experiments where learning_rate = 0.1")["rows"] == [["Experiment 27"]]


def test_json_and_joins_work(project):
    assert q(project, "select count(*) from experiments where json_extract(hyperparams_json,'$.seed') = 42")["rows"] == [[4]]
    rows = q(project, "select e.name, v.note from experiments e join dataset_versions v "
                      "on v.version = e.dataset_version where e.name = 'Experiment 25'")["rows"]
    assert rows == [["Experiment 25", "Removed 400 noisy rows."]]


@pytest.mark.parametrize("sql", [
    "drop table experiments", "delete from experiments", "update experiments set accuracy = 0",
    "insert into datasets values ('x','y')", "select 1; select 2", "pragma table_info(experiments)",
    "attach database 'x.db' as x", "select * from sqlite_master", "", None,
    "with t as (select 1) delete from experiments"])
def test_dangerous_or_wrong_statements_are_refused(project, sql):
    assert q(project, sql)["ok"] is False


def test_errors_come_back_so_the_model_can_fix_them(project):
    assert "no such column" in q(project, "select bogus from experiments")["message"]


def test_runaway_query_is_stopped(project, monkeypatch):
    monkeypatch.setattr(sqltool, "TIME_LIMIT", 0.3)
    result = q(project, "with recursive c(x) as (select 1 union all select x+1 from c) select count(*) from c")
    assert result["ok"] is False and "too long" in result["message"]


def test_row_cap(project):
    result = q(project, "with recursive c(x) as (select 1 union all select x+1 from c limit 500) select x from c")
    assert len(result["rows"]) == sqltool.MAX_ROWS and "first 50" in result["warnings"][0]


def test_agent_can_use_it(monkeypatch):
    script(monkeypatch, call("query_database", sql="select avg(accuracy) from experiments"), say("Average is 89.25."))
    result = run(monkeypatch)
    assert result["trace"][0]["observation"]["rows"] == [[89.25]] and result["grounded"]
