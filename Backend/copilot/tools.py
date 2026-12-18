"""Exact answers from project records. No AI and no database calls here.

Each tool takes the dict returned by data.load_project and returns plain data.
Missing information is reported, never filled in.
"""
import math
import re

# Columns the database fills in by itself (see supabase_schema.sql).
# A stored value equal to the default may never have been recorded.
SCHEMA_DEFAULTS = {"learning_rate": 0.001, "epochs": 10, "batch_size": 32}
PARAM_NAMES = {
    "learning_rate": ("learning_rate", "lr", "learning_rate_init"),
    "epochs": ("epochs", "n_epochs"),
    "batch_size": ("batch_size",),
}


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def params_of(exp) -> dict:
    """hyperparams comes as [{name|key, value}] or as a plain object."""
    raw = exp.get("hyperparams")
    if isinstance(raw, dict):
        return dict(raw)
    result = {}
    for item in raw or []:
        if isinstance(item, dict):
            name = item.get("name") or item.get("key")
            if name:
                result[name] = item.get("value")
    return result


def setting(exp, field):
    """Return (value, verified). Logged hyperparams beat the table column."""
    params = params_of(exp)
    for name in PARAM_NAMES[field]:
        if _number(params.get(name)) is not None:
            return _number(params[name]), True
    value = _number(exp.get(field))
    if value is None:
        return None, False
    return value, not math.isclose(value, SCHEMA_DEFAULTS[field])


def summary(exp) -> dict:
    row = {
        "name": exp.get("name"),
        "project": exp.get("project_name"),
        "model": exp.get("model"),
        "dataset_version": exp.get("dataset_version"),
        "accuracy": _number(exp.get("accuracy")),
        "task_type": params_of(exp).get("task_type"),
    }
    for field in SCHEMA_DEFAULTS:
        value, verified = setting(exp, field)
        row[field] = value
        if value is not None and not verified:
            row.setdefault("possibly_default", []).append(field)
    return row


def resolve(data, ref):
    """Find one experiment by id, name or number. Returns (exp, problem)."""
    text = str(ref).strip().lower()
    wanted = {text, f"experiment {text}"}
    found = [e for e in data["experiments"]
             if str(e.get("id", "")).lower() == text or str(e.get("name", "")).lower() in wanted]
    if not found:
        return None, f"No experiment called '{ref}' in this project."
    if len(found) > 1:
        return None, f"{len(found)} experiments are called '{ref}' (in different projects?). Add the project name or use the experiment id."
    return found[0], None


def best_experiment(data, task_type=None):
    pool = [e for e in data["experiments"] if e.get("status") != "failed"]
    warnings = []
    if task_type:
        unknown = [str(e.get("name") or "(unnamed)") for e in pool if not params_of(e).get("task_type")]
        if unknown:
            warnings.append(f"No task type recorded, so left out: {', '.join(unknown)}.")
        pool = [e for e in pool
                if str(params_of(e).get("task_type", "")).lower() == task_type.lower()]

    scored = [e for e in pool if _number(e.get("accuracy")) is not None]
    if len(scored) < len(pool):
        warnings.append(f"{len(pool) - len(scored)} experiment(s) have no accuracy recorded.")
    if not scored:
        return {"ok": False, "message": "No matching experiment has a recorded accuracy.",
                "warnings": warnings}

    values = [_number(e["accuracy"]) for e in scored]
    if any(v <= 1 for v in values) and any(v > 1 for v in values):
        warnings.append("Accuracy appears on different scales (fractions and percentages), "
                        "so this ranking may be wrong.")
    top = max(values)
    if len({e.get("dataset_id") for e in scored}) > 1:
        warnings.append("These runs use different datasets, so accuracy is not directly comparable.")
    return {"ok": True,
            "best": [summary(e) for e in scored if _number(e["accuracy"]) == top],
            "warnings": warnings}


def find_experiments(data, learning_rate=None, epochs=None, dataset_version=None, model=None):
    matches, unverified = [], []
    for exp in data["experiments"]:
        if model and model.lower() not in str(exp.get("model", "")).lower():
            continue
        if dataset_version and str(exp.get("dataset_version", "")).lower() != dataset_version.lower():
            continue
        sure = True
        for field, wanted in (("learning_rate", learning_rate), ("epochs", epochs)):
            if wanted is None:
                continue
            value, verified = setting(exp, field)
            if value is None or not math.isclose(value, wanted):
                break
            sure = sure and verified
        else:
            (matches if sure else unverified).append(summary(exp))

    warnings = []
    if unverified:
        warnings.append("Some matches may only be database default values.")
    return {"ok": True, "matches": matches, "unverified_matches": unverified, "warnings": warnings}


def _facts(exp) -> dict:
    """The things that can differ between two runs."""
    facts = {
        "model": exp.get("model"),
        "dataset": exp.get("dataset_id"),
        "dataset_version": str(exp.get("dataset_version") or "").lower() or None,
    }
    for field in SCHEMA_DEFAULTS:
        value, verified = setting(exp, field)
        facts[field] = value if verified else None
    known = {"task_type"} | {n for names in PARAM_NAMES.values() for n in names}
    facts.update({k: v for k, v in params_of(exp).items() if k not in known})
    return facts


def _diff(a, b):
    """Return (changed, unknown) between two experiments."""
    fa, fb = _facts(a), _facts(b)
    changed, unknown = {}, []
    for key in sorted(set(fa) | set(fb)):
        x, y = fa.get(key), fb.get(key)
        if x is None and y is None:
            continue
        if x is None or y is None:
            unknown.append(key)
        elif x != y:
            changed[key] = [x, y]
    return changed, unknown


def compare_experiments(data, first, second):
    a, problem_a = resolve(data, first)
    b, problem_b = resolve(data, second)
    if problem_a or problem_b:
        return {"ok": False, "message": problem_a or problem_b, "warnings": []}

    changed, unknown = _diff(a, b)
    acc_a, acc_b = _number(a.get("accuracy")), _number(b.get("accuracy"))
    gain = None if acc_a is None or acc_b is None else round(acc_b - acc_a, 2)

    warnings = []
    if gain is None:
        warnings.append("Accuracy is missing for at least one run.")
    if unknown:
        warnings.append(f"Recorded for only one run, so not compared: {', '.join(unknown)}.")
    if len(changed) > 1:
        warnings.append("More than one thing changed, so this pair alone cannot show which caused the difference.")

    # Runs that sit exactly one change from each side help separate the causes.
    steps = []
    if len(changed) == 2:
        for c in data["experiments"]:
            if c["id"] in (a["id"], b["id"]) or _number(c.get("accuracy")) is None or gain is None:
                continue
            (d1, u1), (d2, u2) = _diff(a, c), _diff(c, b)
            if len(d1) == 1 and len(d2) == 1 and not u1 and not u2:
                middle = _number(c["accuracy"])
                steps.append({
                    "via": c["name"],
                    "first_change": {"what": next(iter(d1)), "points": round(middle - acc_a, 2)},
                    "second_change": {"what": next(iter(d2)), "points": round(acc_b - middle, 2)},
                })

    result = {"ok": True, "first": summary(a), "second": summary(b), "changed": changed,
              "accuracy_change": gain, "steps": steps, "warnings": warnings}
    if "dataset_version" in changed and a.get("dataset_id") == b.get("dataset_id"):
        # Included here so the explanation never depends on the model asking for it.
        records = {str(v.get("version", "")).lower(): v
                   for v in data["versions"] if v.get("dataset_id") == a.get("dataset_id")}
        result["data_changes"] = {}
        for version in changed["dataset_version"]:
            rec = records.get(version)
            result["data_changes"][version] = None if rec is None else {
                "rows_count": _number(rec.get("rows_count")) or None, "note": rec.get("note")}
    return result


def _node_for(data, exp):
    for node in data["nodes"]:
        meta = node.get("metadata") or {}
        if meta.get("experiment_id") == exp["id"]:          # Tracking SDK nodes
            return node
        if meta.get("project_id") in data["project_ids"] and node.get("label") == exp.get("name"):
            return node
    return None


def trace_lineage(data, experiment):
    exp, problem = resolve(data, experiment)
    if problem:
        return {"ok": False, "message": problem, "warnings": []}

    warnings = []
    version = str(exp.get("dataset_version") or "").lower()
    record = next((v for v in data["versions"]
                   if v.get("dataset_id") == exp.get("dataset_id")
                   and str(v.get("version", "")).lower() == version), None)
    if record is None:
        warnings.append(f"Dataset version '{exp.get('dataset_version')}' has no record.")

    steps = []
    start = _node_for(data, exp)
    if start is None:
        warnings.append("No lineage is recorded for this experiment.")
    else:
        nodes = {n["node_id"]: n for n in data["nodes"]}
        queue, seen = [start["node_id"]], {start["node_id"]}
        while queue:                      # walk backwards, one link at a time
            current = queue.pop(0)
            for edge in data["edges"]:
                if edge.get("to_node") != current:
                    continue
                source = edge.get("from_node")
                if source not in nodes:
                    warnings.append(f"Broken lineage link: '{source}' does not exist.")
                    continue
                steps.append({"from": nodes[source]["label"], "to": nodes[current]["label"],
                              "step": edge.get("label")})
                if source not in seen:
                    seen.add(source)
                    queue.append(source)
        steps.reverse()                   # oldest first

    return {"ok": True, "experiment": summary(exp),
            "version_note": (record or {}).get("note"), "steps": steps, "warnings": warnings}


def list_experiments(data):
    return {"ok": True, "experiments": [summary(e) for e in data["experiments"]], "warnings": []}


def compare_versions(data, first, second, dataset=None):
    """What is recorded about two versions of the same dataset."""
    wanted = [str(first).lower(), str(second).lower()]
    found = []
    for ds in data["datasets"]:
        if dataset and dataset.lower() not in str(ds.get("name", "")).lower():
            continue
        versions = {str(v.get("version", "")).lower(): v
                    for v in data["versions"] if v.get("dataset_id") == ds["id"]}
        if all(w in versions for w in wanted):
            found.append((ds, [versions[w] for w in wanted]))
    if len(found) != 1:
        message = (f"No dataset in this project has both {first} and {second}." if not found
                   else "Several datasets have these versions. Please name the dataset.")
        return {"ok": False, "message": message, "warnings": []}

    ds, records = found[0]
    keys = ("version", "rows_count", "columns_count", "missing_values", "duplicates", "note")
    a, b = ({k: r.get(k) for k in keys} for r in records)
    warnings = []
    for record in (a, b):
        # 0 rows or columns means "not filled in". For the other two, 0 is also the
        # database default, so we cannot tell whether it was ever measured.
        for key in ("rows_count", "columns_count", "missing_values", "duplicates"):
            if not _number(record[key]):
                record[key] = None
    if any(v is None for r in (a, b) for v in r.values()):
        warnings.append("Empty values were not recorded, so they are not zero.")
    return {"ok": True, "dataset": ds.get("name"), "first": a, "second": b, "warnings": warnings}


def narrow(data, project):
    """Focus a workspace on one project by (part of) its name. Returns (data, problem)."""
    wanted = str(project).strip().lower()
    projects = data["projects"]
    hits = [p for p in projects if str(p.get("name") or "").lower() == wanted] or \
           [p for p in projects if wanted and wanted in str(p.get("name") or "").lower()]
    if not hits:
        return None, f"No project matches '{project}'."
    if len(hits) > 1:
        return None, f"Several projects match '{project}': " + ", ".join(str(p.get("name")) for p in hits) + "."
    pid = hits[0]["id"]
    mine = lambda rows: [r for r in rows if r.get("project_id") == pid]
    return {**data, "project_id": pid, "project_ids": {pid}, "projects": hits, "datasets": mine(data["datasets"]),
            "versions": mine(data["versions"]), "experiments": mine(data["experiments"]),
            "sessions": mine(data["sessions"])}, None


def project_overview(data):
    """One row per project, plus rankings. Effort is not recorded, so activity is a proxy."""
    if not data["projects"]:
        return {"ok": False, "message": "There are no projects yet.", "warnings": []}
    rows = []
    for p in data["projects"]:
        pid = p["id"]
        exps = [e for e in data["experiments"] if e.get("project_id") == pid]
        scored = [e for e in exps if _number(e.get("accuracy")) is not None]
        best = max(scored, key=lambda e: _number(e["accuracy"]), default=None)
        versions = [v for v in data["versions"] if v.get("project_id") == pid]
        sessions = [s for s in data["sessions"] if s.get("project_id") == pid]
        epochs = sum(v for e in exps for v, verified in [setting(e, "epochs")] if v is not None and verified)
        days = sorted(str(e["created_at"])[:10] for e in exps if e.get("created_at"))
        rows.append({
            "project": p.get("name"), "experiments": len(exps), "experiments_with_accuracy": len(scored),
            "best_accuracy": _number(best["accuracy"]) if best else None,
            "best_experiment": best.get("name") if best else None,
            "datasets": sum(1 for d in data["datasets"] if d.get("project_id") == pid),
            "dataset_versions": len(versions), "tracking_sessions": len(sessions),
            "epochs_logged": epochs, "first_run": days[0] if days else None, "last_run": days[-1] if days else None,
            "activity": len(exps) + len(versions) + len(sessions)})
    by_accuracy = sorted((r for r in rows if r["best_accuracy"] is not None), key=lambda r: -r["best_accuracy"])
    by_activity = sorted(rows, key=lambda r: -r["activity"])
    return {"ok": True, "projects": rows,
            "ranked_by_best_accuracy": [r["project"] for r in by_accuracy],
            "ranked_by_activity": [r["project"] for r in by_activity],
            "warnings": ["Effort is not recorded; 'activity' (runs + dataset versions + sessions) is only a proxy.",
                         "Accuracy is comparable between projects only if they share the task and data."]}


MAX_GRAPH_NODES = 25


def lineage_graph(trace):
    """Nodes and links for a small picture, taken from the lineage the answer was built on."""
    nodes, edges, focus = {}, [], []
    for step in trace:
        obs = step.get("observation") or {}
        if step.get("action") != "trace_lineage" or not obs.get("ok") or not obs.get("steps"):
            continue
        name = (obs.get("experiment") or {}).get("name")
        if name and name not in focus:
            focus.append(name)
        for link in obs["steps"]:
            a, b = str(link.get("from")), str(link.get("to"))
            for label in (a, b):
                nodes.setdefault(label, {"id": label, "kind": "experiment" if label.lower().startswith("experiment") else "data"})
            edge = {"from": a, "to": b, "label": str(link.get("step") or "")}
            if edge not in edges:
                edges.append(edge)
    if not edges or len(nodes) > MAX_GRAPH_NODES:
        return None
    return {"nodes": [dict(n, focus=n["id"] in focus) for n in nodes.values()], "edges": edges}
