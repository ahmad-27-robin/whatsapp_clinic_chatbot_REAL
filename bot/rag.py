"""Production-oriented retrieval over approved clinic documents.

RAG is deliberately an evidence service, not a second conversational model.
It returns structured sources and confidence information. The agent decides
how to explain those sources to the customer.
"""

import hashlib
import hmac
import json
import logging
import os
import re
from collections import Counter
from math import log
from pathlib import Path
from typing import Any, Dict, List, Tuple

import config
from bot.schemas import KnowledgeSearchResult, KnowledgeSource


KNOWLEDGE_PATH = Path(__file__).parent.parent / "knowledge" / "clinic_faqs.md"
KNOWLEDGE_ROOT = KNOWLEDGE_PATH.parent
RAG_INDEX_VERSION = "hybrid-bm25-rrf-v2-safe-faiss"
RAG_INDEX_FILENAME = "index.faiss"
MAX_FAISS_CACHE_BYTES = 256 * 1024 * 1024
logger = logging.getLogger(__name__)


_QUERY_ALIASES = {
    # Common informal/Roman Urdu variants used by patients. The original
    # query is always searched too; these are only additional search terms.
    "kahan": "where",
    "kidr": "where",
    "kidhar": "where",
    "hai": "is",
    "hain": "are",
    "kr": "do",
    "karo": "do",
    "sakta": "can",
    "sakti": "can",
    "skta": "can",
    "skhti": "can",
}


def _knowledge_path(clinic_id: str) -> Path | None:
    clinic_path = KNOWLEDGE_ROOT / clinic_id / "clinic_faqs.md"
    if clinic_path.exists():
        return clinic_path
    if clinic_id == config.CLINIC_ID and KNOWLEDGE_PATH.exists():
        return KNOWLEDGE_PATH
    return None


def _document_fingerprint(
    knowledge_path: Path | None,
    clinic_id: str,
    language: str,
) -> str:
    digest = hashlib.sha256()
    if knowledge_path:
        digest.update(knowledge_path.read_bytes())
    else:
        digest.update(b"missing-knowledge-source")
    digest.update(config.KNOWLEDGE_VERSION.encode())
    digest.update(clinic_id.encode())
    digest.update(language.encode())
    digest.update(config.EMBEDDING_MODEL.encode())
    digest.update(str(config.RAG_CHUNK_SIZE).encode())
    digest.update(str(config.RAG_CHUNK_OVERLAP).encode())
    digest.update(RAG_INDEX_VERSION.encode())
    return digest.hexdigest()


def _load_documents(
    clinic_id: str | None = None,
    language: str | None = None,
    knowledge_path: Path | None = None,
) -> List[Dict[str, Any]]:
    """Load markdown sections with stable metadata before chunking."""
    clinic_id = clinic_id or config.CLINIC_ID
    language = language or config.KNOWLEDGE_LANGUAGE
    knowledge_path = knowledge_path or _knowledge_path(clinic_id)
    if not knowledge_path:
        return []

    text = knowledge_path.read_text(encoding="utf-8")
    sections = re.split(r"(?=^# .+$)", text, flags=re.MULTILINE)
    documents = []
    for section in sections:
        section = section.strip()
        if not section:
            continue
        first_line, _, body = section.partition("\n")
        title = first_line.removeprefix("# ").strip()
        documents.append({
            "title": title,
            "content": body.strip(),
            "source": str(knowledge_path.relative_to(knowledge_path.parent.parent)),
            "clinic_id": clinic_id,
            "document_type": "clinic_faq",
            "language": language,
            "version": config.KNOWLEDGE_VERSION,
        })
    return documents


def _tokenize(text: str) -> List[str]:
    """Tokenize text consistently for BM25 and query normalization."""
    return re.findall(r"\w+", text.casefold(), flags=re.UNICODE)


def _expand_query(query: str) -> str:
    """Add safe informal-language aliases without discarding the original query."""
    if os.getenv("RAG_ENABLE_QUERY_NORMALIZATION", "true").lower() != "true":
        return query

    aliases = [
        _QUERY_ALIASES[token]
        for token in _tokenize(query)
        if token in _QUERY_ALIASES
    ]
    return " ".join([query, *aliases]) if aliases else query


class BM25Index:
    """Small in-memory BM25 index for the approved document chunks."""

    def __init__(self, documents: List[Any]):
        self.documents = documents
        self.tokenized_documents = [
            _tokenize(document.page_content)
            for document in documents
        ]
        self.document_count = len(documents)
        self.document_lengths = [
            len(tokens) for tokens in self.tokenized_documents
        ]
        self.average_document_length = (
            sum(self.document_lengths) / self.document_count
            if self.document_count
            else 0.0
        )
        self.document_frequency = Counter()
        for tokens in self.tokenized_documents:
            self.document_frequency.update(set(tokens))

    def search(
        self,
        query: str,
        limit: int,
        clinic_id: str,
    ) -> List[Tuple[Any, float]]:
        query_terms = _tokenize(_expand_query(query))
        if not query_terms or not self.document_count:
            return []

        query_term_counts = Counter(query_terms)
        scores = []
        k1 = 1.5
        b = 0.75

        for index, document in enumerate(self.documents):
            if document.metadata.get("clinic_id") != clinic_id:
                continue

            term_counts = Counter(self.tokenized_documents[index])
            document_length = self.document_lengths[index]
            score = 0.0

            for term, query_count in query_term_counts.items():
                term_frequency = term_counts.get(term, 0)
                if not term_frequency:
                    continue

                document_frequency = self.document_frequency.get(term, 0)
                idf = log(
                    1
                    + (
                        self.document_count
                        - document_frequency
                        + 0.5
                    )
                    / (document_frequency + 0.5)
                )
                normalization = (
                    term_frequency
                    + k1
                    * (
                        1
                        - b
                        + b
                        * document_length
                        / max(self.average_document_length, 1.0)
                    )
                )
                score += (
                    idf
                    * term_frequency
                    * (k1 + 1)
                    / normalization
                    * min(query_count, 2)
                )

            if score > 0:
                scores.append((document, score))

        scores.sort(key=lambda item: item[1], reverse=True)
        return scores[:limit]


def _document_key(document: Any) -> str:
    """Return a stable key for merging semantic and lexical results."""
    metadata = json.dumps(
        document.metadata,
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(
        f"{metadata}\n{document.page_content}".encode("utf-8")
    ).hexdigest()


class RealFAQAnswerer:
    """Hybrid semantic/BM25 retrieval with reciprocal-rank fusion."""

    def __init__(
        self,
        clinic_id: str | None = None,
        language: str | None = None,
    ):
        from langchain_openai import OpenAIEmbeddings
        from langchain_community.vectorstores import FAISS
        from langchain_text_splitters import RecursiveCharacterTextSplitter
        from langchain_core.documents import Document

        self._faiss = FAISS
        self._clinic_id = clinic_id or config.CLINIC_ID
        self._language = language or config.KNOWLEDGE_LANGUAGE
        self.knowledge_path = _knowledge_path(self._clinic_id)
        self._index_path = Path(config.RAG_INDEX_DIR) / self._clinic_id
        self._index_path.mkdir(parents=True, exist_ok=True)
        self._manifest_path = self._index_path / "manifest.json"
        self._remove_legacy_pickle()
        self._fingerprint = _document_fingerprint(
            self.knowledge_path,
            self._clinic_id,
            self._language,
        )
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=config.RAG_CHUNK_SIZE,
            chunk_overlap=config.RAG_CHUNK_OVERLAP,
            separators=["\n\n", "\n", ". ", " ", ""],
        )
        source_documents = [
            Document(
                page_content=item["content"],
                metadata={
                    key: item[key]
                    for key in item
                    if key != "content"
                },
            )
            for item in _load_documents(
                self._clinic_id,
                self._language,
                self.knowledge_path,
            )
        ]
        self._lexical_documents = splitter.split_documents(
            source_documents
        )
        self.bm25 = BM25Index(self._lexical_documents)
        if not self._lexical_documents:
            self.vectorstore = None
            return

        embeddings = OpenAIEmbeddings(
            model=config.EMBEDDING_MODEL,
            api_key=config.OPENAI_API_KEY,
        )

        self.vectorstore = None
        cached_index_data = self._verified_index_data()
        if cached_index_data is not None:
            try:
                self.vectorstore = self._load_safe_index(embeddings, cached_index_data)
            except Exception as exc:
                # The cache is disposable. A corrupt or incompatible native
                # index should be rebuilt from trusted source documents.
                logger.warning(
                    "Cached FAISS index could not be loaded; rebuilding (%s)",
                    type(exc).__name__,
                )

        if self.vectorstore is None:
            self.vectorstore = FAISS.from_documents(
                self._lexical_documents,
                embeddings,
            )
            self._save_safe_index()

    @staticmethod
    def _sha256_file(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()

    def _remove_legacy_pickle(self) -> None:
        """Remove the old LangChain pickle cache without ever loading it."""
        legacy_pickle = self._index_path / "index.pkl"
        try:
            legacy_pickle.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            logger.warning("Could not remove legacy FAISS pickle cache")

    def _load_safe_index(self, embeddings, index_data: bytes):
        """Load authenticated native vectors and rebuild docstore from trusted docs."""
        import faiss
        import numpy as np
        from langchain_community.docstore.in_memory import InMemoryDocstore

        index = faiss.deserialize_index(np.frombuffer(index_data, dtype="uint8"))
        if index.ntotal != len(self._lexical_documents):
            raise ValueError("FAISS vector count does not match current source documents")
        if index.ntotal == 0:
            raise ValueError("FAISS index is empty")

        docstore = InMemoryDocstore({
            str(position): document
            for position, document in enumerate(self._lexical_documents)
        })
        index_to_docstore_id = {
            position: str(position)
            for position in range(len(self._lexical_documents))
        }
        return self._faiss(
            embeddings,
            index,
            docstore,
            index_to_docstore_id,
        )

    def _save_safe_index(self) -> None:
        """Persist native vectors with a keyed integrity signature, never pickle."""
        signing_key = config.RAG_CACHE_SIGNING_KEY
        if len(signing_key.encode("utf-8")) < 32:
            # Without a secret kept outside this directory, a writable cache
            # cannot be trusted. Keep the index in memory only. A 256-bit key
            # prevents practical offline guessing of the manifest signature.
            return

        import faiss

        index_path = self._index_path / RAG_INDEX_FILENAME
        temporary_index_path = self._index_path / f"{RAG_INDEX_FILENAME}.tmp"
        faiss.write_index(self.vectorstore.index, str(temporary_index_path))
        temporary_index_path.replace(index_path)

        manifest = {
            "fingerprint": self._fingerprint,
            "index_version": RAG_INDEX_VERSION,
            "clinic_id": self._clinic_id,
            "vector_count": int(self.vectorstore.index.ntotal),
            "index_size_bytes": index_path.stat().st_size,
            "index_sha256": self._sha256_file(index_path),
        }
        manifest["signature"] = self._manifest_signature(manifest, signing_key)
        temporary_manifest_path = self._manifest_path.with_suffix(".json.tmp")
        temporary_manifest_path.write_text(
            json.dumps(manifest, indent=2),
            encoding="utf-8",
        )
        temporary_manifest_path.replace(self._manifest_path)

    def _verified_index_data(self) -> bytes | None:
        signing_key = config.RAG_CACHE_SIGNING_KEY
        if len(signing_key.encode("utf-8")) < 32:
            return None
        if os.getenv("RAG_REBUILD", "false").lower() == "true":
            return None
        index_path = self._index_path / RAG_INDEX_FILENAME
        if not self._manifest_path.exists() or not index_path.exists():
            return None
        try:
            if self._manifest_path.stat().st_size > 16 * 1024:
                return None
            manifest = json.loads(self._manifest_path.read_text(encoding="utf-8"))
            if not isinstance(manifest, dict):
                return None
            signature = manifest.pop("signature", None)
            if not self._is_valid_manifest_signature(
                manifest, signature, signing_key
            ):
                return None
            if (
                manifest.get("fingerprint") != self._fingerprint
                or manifest.get("index_version") != RAG_INDEX_VERSION
                or manifest.get("clinic_id") != self._clinic_id
                or manifest.get("vector_count") != len(self._lexical_documents)
            ):
                return None

            expected_size = manifest.get("index_size_bytes")
            if (
                not isinstance(expected_size, int)
                or expected_size <= 0
                or expected_size > MAX_FAISS_CACHE_BYTES
            ):
                return None

            # Deserialize the exact verified bytes, avoiding a check-then-open
            # race where an attacker could replace the file after hashing it.
            with index_path.open("rb") as stream:
                if os.fstat(stream.fileno()).st_size != expected_size:
                    return None
                index_data = stream.read(expected_size + 1)
            if len(index_data) != expected_size:
                return None
            if hashlib.sha256(index_data).hexdigest() != manifest.get("index_sha256"):
                return None
            return index_data
        except (AttributeError, OSError, TypeError, ValueError):
            return None

    def _can_load_existing_index(self) -> bool:
        return self._verified_index_data() is not None

    @staticmethod
    def _manifest_signature(manifest: Dict[str, Any], signing_key: str) -> str:
        canonical_manifest = json.dumps(
            manifest,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hmac.new(
            signing_key.encode("utf-8"),
            canonical_manifest,
            hashlib.sha256,
        ).hexdigest()

    @classmethod
    def _is_valid_manifest_signature(
        cls,
        manifest: Dict[str, Any],
        signature: Any,
        signing_key: str,
    ) -> bool:
        if not isinstance(signature, str) or len(signature) != 64:
            return False
        try:
            supplied_signature = bytes.fromhex(signature)
        except ValueError:
            return False
        expected_signature = bytes.fromhex(
            cls._manifest_signature(manifest, signing_key)
        )
        return hmac.compare_digest(expected_signature, supplied_signature)

    def search(self, question: str, clinic_id: str | None = None) -> KnowledgeSearchResult:
        """Return grounded evidence, or an explicit no-answer result."""
        requested_clinic = clinic_id or config.CLINIC_ID
        if requested_clinic != self._clinic_id:
            return KnowledgeSearchResult(
                found=False,
                question=question,
                fallback="No knowledge base is configured for this clinic.",
            )

        search_question = _expand_query(question)
        semantic_matches = []
        if self.vectorstore is not None:
            semantic_matches = self.vectorstore.similarity_search_with_relevance_scores(
                search_question,
                k=config.RAG_RETRIEVAL_K,
                filter={"clinic_id": requested_clinic},
            )
        lexical_matches = self.bm25.search(
            question,
            limit=config.RAG_LEXICAL_K,
            clinic_id=requested_clinic,
        )

        # Filter weak semantic matches before fusion so every result has
        # evidence from either a meaningful vector match or an exact BM25 hit.
        semantic_matches = [
            (document, score)
            for document, score in semantic_matches
            if score >= config.RAG_SEMANTIC_MIN_RELEVANCE
        ]

        ranked = {}
        for rank, (document, _) in enumerate(semantic_matches, start=1):
            key = _document_key(document)
            ranked.setdefault(
                key,
                {"document": document, "rrf_score": 0.0},
            )
            ranked[key]["rrf_score"] += 1 / (
                config.RAG_RRF_K + rank
            )

        for rank, (document, _) in enumerate(lexical_matches, start=1):
            key = _document_key(document)
            ranked.setdefault(
                key,
                {"document": document, "rrf_score": 0.0},
            )
            ranked[key]["rrf_score"] += 1 / (
                config.RAG_RRF_K + rank
            )

        max_rrf_score = max(
            (item["rrf_score"] for item in ranked.values()),
            default=0.0,
        )
        candidates = [
            (
                item["rrf_score"] / max_rrf_score
                if max_rrf_score
                else 0.0,
                item["document"],
            )
            for item in ranked.values()
        ]
        candidates.sort(key=lambda item: item[0], reverse=True)
        sources = []
        seen_titles = set()
        for relevance, document in candidates:
            if relevance < config.RAG_MIN_RELEVANCE:
                continue
            title = document.metadata.get("title", "Clinic information")
            if title in seen_titles:
                continue
            seen_titles.add(title)
            sources.append(KnowledgeSource(
                title=title,
                content=document.page_content,
                source=document.metadata.get("source", "clinic knowledge base"),
                clinic_id=document.metadata.get("clinic_id", requested_clinic),
                document_type=document.metadata.get("document_type", "clinic_document"),
                language=document.metadata.get("language", config.KNOWLEDGE_LANGUAGE),
                version=document.metadata.get("version", config.KNOWLEDGE_VERSION),
                relevance=round(relevance, 4),
            ))

        if not sources:
            return KnowledgeSearchResult(
                found=False,
                question=question,
                fallback=(
                    "The clinic documents do not contain a reliable answer. "
                    "Ask a staff member to confirm this."
                ),
            )

        return KnowledgeSearchResult(
            found=True,
            question=question,
            sources=sources[:config.RAG_MAX_SOURCES],
            confidence=sources[0].relevance,
        )

    def answer(self, question: str) -> str:
        """Compatibility helper for non-agent callers."""
        result = self.search(question)
        if not result.found:
            return result.fallback or "I could not find that in the clinic documents."
        return "\n\n".join(source.content for source in result.sources)


def get_faq_answerer(
    clinic_id: str | None = None,
    language: str | None = None,
):
    return RealFAQAnswerer(clinic_id, language)
