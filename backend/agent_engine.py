"""
Core Agentic Engine for PrepMate AI (Day 107 / MVP-02):
- RAG Knowledge Ingestion & Grounded Q&A (ChromaDB + 55% Similarity Guardrail)
- Structured Practice Quizzer (response_schema=QuizResponse)
- Adaptive Mock Interviewer (Structured Evaluation + Follow-up)
"""

import os
import io
import asyncio
import hashlib
from pathlib import Path
from typing import List, Optional, Tuple
import chromadb
from pypdf import PdfReader
from pydantic import BaseModel, Field
from google import genai
from google.genai import types
from google.genai.errors import APIError

MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
FALLBACK_MODEL = "gemini-3.1-flash-lite"
EMBED_MODEL = "gemini-embedding-001"
SIMILARITY_THRESHOLD = 0.55
CHROMA_DIR = Path(os.getenv("PREPMATE_CHROMA_DIR", Path(__file__).parent / "chroma_data"))

_client: Optional[genai.Client] = None
_collection = None


def get_genai_client() -> genai.Client:
    global _client
    if _client is None:
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is not set.")
        _client = genai.Client(api_key=api_key)
    return _client


def get_chroma_collection():
    global _collection
    if _collection is None:
        chroma_client = chromadb.PersistentClient(path=str(CHROMA_DIR))
        _collection = chroma_client.get_or_create_collection(
            name="prepmate_knowledge",
            metadata={"hnsw:space": "cosine"},
        )
    return _collection


def extract_pdf_text(pdf_bytes: bytes) -> str:
    """Extract readable text from an uploaded PDF binary."""
    reader = PdfReader(io.BytesIO(pdf_bytes))
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\n".join(pages).strip()


def _extract_tokens(resp) -> Tuple[int, int]:
    meta = getattr(resp, "usage_metadata", None)
    if not meta:
        return 0, 0
    return (
        getattr(meta, "prompt_token_count", 0) or 0,
        getattr(meta, "candidates_token_count", 0) or 0,
    )


def chunk_text(text: str, chunk_size: int = 100, overlap: int = 20) -> List[str]:
    words = text.split()
    if not words:
        return []
    chunks = []
    step = max(1, chunk_size - overlap)
    for start in range(0, len(words), step):
        chunk = " ".join(words[start : start + chunk_size])
        chunks.append(chunk)
        if start + chunk_size >= len(words):
            break
    return chunks


def _embed(text: str, task_type: str) -> List[float]:
    resp = get_genai_client().models.embed_content(
        model=EMBED_MODEL,
        contents=text,
        config=types.EmbedContentConfig(
            task_type=task_type,
            output_dimensionality=768,
        ),
    )
    return resp.embeddings[0].values


async def _generate_with_retry(contents: str, config: types.GenerateContentConfig):
    """Retry transient 503/429 spikes with backoff and fallback model."""
    models_to_try = [MODEL_NAME, MODEL_NAME, FALLBACK_MODEL]
    last_err = None
    for attempt, model in enumerate(models_to_try):
        try:
            return await get_genai_client().aio.models.generate_content(
                model=model, contents=contents, config=config
            )
        except APIError as e:
            last_err = e
            if getattr(e, "code", None) in (429, 503) and attempt < len(models_to_try) - 1:
                await asyncio.sleep(2 * (attempt + 1))
                continue
            raise
    raise last_err


def ingest_document(user_id: str, doc_id: str, title: str, text: str) -> int:
    """Chunk, embed, and upsert document into ChromaDB scoped to user_id."""
    chunks = chunk_text(text)
    if not chunks:
        return 0

    col = get_chroma_collection()
    ids, embeddings, metadatas = [], [], []
    for idx, chunk in enumerate(chunks):
        chunk_id = hashlib.md5(f"{user_id}:{doc_id}:{idx}".encode()).hexdigest()
        ids.append(chunk_id)
        embeddings.append(_embed(chunk, "RETRIEVAL_DOCUMENT"))
        metadatas.append({
            "user_id": user_id,
            "doc_id": doc_id,
            "title": title,
            "chunk_index": idx,
        })

    col.upsert(ids=ids, documents=chunks, embeddings=embeddings, metadatas=metadatas)
    return len(chunks)


def retrieve_chunks(
    user_id: str, query: str, doc_id: Optional[str] = None, top_k: int = 3
) -> List[Tuple[str, dict, float]]:
    """Query ChromaDB with user_id isolation and 55% similarity guardrail."""
    col = get_chroma_collection()
    if col.count() == 0:
        return []

    where_filter = (
        {"$and": [{"user_id": user_id}, {"doc_id": doc_id}]}
        if doc_id
        else {"user_id": user_id}
    )
    query_vec = _embed(query, "RETRIEVAL_QUERY")
    results = col.query(
        query_embeddings=[query_vec],
        n_results=top_k,
        where=where_filter,
        include=["documents", "metadatas", "distances"],
    )

    docs = results.get("documents", [[]])[0]
    metas = results.get("metadatas", [[]])[0]
    dists = results.get("distances", [[]])[0]

    passed = []
    for text, meta, dist in zip(docs, metas, dists):
        similarity = 1.0 - dist
        if similarity >= SIMILARITY_THRESHOLD:
            passed.append((text, meta, round(similarity, 3)))
    return passed


async def answer_study_question(
    user_id: str, query: str, doc_id: Optional[str] = None
) -> dict:
    """Grounded RAG Q&A with inline citations and 55% guardrail."""
    matches = retrieve_chunks(user_id, query, doc_id=doc_id, top_k=3)
    if not matches:
        return {
            "answer": "I couldn't find relevant information in your uploaded study materials to answer that safely.",
            "citations": [],
            "grounded": False,
        }

    context_blocks = []
    citations = []
    for text, meta, sim in matches:
        tag = f"{meta['title']} | Chunk {meta['chunk_index'] + 1} (sim={sim})"
        citations.append(tag)
        context_blocks.append(f"[Source: {tag}]\n{text}")

    prompt = (
        "Answer the student's question using ONLY the context below. "
        "Cite sources inline like [Source: ...]. If the context is insufficient, say so.\n\n"
        f"CONTEXT:\n{chr(10).join(context_blocks)}\n\nQUESTION: {query}"
    )

    resp = await _generate_with_retry(
        contents=prompt,
        config=types.GenerateContentConfig(temperature=0.0, max_output_tokens=400),
    )
    in_tok, out_tok = _extract_tokens(resp)
    return {
        "answer": resp.text.strip(),
        "citations": citations,
        "grounded": True,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
    }


async def generate_practice_quiz(
    user_id: str, quiz_schema, doc_id: Optional[str] = None
):
    """Generate 3 structured MCQs grounded in the user's study material."""
    matches = retrieve_chunks(
        user_id, "key concepts definitions mechanisms architecture", doc_id=doc_id, top_k=4
    )
    if not matches:
        # Fallback: fetch any chunks belonging to this user
        col = get_chroma_collection()
        raw = col.get(
            where={"user_id": user_id} if not doc_id else {"$and": [{"user_id": user_id}, {"doc_id": doc_id}]},
            limit=4,
            include=["documents"],
        )
        docs = raw.get("documents") or []
    else:
        docs = [m[0] for m in matches]

    if not docs:
        raise ValueError("No study material found. Please upload or paste notes first.")

    prompt = (
        "Create exactly 3 multiple-choice questions (4 options each, 0-based correct_index) "
        "strictly based on these study notes:\n\n" + "\n---\n".join(docs)
    )
    resp = await _generate_with_retry(
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0.2,
            response_mime_type="application/json",
            response_schema=quiz_schema,
        ),
    )
    in_tok, out_tok = _extract_tokens(resp)
    return quiz_schema.model_validate_json(resp.text), in_tok, out_tok


class InterviewEvalSchema(BaseModel):
    score: int = Field(..., ge=1, le=10)
    feedback: str
    next_question: str


async def start_mock_interview(
    target_role: str, user_id: str, doc_id: Optional[str] = None
) -> Tuple[str, int, int]:
    """Generate the opening technical interview question."""
    context_hint = ""
    matches = retrieve_chunks(user_id, target_role, doc_id=doc_id, top_k=2)
    if matches:
        context_hint = "\nCandidate/Study Context:\n" + "\n".join(m[0] for m in matches)

    prompt = (
        f"You are a technical interviewer for the role: {target_role}.{context_hint}\n"
        "Ask ONE clear, realistic opening interview question (no preamble, just the question)."
    )
    resp = await _generate_with_retry(
        contents=prompt,
        config=types.GenerateContentConfig(temperature=0.4, max_output_tokens=150),
    )
    in_tok, out_tok = _extract_tokens(resp)
    return resp.text.strip(), in_tok, out_tok


async def evaluate_and_next_question(
    target_role: str,
    prior_turns: List[dict],
    current_question: str,
    user_answer: str,
) -> Tuple[InterviewEvalSchema, int, int]:
    """Grade the user's answer (1-10 + feedback) and generate an adaptive follow-up."""
    history_text = "\n".join(
        f"Q{t['turn_number']}: {t['question']} | Score: {t['score']}/10"
        for t in prior_turns[-3:]
        if t.get("score") is not None
    )
    prompt = (
        f"Role: {target_role}\n"
        f"Recent Turns:\n{history_text or 'None'}\n\n"
        f"Current Question: {current_question}\n"
        f"Candidate Answer: {user_answer}\n\n"
        "Grade the answer from 1 to 10, give concise constructive feedback (strength + 1 tip), "
        "and ask the next adaptive technical interview question."
    )
    resp = await _generate_with_retry(
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0.2,
            response_mime_type="application/json",
            response_schema=InterviewEvalSchema,
        ),
    )
    in_tok, out_tok = _extract_tokens(resp)
    return InterviewEvalSchema.model_validate_json(resp.text), in_tok, out_tok
