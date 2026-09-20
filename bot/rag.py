"""Production-oriented retrieval over approved clinic documents.

RAG is deliberately an evidence service, not a second conversational model.
It returns structured sources and confidence information. The agent decides
how to explain those sources to the customer.
"""

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List

import config
from bot.schemas import KnowledgeSearchResult, KnowledgeSource


KNOWLEDGE_PATH = Path(__file__).parent.parent / "knowledge" / "clinic_faqs.md"


def _document_fingerprint() -> str:
    digest = hashlib.sha256()
    digest.update(KNOWLEDGE_PATH.read_bytes())
    digest.update(config.KNOWLEDGE_VERSION.encode())
    digest.update(config.CLINIC_ID.encode())
    digest.update(config.KNOWLEDGE_LANGUAGE.encode())
    return digest.hexdigest()


def _load_documents() -> List[Dict[str, Any]]:
    """Load markdown sections with stable metadata before chunking."""
    text = KNOWLEDGE_PATH.read_text(encoding="utf-8")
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
            "source": str(KNOWLEDGE_PATH.relative_to(KNOWLEDGE_PATH.parent.parent)),
            "clinic_id": config.CLINIC_ID,
            "document_type": "clinic_faq",
            "language": config.KNOWLEDGE_LANGUAGE,
            "version": config.KNOWLEDGE_VERSION,
        })
    return documents


def _lexical_score(query: str, content: str) -> float:
    query_words = set(re.findall(r"\w+", query.lower()))
    content_words = set(re.findall(r"\w+", content.lower()))
    if not query_words:
        return 0.0
    return len(query_words & content_words) / len(query_words)


class RealFAQAnswerer:
    """Persistent vector retrieval with metadata and a relevance threshold."""

    def __init__(self):
        from langchain_openai import OpenAIEmbeddings
        from langchain_community.vectorstores import FAISS
        from langchain_text_splitters import RecursiveCharacterTextSplitter
        from langchain_core.documents import Document

        self._faiss = FAISS
        self._index_path = Path(config.RAG_INDEX_DIR)
        self._index_path.mkdir(parents=True, exist_ok=True)
        self._manifest_path = self._index_path / "manifest.json"
        self._fingerprint = _document_fingerprint()
        embeddings = OpenAIEmbeddings(
            model=config.EMBEDDING_MODEL,
            api_key=config.OPENAI_API_KEY,
        )

        if self._can_load_existing_index():
            self.vectorstore = FAISS.load_local(
                str(self._index_path),
                embeddings,
                allow_dangerous_deserialization=True,
            )
        else:
            source_documents = []
            for item in _load_documents():
                source_documents.append(Document(
                    page_content=item["content"],
                    metadata={key: item[key] for key in item if key != "content"},
                ))
            splitter = RecursiveCharacterTextSplitter(
                chunk_size=config.RAG_CHUNK_SIZE,
                chunk_overlap=config.RAG_CHUNK_OVERLAP,
                separators=["\n\n", "\n", ". ", " ", ""],
            )
            chunks = splitter.split_documents(source_documents)
            self.vectorstore = FAISS.from_documents(chunks, embeddings)
            self.vectorstore.save_local(str(self._index_path))
            self._manifest_path.write_text(
                json.dumps({"fingerprint": self._fingerprint}, indent=2),
                encoding="utf-8",
            )

    def _can_load_existing_index(self) -> bool:
        if os.getenv("RAG_REBUILD", "false").lower() == "true":
            return False
        if not self._manifest_path.exists():
            return False
        try:
            manifest = json.loads(self._manifest_path.read_text(encoding="utf-8"))
            return manifest.get("fingerprint") == self._fingerprint
        except (OSError, ValueError):
            return False

    def search(self, question: str, clinic_id: str | None = None) -> KnowledgeSearchResult:
        """Return grounded evidence, or an explicit no-answer result."""
        requested_clinic = clinic_id or config.CLINIC_ID
        if requested_clinic != config.CLINIC_ID:
            return KnowledgeSearchResult(
                found=False,
                question=question,
                fallback="No knowledge base is configured for this clinic.",
            )

        matches = self.vectorstore.similarity_search_with_relevance_scores(
            question,
            k=config.RAG_RETRIEVAL_K,
            filter={"clinic_id": requested_clinic},
        )
        candidates = []
        for document, vector_score in matches:
            lexical_score = _lexical_score(question, document.page_content)
            # Vector search carries semantic meaning; lexical overlap helps
            # exact policy terms such as "Sunday", "insurance", and prices.
            relevance = max(0.0, min(1.0, (vector_score * 0.75) + (lexical_score * 0.25)))
            candidates.append((relevance, document))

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


def get_faq_answerer():
    return RealFAQAnswerer()
