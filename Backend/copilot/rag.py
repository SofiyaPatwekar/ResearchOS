"""RAG over notes and logs: retrieve the most relevant text, then the model answers from it.

Searches dataset version notes and Tracking SDK logs of ONE project. Uses an embedding model
when one is installed (semantic search), otherwise keyword matching, and says which it used.
"""
import json
import math
import re

TOP_K = 3
MAX_DOCS = 300
MAX_CHARS = 500
_embedder = None        # None = not tried yet, False = none available
_cache = {}             # text -> vector, so repeated questions do not re-embed
_STOP = set("a an and are as at be by did do for from had has have how in is it its of on or "
            "that the this to was we were what when which who why with".split())


def _load_embedder():
    global _embedder
    if _embedder is not None:
        return _embedder
    _embedder = False
    try:
        from sentence_transformers import SentenceTransformer
        model = SentenceTransformer("all-MiniLM-L6-v2")
        _embedder = lambda texts: [[float(x) for x in v] for v in model.encode(texts)]
    except Exception:
        try:
            from fastembed import TextEmbedding
            model = TextEmbedding("BAAI/bge-small-en-v1.5")
            _embedder = lambda texts: [[float(x) for x in v] for v in model.embed(texts)]
        except Exception:
            print("[Copilot] No embedding model available; using keyword search for notes.")
    return _embedder


def _log_texts(logs):
    if isinstance(logs, (str, dict)):
        logs = [logs]
    found = []
    for item in logs or []:
        if isinstance(item, dict):
            item = item.get("message") or item.get("msg") or item.get("text") or json.dumps(item, default=str)
        if isinstance(item, str) and item.strip():
            found.append(item.strip())
    return found


def documents(data):
    names = {e["id"]: e.get("name") for e in data["experiments"]}
    dataset = {d["id"]: d.get("name") for d in data["datasets"]}
    docs = []
    for v in data["versions"]:
        note = str(v.get("note") or "").strip()
        if note:
            docs.append({"source": f"{dataset.get(v.get('dataset_id'))} {v.get('version')} note",
                         "text": note[:MAX_CHARS]})
    for s in data.get("sessions", []):
        for text in _log_texts(s.get("logs")):
            docs.append({"source": f"log of {names.get(s.get('experiment_id')) or 'an unlinked run'}",
                         "text": text[:MAX_CHARS]})
    return docs[:MAX_DOCS]


def _words(text):
    return {w[:5] for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP}


def _keyword_scores(query, docs):
    q = _words(query)
    scores = []
    for d in docs:
        w = _words(d["text"])
        scores.append(len(q & w) / math.sqrt(len(q) * len(w)) if q and w else 0.0)
    return scores


def _semantic_scores(embed, query, docs):
    missing = [d["text"] for d in docs if d["text"] not in _cache]
    if missing:
        _cache.update(zip(missing, embed(missing)))
    q = embed([query])[0]

    def cosine(v):
        dot = sum(a * b for a, b in zip(q, v))
        return dot / ((math.sqrt(sum(a * a for a in q)) * math.sqrt(sum(b * b for b in v))) or 1)
    return [cosine(_cache[d["text"]]) for d in docs]


def search_notes(data, query):
    docs = documents(data)
    if not docs:
        return {"ok": False, "message": "No notes or logs are recorded for this project.", "warnings": []}

    warnings, method, scores = [], "semantic", None
    embed = _load_embedder()
    if embed:
        try:
            scores = _semantic_scores(embed, str(query), docs)
        except Exception as exc:
            warnings.append("The embedding model failed, so keyword search was used.")
            print(f"[Copilot] embedding failed: {exc}")
    if scores is None:
        method, scores = "keyword", _keyword_scores(str(query), docs)
        scores = [s if s > 0 else None for s in scores]
    ranked = sorted(((s, d) for s, d in zip(scores, docs) if s is not None), key=lambda x: -x[0])[:TOP_K]
    if not ranked:
        warnings.append("Nothing in the notes or logs matches this question.")
    else:
        warnings.append("Scores show similarity, not proof that a passage answers the question.")
    return {"ok": True, "method": method, "warnings": warnings,
            "matches": [{"source": d["source"], "text": d["text"], "score": round(s, 2)} for s, d in ranked]}
