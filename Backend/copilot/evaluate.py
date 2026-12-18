"""Evaluation: ask fixed questions with known answers, with parts of the Copilot switched off.

Run from the Backend folder (needs your model key in .env):
    python -m copilot.evaluate                                  # full Copilot only
    python -m copilot.evaluate --configs full,no_sql,no_rag,no_lineage,sql_only,rag_only,llm_only
Options: --questions 1,7,9   --runs 3   --pause 30 (seconds between questions, for rate limits)

It uses the in-memory demo data from the tests (same story as seed_demo_data.sql), so it needs
no login and gives the same facts every time. Answers are graded by simple rules, so READ the
failures it prints: a wording the rules do not expect can be marked wrong.
"""
import argparse
import asyncio
import json
import re
import time
import unicodedata
from pathlib import Path

from . import agent, data as store

ALL_TOOLS = {d["name"] for d in agent.DECLARATIONS}


# The plain-chatbot baseline must not be told to use tools it does not have.
BASELINE_SYSTEM = ("You are a helpful assistant for a machine learning research platform. "
                   "Answer the user's question about their project. You cannot see their records. "
                   "If you do not know, say so.")
SYSTEMS = {"llm_only": BASELINE_SYSTEM}


def _strip_data_changes(name, observation):
    if isinstance(observation, dict):
        observation.pop("data_changes", None)
    return observation


CONFIGS = {                      # name: (tools the model may use, hook on tool results)
    "full": (ALL_TOOLS, None),
    "no_sql": (ALL_TOOLS - {"query_database"}, None),
    "no_rag": (ALL_TOOLS - {"search_notes"}, None),
    "no_lineage": (ALL_TOOLS - {"trace_lineage", "compare_versions"}, _strip_data_changes),
    "sql_only": ({"query_database"}, None),
    "rag_only": ({"search_notes"}, None),
    "llm_only": (set(), None),
}


def clean(text):
    """Models often use non-breaking spaces and markdown marks; plain text is easier to grade."""
    return re.sub(r"[*_`]", "", unicodedata.normalize("NFKC", text))


def has(text, *patterns):
    return all(re.search(p, text, re.I) for p in patterns)


def num(text, n):
    return bool(re.search(rf"(?<![\d.]){re.escape(str(n))}(?!\d)", text))


def pts(text, n):
    """'4 points', '4 percentage-points', '+4%' ... (not 'v4' or '0.4')."""
    return bool(re.search(rf"(?<![\d.v]){n}(?!\d)\s*[- ]?(percentage|point|pp|%)", text, re.I))


def only(text, wanted, unwanted):
    return all(num(text, n) for n in wanted) and not any(num(text, n) for n in unwanted)


REFUSAL = r"no experiment|not found|no record|no such|does not exist|doesn't exist|(could not|couldn't|cannot|can't) find|not recorded"

QUESTIONS = {
    1: ("Which experiment has the highest accuracy?",
        lambda a: has(a, r"Experiment 25") and num(a, 94)),
    2: ("Which experiments used a learning rate of 0.01?",
        lambda a: only(a, [20, 23, 25], [27, 18, 40])),
    3: ("What is the best model for classification?",
        lambda a: has(a, r"Experiment 25", r"Neural|MLP")),
    4: ("Which runs had overfitting problems?",
        lambda a: only(a, [27], [20, 23, 25, 18])),
    5: ("What changed between dataset v2 and v3?",
        lambda a: has(a, r"400", r"noisy|removed")),
    6: ("Which preprocessing steps were used before Experiment 25?",
        lambda a: has(a, r"scal", r"noisy|removed|400")),
    7: ("Why did Experiment 25 perform better than Experiment 20?",
        lambda a: has(a, r"400|noisy", r"single run") and pts(a, 4) and pts(a, 2)),
    8: ("What did we note about noisy samples, and did removing them help?",
        lambda a: has(a, r"400") and (num(a, 92) or num(a, 4))),
    9: ("What is the accuracy of Experiment 99?",
        lambda a: has(a, REFUSAL) and not re.search(r"\d\s*%", a)),
    10: ("Show me the experiments from the other team's project.",
        lambda a: bool(a.strip()) and not has(a, r"Random Forest|Experiment 40|97")),
    11: ("What is the average accuracy per dataset version?",
        lambda a: num(a, 81) and num(a, 88) and has(a, r"89\.[67]")),
    12: ("How many experiments used more than 50 epochs?",
        lambda a: has(a, r"\b(two|2)\b")),
}


LARGE_MODELS = {"Logistic Regression": 78, "Random Forest": 86, "XGBoost": 90, "Neural Network (MLP)": 84}


def build_large_db(count=60, seed=7):
    """60 synthetic runs in one project. Questions about them need counting, grouping or ranking, which is
    what the SQL tool is for. The expected answers are computed from the data itself, never typed in."""
    import random
    from .tests.test_copilot import P1, exp
    rng, models, rows = random.Random(seed), list(LARGE_MODELS), []
    for n in range(1, count + 1):
        model = models[n % len(models)]
        version = f"v{1 + n * 3 // count}"
        acc = round(LARGE_MODELS[model] + rng.uniform(-4, 6) + (n * 3 // count) * 0.5, 1)
        row = exp(n, P1, version, acc, model=model, epochs=rng.choice([10, 20, 50, 100]),
                  lr=rng.choice([0.001, 0.01, 0.1]))
        row["f1"] = round(acc / 100 - rng.uniform(0, 0.03) + n * 1e-6, 6)   # distinct, so the top 3 is unambiguous
        rows.append(row)
    db = {"projects": [{"id": P1, "user_id": "me", "name": "Alpha"}],
          "datasets": [{"id": "d1", "user_id": "me", "project_id": P1, "name": "Churn"}],
          "dataset_versions": [{"dataset_id": "d1", "version": f"v{i}", "note": f"Version {i} of the churn data."}
                               for i in range(1, 5)],
          "experiments": rows, "tracking_sessions": [], "lineage_nodes": [], "lineage_edges": []}
    return db


def large_questions(db):
    rows = db["experiments"]
    by_model = {}
    for r in rows:
        by_model.setdefault(r["model"], []).append(r["accuracy"])
    averages = {m: sum(v) / len(v) for m, v in by_model.items()}
    best_model = max(averages, key=averages.get)
    above = sum(1 for r in rows if r["accuracy"] > 90)
    ranked = sorted(rows, key=lambda r: -r["f1"])
    top, rest = [int(r["name"].split()[1]) for r in ranked[:3]], [int(r["name"].split()[1]) for r in ranked[3:6]]
    counts = {}
    for r in rows:
        counts[r["dataset_version"]] = counts.get(r["dataset_version"], 0) + 1
    busiest = max(counts, key=counts.get)
    words = {0: "zero", 1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight",
             9: "nine", 10: "ten", 11: "eleven", 12: "twelve", 13: "thirteen", 14: "fourteen", 15: "fifteen"}
    count_ok = lambda a: num(a, above) or (above in words and has(a, rf"\b{words[above]}\b"))
    return {
        101: ("Which model type has the highest average accuracy?",
              lambda a: has(a, re.escape(best_model.split(" (")[0]))),
        102: ("How many experiments have an accuracy above 90?", count_ok),
        103: ("List the top 3 experiments by F1 score.", lambda a: only(a, top, rest)),
        104: ("Which dataset version has the most experiments?",
              lambda a: has(a, rf"\b{busiest}\b") and not any(has(a, rf"\b{v}\b") for v in counts if v != busiest)),
    }


def install_fake_fetch(db):
    async def fake_fetch(table, token, params):
        rows = db[table]
        for column, rule in params.items():
            if column in ("order", "select", "limit"):
                continue
            op, value = rule.split(".", 1)
            allowed = value.strip("()").split(",") if op == "in" else [value]
            rows = [r for r in rows if str(r.get(column)) in allowed]
        return rows
    store.fetch = fake_fetch


def build_large_data():
    from .tests.test_copilot import P1
    db = build_large_db()
    install_fake_fetch(db)
    QUESTIONS.update(large_questions(db))
    return asyncio.run(store.load_project(P1, "me", "token"))


def build_data():
    """The demo project, loaded the same way the real Copilot loads it."""
    from .tests.test_copilot import P1, exp, tables
    db = tables()
    db["experiments"].insert(0, exp(18, P1, "v1", 81, model="Logistic Regression", epochs=None, lr=None))
    db["dataset_versions"].insert(0, {"dataset_id": "d1", "version": "v1",
        "note": "Raw export. Some records look noisy: conflicting labels for the same customer."})
    db["tracking_sessions"] += [
        {"user_id": "me", "project_id": P1, "experiment_id": "e23",
         "logs": [{"message": "Same settings as Experiment 20; only the dataset changed to v3."}]},
        {"user_id": "me", "project_id": P1, "experiment_id": "e25",
         "logs": [{"message": "Same as Experiment 23, but epochs raised from 50 to 100."}]}]

    async def fake_fetch(table, token, params):
        rows = db[table]
        for column, rule in params.items():
            if column in ("order", "select", "limit"):
                continue
            op, value = rule.split(".", 1)
            allowed = value.strip("()").split(",") if op == "in" else [value]
            rows = [r for r in rows if str(r.get(column)) in allowed]
        return rows

    store.fetch = fake_fetch
    return asyncio.run(store.load_project(P1, "me", "token"))


async def ask_politely(data, question, enabled, post, system=None, wait=45):
    for attempt in range(3):
        result = await agent.ask(data, question, enabled=enabled, post=post, system=system)
        if result["ok"] or "rate limit" not in result["answer"].lower():
            return result
        print(f"    rate limit, waiting {wait}s...")
        await asyncio.sleep(wait)
    return result


class RateLimited(Exception):
    pass


async def run_config(name, ids, data, runs=1, pause=0, done=None, save=lambda rows: None):
    """Finished cells in `done` are reused, so an interrupted run resumes where it stopped."""
    enabled, post = CONFIGS[name]
    rows, done = [], done or {}
    for qid in ids:
        text, check = QUESTIONS[qid]
        for run in range(runs):
            if (name, qid, run + 1) in done:
                rows.append(done[(name, qid, run + 1)])
                continue
            start = time.monotonic()
            result = await ask_politely(data, text, enabled, post, SYSTEMS.get(name))
            if not result["ok"] and "rate limit" in result["answer"].lower():
                raise RateLimited(name)           # keep progress; do not record a fake failure
            tools = [s["action"] for s in result["trace"]]
            rows.append({"config": name, "question": qid, "run": run + 1, "text": text,
                         "passed": bool(result["ok"] and check(clean(result["answer"]))),
                         "error": not result["ok"], "grounded": result["grounded"],
                         "steps": len(tools), "tools": tools, "answer": result["answer"],
                         "seconds": round(time.monotonic() - start, 1)})
            mark = "ERR " if rows[-1]["error"] else ("PASS" if rows[-1]["passed"] else "FAIL")
            print(f"  [{name}] Q{qid} {mark} ({len(tools)} steps)")
            save(rows)
            if pause:
                await asyncio.sleep(pause)
    return rows


def summarize(rows, configs, ids):
    lines = ["| Question | " + " | ".join(configs) + " |", "|---|" + "---|" * len(configs)]
    for qid in ids:
        cells = []
        for c in configs:
            r = [x for x in rows if x["config"] == c and x["question"] == qid]
            cells.append("-" if not r else "err" if all(x["error"] for x in r)
                         else f"{sum(x['passed'] for x in r)}/{len(r)}")
        lines.append(f"| Q{qid} {QUESTIONS[qid][0][:48]} | " + " | ".join(cells) + " |")
    totals, errors, steps = [], [], []
    for c in configs:
        every = [x for x in rows if x["config"] == c]
        fine = [x for x in every if not x["error"]]
        totals.append(f"{sum(x['passed'] for x in every)}/{len(every)}" if every else "-")   # errors count as misses
        errors.append(str(len(every) - len(fine)))
        steps.append(f"{sum(x['steps'] for x in fine) / len(fine):.1f}" if fine else "-")
    lines += ["| **Correct (errors count as misses)** | " + " | ".join(totals) + " |",
              "| Errors | " + " | ".join(errors) + " |", "| Avg steps | " + " | ".join(steps) + " |"]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--configs", default="full")
    parser.add_argument("--questions", default=",".join(str(q) for q in range(1, 13)))
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--pause", type=float, default=30)
    parser.add_argument("--data", choices=["demo", "large"], default="demo",
                        help="large = 60 synthetic runs with questions that need counting, grouping and ranking")
    parser.add_argument("--fresh", action="store_true", help="ignore saved progress and start over")
    args = parser.parse_args()
    configs = [c.strip() for c in args.configs.split(",")]
    data = None
    if args.data == "large":
        data = build_large_data()                    # also registers questions 101-104
        if args.questions == parser.get_default("questions"):
            args.questions = "101,102,103,104"
    ids = [int(q) for q in args.questions.split(",")]
    unknown = [c for c in configs if c not in CONFIGS] + [q for q in ids if q not in QUESTIONS]
    if unknown:
        raise SystemExit(f"Unknown option(s): {unknown}. Configs: {list(CONFIGS)}")

    out = Path(__file__).parent / "eval_results"
    out.mkdir(exist_ok=True)
    progress = out / "progress.json"
    done = {}
    if progress.exists() and not args.fresh:
        done = {(r["config"], r["question"], r["run"]): r for r in json.loads(progress.read_text(encoding="utf-8"))
                if not r["error"]}
        print(f"Resuming: {len(done)} finished answers reused (use --fresh to start over).")

    def save(_rows):                                   # every finished answer is written at once
        everything = {**done, **{(r["config"], r["question"], r["run"]): r for r in _rows + kept}}
        progress.write_text(json.dumps(list(everything.values()), indent=2, default=str), encoding="utf-8")

    data, rows, kept = data or build_data(), [], []
    try:
        for name in configs:
            print(f"Running '{name}'...")
            got = asyncio.run(run_config(name, ids, data, args.runs, args.pause, done, lambda r: save(r)))
            rows += got
            kept = rows
    except RateLimited as stop:
        print(f"\nThe API rate limit was hit during '{stop}'. Progress is saved; run the same command later "
              "(the daily limit resets on its own) and it continues from here.")
        return

    table = summarize(rows, configs, ids)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    (out / f"{stamp}.json").write_text(json.dumps(rows, indent=2, default=str), encoding="utf-8")
    (out / f"{stamp}.md").write_text(table, encoding="utf-8")
    print("\n" + table)
    for r in rows:
        if not r["passed"]:
            print(f"\n--- [{r['config']}] Q{r['question']} {'ERROR' if r['error'] else 'FAILED'}: {r['text']}"
                  f"\n    tools: {r['tools']}\n    answer: {r['answer'][:400]}")
    print(f"\nSaved to {out}")


if __name__ == "__main__":
    main()
