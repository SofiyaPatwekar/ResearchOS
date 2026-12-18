"""Text-to-SQL, safe by construction.

The model writes one SELECT. It runs on a throw-away in-memory copy that holds ONLY the
current project's rows, so it cannot reach other projects or change anything real.
Extra guards: one statement, SELECT/WITH only, an authorizer, a row cap and a time limit.
"""
import json
import sqlite3
import time

from . import tools

MAX_ROWS = 50
TIME_LIMIT = 2.0
SCHEMA = (
    "experiments(name, model, model_family, dataset, dataset_version, status, accuracy, "
    "precision, recall, f1, loss, epochs, batch_size, learning_rate, task_type, hyperparams_json, project); "
    "dataset_versions(dataset, version, rows_count, note, project); datasets(name, current_version, project); "
    "projects(name, status)."
)
_DDL = """
create table experiments(name, model, model_family, dataset, dataset_version, status, accuracy,
  precision, recall, f1, loss, epochs, batch_size, learning_rate, task_type, hyperparams_json, project);
create table dataset_versions(dataset, version, rows_count, note, project);
create table datasets(name, current_version, project);
create table projects(name, status);
"""
_OK = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, 33}  # 33 = recursive CTE


def _authorize(action, arg1, arg2, db, source):
    if action == sqlite3.SQLITE_READ and str(arg1).lower().startswith("sqlite_"):
        return sqlite3.SQLITE_DENY                      # system tables such as sqlite_master
    if action == sqlite3.SQLITE_FUNCTION and str(arg2).lower() == "load_extension":
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK if action in _OK else sqlite3.SQLITE_DENY


def _build(data):
    conn = sqlite3.connect(":memory:")
    conn.executescript(_DDL)
    names = {d["id"]: d.get("name") for d in data["datasets"]}
    for e in data["experiments"]:
        s = tools.summary(e)       # database defaults become NULL, as in the other tools
        conn.execute("insert into experiments values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            e.get("name"), e.get("model"), e.get("model_family"), names.get(e.get("dataset_id")),
            e.get("dataset_version"), e.get("status"), s["accuracy"],
            *(tools._number(e.get(k)) for k in ("precision", "recall", "f1", "loss")),
            *(None if k in s.get("possibly_default", []) else s[k] for k in ("epochs", "batch_size", "learning_rate")),
            s["task_type"], json.dumps(tools.params_of(e), default=str), e.get("project_name")))
    for v in data["versions"]:
        conn.execute("insert into dataset_versions values (?,?,?,?,?)", (
            names.get(v.get("dataset_id")), v.get("version"),
            tools._number(v.get("rows_count")) or None, v.get("note"), v.get("project_name")))
    for d in data["datasets"]:
        conn.execute("insert into datasets values (?,?,?)", (d.get("name"), d.get("current_version"), d.get("project_name")))
    for p in data["projects"]:
        conn.execute("insert into projects values (?,?)", (p.get("name"), p.get("status")))
    conn.set_authorizer(_authorize)
    return conn


def _fail(message):
    return {"ok": False, "message": message, "warnings": []}


def query_database(data, sql):
    text = str(sql or "").strip().rstrip(";").strip()
    if not text or ";" in text:
        return _fail("Send exactly one SELECT statement.")
    if text.split(None, 1)[0].lower() not in ("select", "with"):
        return _fail("Only SELECT queries are allowed.")

    conn = _build(data)
    deadline = time.monotonic() + TIME_LIMIT
    conn.set_progress_handler(lambda: time.monotonic() > deadline, 10000)
    try:
        cursor = conn.execute(text)
        rows = cursor.fetchmany(MAX_ROWS + 1)
        columns = [c[0] for c in cursor.description or []]
    except sqlite3.Error as exc:
        return _fail("The query took too long and was stopped." if "interrupted" in str(exc)
                     else f"SQL error: {exc}")
    finally:
        conn.close()

    warnings = []
    if len(rows) > MAX_ROWS:
        rows = rows[:MAX_ROWS]
        warnings.append(f"Only the first {MAX_ROWS} rows are shown.")
    if any(v is None for row in rows for v in row):
        warnings.append("NULL means not recorded (or only a database default), not zero.")
    return {"ok": True, "sql": text, "columns": columns, "rows": [list(r) for r in rows],
            "warnings": warnings}
