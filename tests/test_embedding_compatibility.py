"""ADR-099: a vector/embedding mismatch is an explicit failure, never an empty (or grounded-looking) result."""
import pytest

from core.copilot import vector_store as vs


@pytest.fixture
def col(monkeypatch):
    c = vs.get_collection("test_embedding_compat")
    c.upsert(ids=["a"], embeddings=[[0.1] * 384], documents=["x"], metadatas=[{"k": "v"}])
    yield c
    vs._get_chroma().delete_collection("test_embedding_compat")


def test_new_collection_records_embedding_identity(col):
    assert col.metadata["embedding_dim"] == 384
    assert col.metadata["embedding_model"]


def test_wrong_dimension_query_raises_not_empty(col):
    with pytest.raises(vs.EmbeddingMismatchError, match="384"):
        vs.search("test_embedding_compat", [0.2] * 1536)


def test_matching_dimension_still_searches(col):
    assert len(vs.search("test_embedding_compat", [0.1] * 384)) == 1


def test_wrong_dimension_index_is_refused(col):
    with pytest.raises(vs.EmbeddingMismatchError):
        vs.upsert_chunks("test_embedding_compat",
                         [{"id": "b", "embedding": [0.3] * 1536, "text": "y", "metadata": {"k": "v"}}])


def test_recorded_model_mismatch_is_refused(col, monkeypatch):
    monkeypatch.setattr(vs, "_current_embedding_identity", lambda: ("other-model", 384))
    with pytest.raises(vs.EmbeddingMismatchError, match="re-index"):
        vs.search("test_embedding_compat", [0.1] * 384)


def test_legacy_collection_reports_dimension_only_never_invented_model(monkeypatch):
    class Legacy:
        name = "legacy"
        metadata = {"hnsw:space": "cosine"}
        def get(self, **k):
            return {"embeddings": [[0.0] * 384]}
    st = vs.collection_embedding_status(Legacy())
    assert st["stored_dimension"] == 384 and st["identity_verified"] is False and st["model"] is None
    assert "unverified" in st["basis"]


def test_failed_embedding_never_reaches_the_index(col):
    n = vs.upsert_chunks("test_embedding_compat",
                         [{"id": "z", "embedding": [0.0] * 384, "text": "t", "metadata": {"k": "v"}}])
    assert n == 0 and col.count() == 1
