import numpy as np
import faiss
from langchain_community.docstore.in_memory import InMemoryDocstore
from langchain_community.vectorstores import FAISS
from langchain_core.documents import Document

import config
from bot.rag import RAG_INDEX_FILENAME, RealFAQAnswerer


class DummyEmbeddings:
    def embed_documents(self, texts):
        return [[0.0, float(index)] for index, _ in enumerate(texts)]

    def embed_query(self, _text):
        return [0.0, 0.0]


def _answerer(index_path, monkeypatch):
    monkeypatch.setenv("RAG_REBUILD", "false")
    monkeypatch.setattr(
        config,
        "RAG_CACHE_SIGNING_KEY",
        "test-cache-signing-key-0123456789abcdef",
    )
    answerer = RealFAQAnswerer.__new__(RealFAQAnswerer)
    answerer._clinic_id = "clinic-a"
    answerer._index_path = index_path
    answerer._index_path.mkdir(parents=True, exist_ok=True)
    answerer._manifest_path = index_path / "manifest.json"
    answerer._fingerprint = "trusted-source-fingerprint"
    answerer._lexical_documents = [
        Document(page_content="First trusted FAQ", metadata={"clinic_id": "clinic-a"}),
        Document(page_content="Second trusted FAQ", metadata={"clinic_id": "clinic-a"}),
    ]
    answerer._faiss = FAISS
    return answerer


def test_safe_faiss_cache_round_trips_without_writing_or_loading_pickle(
    tmp_path, monkeypatch
):
    answerer = _answerer(tmp_path / "clinic-a", monkeypatch)
    embeddings = DummyEmbeddings()
    index = faiss.IndexFlatL2(2)
    index.add(np.array([[0.0, 0.0], [0.0, 1.0]], dtype="float32"))
    answerer.vectorstore = FAISS(
        embeddings,
        index,
        InMemoryDocstore({str(i): doc for i, doc in enumerate(answerer._lexical_documents)}),
        {i: str(i) for i in range(len(answerer._lexical_documents))},
    )

    answerer._save_safe_index()

    assert answerer._can_load_existing_index() is True
    assert (answerer._index_path / RAG_INDEX_FILENAME).exists()
    assert not (answerer._index_path / "index.pkl").exists()

    loaded = answerer._load_safe_index(
        embeddings, answerer._verified_index_data()
    )
    assert loaded.docstore.search("0").page_content == "First trusted FAQ"
    assert loaded.docstore.search("1").page_content == "Second trusted FAQ"


def test_safe_cache_checksum_rejects_a_modified_native_index(tmp_path, monkeypatch):
    answerer = _answerer(tmp_path / "clinic-a", monkeypatch)
    embeddings = DummyEmbeddings()
    index = faiss.IndexFlatL2(2)
    index.add(np.array([[0.0, 0.0], [0.0, 1.0]], dtype="float32"))
    answerer.vectorstore = FAISS(
        embeddings,
        index,
        InMemoryDocstore({str(i): doc for i, doc in enumerate(answerer._lexical_documents)}),
        {i: str(i) for i in range(len(answerer._lexical_documents))},
    )
    answerer._save_safe_index()
    with (answerer._index_path / RAG_INDEX_FILENAME).open("ab") as index_file:
        index_file.write(b"tampered")

    assert answerer._can_load_existing_index() is False


def test_modified_manifest_is_rejected_by_its_signature(tmp_path, monkeypatch):
    answerer = _answerer(tmp_path / "clinic-a", monkeypatch)
    embeddings = DummyEmbeddings()
    index = faiss.IndexFlatL2(2)
    index.add(np.array([[0.0, 0.0], [0.0, 1.0]], dtype="float32"))
    answerer.vectorstore = FAISS(
        embeddings,
        index,
        InMemoryDocstore({str(i): doc for i, doc in enumerate(answerer._lexical_documents)}),
        {i: str(i) for i in range(len(answerer._lexical_documents))},
    )
    answerer._save_safe_index()
    manifest = answerer._manifest_path.read_text(encoding="utf-8")
    answerer._manifest_path.write_text(
        manifest.replace("trusted-source-fingerprint", "attacker-controlled-value"),
        encoding="utf-8",
    )

    assert answerer._verified_index_data() is None


def test_cache_is_never_loaded_without_a_strong_external_signing_key(
    tmp_path, monkeypatch
):
    answerer = _answerer(tmp_path / "clinic-a", monkeypatch)
    monkeypatch.setattr(config, "RAG_CACHE_SIGNING_KEY", "")

    assert answerer._can_load_existing_index() is False
    assert answerer._verified_index_data() is None


def test_legacy_pickle_cache_is_deleted_without_deserializing_it(tmp_path, monkeypatch):
    answerer = _answerer(tmp_path / "clinic-a", monkeypatch)
    legacy_pickle = answerer._index_path / "index.pkl"
    legacy_pickle.write_bytes(b"not a valid pickle and must never be loaded")

    answerer._remove_legacy_pickle()

    assert not legacy_pickle.exists()
