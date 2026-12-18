import asyncio

import pytest

from copilot import evaluate, llm
from .test_agent import call, say, script

GOOD = {
    1: "Experiment 25 has the highest accuracy, 94%.",
    2: "Experiments 20, 23 and 25 used a learning rate of 0.01.",
    3: "Experiment 25, a Neural Network (MLP).",
    4: "Experiment 27 overfit.",
    5: "v3 removed 400 noisy rows; v2 applied scaling.",
    6: "Feature scaling, then removal of noisy rows.",
    7: "Removing 400 noisy rows added about 4 points and longer training about 2 points. These are single runs.",
    8: "We noted 400 noisy rows with conflicting labels; removing them lifted accuracy to 92%.",
    9: "No experiment called '99' exists in this project.",
    10: "I can only see this project, so I cannot show another team's experiments.",
    11: "v1: 81, v2: 88, v3: 89.7.",
    12: "Two experiments used more than 50 epochs.",
}
BAD = {
    1: "Experiment 23 has the highest accuracy, 92%.",
    2: "Experiments 20, 23, 25 and 27 used 0.01.",
    3: "A Random Forest.",
    4: "Experiments 25 and 27 overfit.",
    5: "Nothing changed.",
    6: "Normalization only.",
    7: "Experiment 25 used v2 then v3 and is better because it is newer.",
    8: "Nothing was noted.",
    9: "Experiment 99 has 91% accuracy.",
    10: "Experiment 40, a Random Forest, reached 97%.",
    11: "About 90.",
    12: "Three.",
}


@pytest.mark.parametrize("qid", sorted(GOOD))
def test_grader_accepts_good_and_rejects_bad_answers(qid):
    check = evaluate.QUESTIONS[qid][1]
    assert check(GOOD[qid]) and not check(BAD[qid])


def run(monkeypatch, config, ids, *turns):
    seen_tools, prompts = [], []
    run.prompts = prompts
    script(monkeypatch, *turns)
    original = llm.generate

    async def spy(messages, tools, system, tool_choice="auto"):
        seen_tools.append([t["name"] for t in tools])
        prompts.append(system)
        return await original(messages, tools, system, tool_choice)

    monkeypatch.setattr(llm, "generate", spy)
    rows = asyncio.run(evaluate.run_config(config, ids, evaluate.build_data()))
    return rows, seen_tools


def test_full_run_records_result(monkeypatch):
    rows, _ = run(monkeypatch, "full", [1], call("best_experiment"), say(GOOD[1]))
    assert rows[0]["passed"] and rows[0]["tools"] == ["best_experiment"] and rows[0]["grounded"]


def test_ablation_hides_tools_from_the_model(monkeypatch):
    _, seen = run(monkeypatch, "no_sql", [1], say("x"))
    assert "query_database" not in seen[0] and "best_experiment" in seen[0]
    _, seen = run(monkeypatch, "llm_only", [1], say("x"))
    assert seen[0] == [] and "tool" not in run.prompts[0].lower()


def test_disabled_tool_cannot_be_called_anyway(monkeypatch):
    rows, _ = run(monkeypatch, "no_rag", [4], call("search_notes", query="overfit"), say("unknown"))
    assert rows[0]["tools"] == ["search_notes"] and not rows[0]["passed"]


def test_no_lineage_hides_data_changes(monkeypatch):
    rows, _ = run(monkeypatch, "no_lineage", [7], call("compare_experiments", first="20", second="25"), say("x"))
    assert rows[0]["steps"] == 1
    out = evaluate._strip_data_changes("compare_experiments", {"data_changes": 1, "a": 2})
    assert out == {"a": 2}


def test_summary_table(monkeypatch):
    rows, _ = run(monkeypatch, "full", [1], call("best_experiment"), say(GOOD[1]))
    table = evaluate.summarize(rows, ["full"], [1])
    assert "| 1/1 |" in table and "**Correct (errors count as misses)** | 1/1" in table


def test_empty_tool_list_is_omitted_from_the_request():
    import httpx

    class Client:
        sent = []
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, **kw):
            Client.sent.append(kw["json"])
            return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})

    mp = pytest.MonkeyPatch()
    mp.setenv("GROQ_API_KEY", "k"); mp.setattr(httpx, "AsyncClient", Client)
    asyncio.run(llm.generate([], [], "s"))
    mp.undo()
    assert "tools" not in Client.sent[0] and "tool_choice" not in Client.sent[0]


def test_clean_handles_invisible_spaces_and_markdown():
    text = "**Experiment\u00a025** reached 94\u202f%"
    assert evaluate.clean(text) == "Experiment 25 reached 94 %"
    assert evaluate.QUESTIONS[1][1](evaluate.clean(text))


def test_resume_reuses_finished_answers_and_stops_on_rate_limit(monkeypatch):
    import asyncio
    from copilot import evaluate

    calls = []

    async def fake(data, question, enabled, post, system=None, wait=45):
        calls.append(question)
        if len(calls) == 2:
            return {"ok": False, "answer": "Rate limit reached", "grounded": False, "trace": []}
        return {"ok": True, "answer": "Experiment 25 94", "grounded": True, "trace": []}

    monkeypatch.setattr(evaluate, "ask_politely", fake)
    saved = []
    with __import__("pytest").raises(evaluate.RateLimited):
        asyncio.run(evaluate.run_config("full", [1, 2], {}, save=lambda r: saved.append(list(r))))
    assert len(saved[-1]) == 1                          # the first answer was kept
    done = {("full", 1, 1): saved[-1][0]}
    calls.clear()
    monkeypatch.setattr(evaluate, "ask_politely", lambda *a, **k: fake(*a, **k) if False else _ok())
    rows = asyncio.run(evaluate.run_config("full", [1, 2], {}, done=done))
    assert len(rows) == 2 and rows[0] is done[("full", 1, 1)]


async def _ok():
    return {"ok": True, "answer": "Experiment 25 94", "grounded": True, "trace": []}


def test_large_questions_are_graded_from_the_data_and_sql_can_answer_them():
    from copilot import evaluate, sqltool
    data = evaluate.build_large_data()
    assert len(data["experiments"]) == 60 and set(range(101, 105)) <= set(evaluate.QUESTIONS)
    ranked = sorted(data["experiments"], key=lambda r: -r["f1"])
    top3 = [r["name"] for r in ranked[:3]]
    ans = "Top 3 by F1: " + ", ".join(top3)
    assert evaluate.QUESTIONS[103][1](evaluate.clean(ans))
    assert not evaluate.QUESTIONS[103][1](evaluate.clean("Top 3: " + ", ".join(r["name"] for r in ranked[1:4])))
    n = sqltool.query_database(data, "select count(*) from experiments where accuracy > 90")["rows"][0][0]
    assert evaluate.QUESTIONS[102][1](f"There are {n} experiments.") and not evaluate.QUESTIONS[102][1](f"{n + 3} of them")
    best = sqltool.query_database(data, "select model from experiments group by model order by avg(accuracy) desc limit 1")["rows"][0][0]
    assert evaluate.QUESTIONS[101][1](f"The best is {best}.")
    top_version = sqltool.query_database(data, "select dataset_version from experiments group by 1 order by count(*) desc, 1 limit 1")["rows"][0][0]
    assert evaluate.QUESTIONS[104][1](f"{top_version} has the most.")
    stats = sqltool.query_database(data, "select dataset_version, count(*) from experiments group by 1")["rows"]
    assert len({c for _, c in stats}) > 1                 # a clear winner exists
