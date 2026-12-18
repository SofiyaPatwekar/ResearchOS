import pytest

from copilot import rag
from .test_agent import call, run, say, script
from .test_copilot import load, tables


@pytest.fixture
def project(monkeypatch):
    monkeypatch.setattr(rag, "_cache", {})
    return load(monkeypatch, tables())


GROUPS = [("overfit", "validation", "fell"), ("noisy", "conflict"), ("scal",), ("baseline",)]


def fake_embedder(texts):      # one dimension per idea, so related wording lands together
    return [[1.0 if any(w in t.lower() for w in g) else 0.0 for g in GROUPS] for t in texts]


def test_documents_come_from_this_project_only(project):
    sources = [d["source"] for d in rag.documents(project)]
    assert "log of Experiment 27" in sources and not any("Other team" in d["text"] for d in rag.documents(project))


def test_semantic_search(project, monkeypatch):
    monkeypatch.setattr(rag, "_embedder", fake_embedder)
    result = rag.search_notes(project, "which run was overfitted?")
    assert result["method"] == "semantic" and result["matches"][0]["source"] == "log of Experiment 27"


def test_keyword_fallback_finds_word_variants(project, monkeypatch):
    monkeypatch.setattr(rag, "_embedder", False)
    result = rag.search_notes(project, "Which runs had overfit problems?")
    assert result["method"] == "keyword" and result["matches"][0]["source"] == "log of Experiment 27"
    assert rag.search_notes(project, "noisy samples")["matches"][0]["text"] == "Removed 400 noisy rows."


def test_nothing_relevant_is_said_plainly(project, monkeypatch):
    monkeypatch.setattr(rag, "_embedder", False)
    result = rag.search_notes(project, "quantum entanglement")
    assert result["ok"] and result["matches"] == [] and "Nothing" in result["warnings"][0]


def test_embedding_failure_falls_back(project, monkeypatch):
    def broken(texts): raise RuntimeError("model missing")
    monkeypatch.setattr(rag, "_embedder", broken)
    result = rag.search_notes(project, "overfitting")
    assert result["method"] == "keyword" and "keyword" in result["warnings"][0]


def test_no_notes_at_all(monkeypatch):
    db = tables()
    db["dataset_versions"], db["tracking_sessions"] = [], []
    assert rag.search_notes(load(monkeypatch, db), "anything")["ok"] is False


def test_agent_can_search_notes(monkeypatch):
    monkeypatch.setattr(rag, "_embedder", False)
    script(monkeypatch, call("search_notes", query="overfitting"), say("Experiment 27 overfit."))
    result = run(monkeypatch)
    assert result["grounded"] and result["trace"][0]["observation"]["matches"][0]["source"] == "log of Experiment 27"
