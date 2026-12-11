"""
================================================================================
Day 106 (MVP-01): PrepMate AI — Backend Database Models & API Foundation
================================================================================
"""

import os
import sys
import json
import uuid
import math
import time
import logging
from collections import deque
from datetime import date
from contextlib import asynccontextmanager
from typing import Deque, Dict, Tuple
from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv, find_dotenv

from auth import create_session_token, get_current_user
from database import get_connection, init_db, get_db_summary, log_usage
from schemas import (
    HealthResponse,
    IngestResponse,
    IngestTextRequest,
    InterviewAnswerRequest,
    InterviewStartRequest,
    InterviewTurnResponse,
    QuizRequest,
    QuizResponse,
    SessionRequest,
    SessionResponse,
    StudyAskRequest,
    StudyAskResponse,
)
from agent_engine import (
    answer_study_question,
    evaluate_and_next_question,
    extract_pdf_text,
    generate_practice_quiz,
    ingest_document,
    start_mock_interview,
)

load_dotenv(find_dotenv())

raw_origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:3000")
ALLOWED_ORIGINS = [o.strip() for o in raw_origins.split(",") if o.strip()]

logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
logger = logging.getLogger("prepmate_backend")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    logger.info(json.dumps({"level": "INFO", "event": "db_initialized"}))
    yield


app = FastAPI(
    title="PrepMate AI Backend",
    description="AI Study & Technical Interview Copilot",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Quota-Used", "X-Quota-Limit", "Retry-After", "X-Request-ID"],
)


class SlidingWindowRateLimiter:
    def __init__(self, max_requests: int = 10, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window = window_seconds
        self.requests_by_ip: Dict[str, Deque[float]] = {}

    def check(self, client_ip: str) -> Tuple[bool, int]:
        now = time.time()
        timestamps = self.requests_by_ip.setdefault(client_ip, deque())
        cutoff = now - self.window
        while timestamps and timestamps[0] <= cutoff:
            timestamps.popleft()
        if len(timestamps) >= self.max_requests:
            retry_after = max(1, math.ceil(self.window - (now - timestamps[0])))
            return False, retry_after
        timestamps.append(now)
        return True, 0


rate_limiter = SlidingWindowRateLimiter(max_requests=10, window_seconds=60)


def _get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    req_id = uuid.uuid4().hex[:8]
    t0 = time.perf_counter()
    response = await call_next(request)
    latency_ms = round((time.perf_counter() - t0) * 1000, 2)
    status = response.status_code
    log_fn = logger.warning if status >= 400 else logger.info
    log_fn(json.dumps({
        "level": "WARNING" if status >= 400 else "INFO",
        "req_id": req_id,
        "method": request.method,
        "path": request.url.path,
        "status": status,
        "latency_ms": latency_ms,
    }))
    response.headers["X-Request-ID"] = req_id
    return response


@app.get("/health", response_model=HealthResponse)
async def health():
    summary = get_db_summary()
    return HealthResponse(
        status="healthy",
        app="PrepMate AI",
        tables=summary["tables"],
        db_storage_bytes=summary["db_storage_bytes"],
    )


@app.get("/metrics/cost")
async def metrics_cost():
    return get_db_summary()


DAILY_QUOTA_LIMIT = int(os.getenv("DAILY_QUOTA_LIMIT", "20"))


async def enforce_limits(
    request: Request,
    user_id: str = Depends(get_current_user),
) -> str:
    """Check per-IP burst rate limit and per-user daily SQLite quota (does not charge yet)."""
    allowed, retry_after = rate_limiter.check(_get_client_ip(request))
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Too many requests. Please wait {retry_after}s.",
            headers={"Retry-After": str(retry_after)},
        )

    today = date.today().isoformat()
    with get_connection() as conn:
        row = conn.execute(
            "SELECT daily_requests_used, quota_reset_date FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=401, detail="User account not found.")

        used = row["daily_requests_used"] if row["quota_reset_date"] == today else 0
        if row["quota_reset_date"] != today:
            conn.execute(
                "UPDATE users SET daily_requests_used = 0, quota_reset_date = ? WHERE id = ?",
                (today, user_id),
            )
        if used >= DAILY_QUOTA_LIMIT:
            raise HTTPException(
                status_code=429,
                detail=f"Daily free quota ({DAILY_QUOTA_LIMIT}/{DAILY_QUOTA_LIMIT}) reached. Resets tomorrow.",
            )

    return user_id


def consume_quota(user_id: str, response: Response):
    """Charge 1 daily request after validation succeeds and attach quota headers."""
    today = date.today().isoformat()
    with get_connection() as conn:
        conn.execute(
            "UPDATE users SET daily_requests_used = daily_requests_used + 1, quota_reset_date = ? WHERE id = ?",
            (today, user_id),
        )
        new_used = conn.execute(
            "SELECT daily_requests_used FROM users WHERE id = ?", (user_id,)
        ).fetchone()[0]
    response.headers["X-Quota-Used"] = str(new_used)
    response.headers["X-Quota-Limit"] = str(DAILY_QUOTA_LIMIT)


@app.post("/auth/session", response_model=SessionResponse)
async def create_or_get_session(payload: SessionRequest):
    """Find or create a user by email and return an HMAC-signed session token."""
    today = date.today().isoformat()
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE email = ?", (payload.email,)
        ).fetchone()
        if row:
            user_id = row["id"]
            used = row["daily_requests_used"] if row["quota_reset_date"] == today else 0
            if row["quota_reset_date"] != today:
                conn.execute(
                    "UPDATE users SET daily_requests_used = 0, quota_reset_date = ? WHERE id = ?",
                    (today, user_id),
                )
        else:
            user_id = f"usr_{uuid.uuid4().hex[:12]}"
            used = 0
            conn.execute(
                """
                INSERT INTO users (id, email, daily_requests_used, quota_reset_date, created_at)
                VALUES (?, ?, 0, ?, ?)
                """,
                (user_id, payload.email, today, time.time()),
            )

    return SessionResponse(
        user_id=user_id,
        email=payload.email,
        token=create_session_token(user_id),
        daily_requests_used=used,
        daily_limit=DAILY_QUOTA_LIMIT,
    )


@app.get("/documents")
async def list_documents(user_id: str = Depends(get_current_user)):
    """Return all indexed documents owned by the signed-in user."""
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT id AS doc_id, title, chunk_count, created_at FROM documents WHERE user_id = ? ORDER BY created_at DESC",
            (user_id,),
        ).fetchall()
    return {"documents": [dict(r) for r in rows]}


@app.post("/ingest", response_model=IngestResponse)
async def ingest_text_endpoint(
    payload: IngestTextRequest,
    response: Response,
    user_id: str = Depends(enforce_limits),
):
    doc_id = uuid.uuid4().hex[:12]
    chunks = ingest_document(user_id, doc_id, payload.title, payload.text)
    if chunks == 0:
        raise HTTPException(status_code=400, detail="No text content to index.")

    with get_connection() as conn:
        conn.execute(
            "INSERT INTO documents (id, user_id, title, chunk_count, created_at) VALUES (?, ?, ?, ?, ?)",
            (doc_id, user_id, payload.title, chunks, time.time()),
        )
    consume_quota(user_id, response)
    return IngestResponse(doc_id=doc_id, title=payload.title, chunk_count=chunks)


@app.post("/ingest/pdf", response_model=IngestResponse)
async def ingest_pdf_endpoint(
    response: Response,
    file: UploadFile = File(...),
    user_id: str = Depends(enforce_limits),
):
    filename = file.filename or "uploaded.pdf"
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only .pdf files are supported.")
    raw_bytes = await file.read()
    if len(raw_bytes) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="PDF file must be under 5 MB.")

    text = extract_pdf_text(raw_bytes)
    if len(text) < 20:
        raise HTTPException(status_code=400, detail="Could not extract readable text from PDF.")

    doc_id = uuid.uuid4().hex[:12]
    chunks = ingest_document(user_id, doc_id, filename, text)
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO documents (id, user_id, title, chunk_count, created_at) VALUES (?, ?, ?, ?, ?)",
            (doc_id, user_id, filename, chunks, time.time()),
        )
    consume_quota(user_id, response)
    return IngestResponse(doc_id=doc_id, title=filename, chunk_count=chunks)


@app.post("/study/ask", response_model=StudyAskResponse)
async def study_ask_endpoint(
    payload: StudyAskRequest,
    response: Response,
    user_id: str = Depends(enforce_limits),
):
    result = await answer_study_question(user_id, payload.query, doc_id=payload.doc_id)
    log_usage(user_id, "/study/ask", result.get("input_tokens", 0), result.get("output_tokens", 0))
    consume_quota(user_id, response)
    return StudyAskResponse(
        answer=result["answer"],
        citations=result["citations"],
        grounded=result["grounded"],
    )


@app.post("/study/quiz", response_model=QuizResponse)
async def study_quiz_endpoint(
    payload: QuizRequest,
    response: Response,
    user_id: str = Depends(enforce_limits),
):
    try:
        quiz, in_tok, out_tok = await generate_practice_quiz(user_id, QuizResponse, doc_id=payload.doc_id)
        log_usage(user_id, "/study/quiz", in_tok, out_tok)
        consume_quota(user_id, response)
        return quiz
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/interview/start", response_model=InterviewTurnResponse)
async def interview_start_endpoint(
    payload: InterviewStartRequest,
    response: Response,
    user_id: str = Depends(enforce_limits),
):
    session_id = uuid.uuid4().hex[:12]
    first_q, in_tok, out_tok = await start_mock_interview(
        payload.target_role, user_id, doc_id=payload.doc_id
    )
    log_usage(user_id, "/interview/start", in_tok, out_tok)

    with get_connection() as conn:
        conn.execute(
            "INSERT INTO interview_sessions (id, user_id, doc_id, target_role, created_at) VALUES (?, ?, ?, ?, ?)",
            (session_id, user_id, payload.doc_id, payload.target_role, time.time()),
        )
        conn.execute(
            "INSERT INTO interview_turns (session_id, turn_number, question) VALUES (?, 1, ?)",
            (session_id, first_q),
        )
    consume_quota(user_id, response)
    return InterviewTurnResponse(session_id=session_id, turn_number=1, question=first_q)


@app.post("/interview/answer", response_model=InterviewTurnResponse)
async def interview_answer_endpoint(
    payload: InterviewAnswerRequest,
    response: Response,
    user_id: str = Depends(enforce_limits),
):
    with get_connection() as conn:
        session = conn.execute(
            "SELECT * FROM interview_sessions WHERE id = ? AND user_id = ?",
            (payload.session_id, user_id),
        ).fetchone()
        if not session:
            raise HTTPException(status_code=404, detail="Interview session not found.")

        turns = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM interview_turns WHERE session_id = ? ORDER BY turn_number ASC",
                (payload.session_id,),
            ).fetchall()
        ]
    current_turn = turns[-1]
    eval_res, in_tok, out_tok = await evaluate_and_next_question(
        target_role=session["target_role"],
        prior_turns=turns[:-1],
        current_question=current_turn["question"],
        user_answer=payload.answer,
    )
    log_usage(user_id, "/interview/answer", in_tok, out_tok)

    next_turn_num = current_turn["turn_number"] + 1
    with get_connection() as conn:
        conn.execute(
            "UPDATE interview_turns SET user_answer = ?, score = ?, feedback = ? WHERE id = ?",
            (payload.answer, eval_res.score, eval_res.feedback, current_turn["id"]),
        )
        conn.execute(
            "INSERT INTO interview_turns (session_id, turn_number, question) VALUES (?, ?, ?)",
            (payload.session_id, next_turn_num, eval_res.next_question),
        )

    consume_quota(user_id, response)
    return InterviewTurnResponse(
        session_id=payload.session_id,
        turn_number=next_turn_num,
        question=eval_res.next_question,
        last_score=eval_res.score,
        last_feedback=eval_res.feedback,
    )


if __name__ == "__main__":
    from fastapi.testclient import TestClient

    print("=" * 75)
    print("🔐 DAY 108 (MVP-03): AUTHENTICATION & MULTI-TENANT ISOLATION CHECK")
    print("=" * 75)
    alice_notes = (
        "Project Phoenix uses a custom Redis rate limiter with a 50ms timeout "
        "and stores encrypted audit logs in us-east-1."
    )

    with TestClient(app) as tc:
        # 1. Unauthenticated & tampered requests must fail with 401
        r_no_auth = tc.post("/study/ask", json={"query": "What is Project Phoenix?"})
        r_bad_tok = tc.post(
            "/study/ask",
            json={"query": "What is Project Phoenix?"},
            headers={"Authorization": "Bearer usr_fake.badsignature"},
        )
        print(f"1️⃣ No Auth -> {r_no_auth.status_code} | Tampered Token -> {r_bad_tok.status_code}")

        # 2. Alice & Bob sign in
        alice = tc.post("/auth/session", json={"email": "alice@college.edu"}).json()
        bob = tc.post("/auth/session", json={"email": "bob@tech.io"}).json()
        alice_hdr = {"Authorization": f"Bearer {alice['token']}"}
        bob_hdr = {"Authorization": f"Bearer {bob['token']}"}
        print(f"2️⃣ Alice={alice['user_id']} | Bob={bob['user_id']}")

        # 3. Alice ingests private notes & queries them
        ing = tc.post("/ingest", json={"title": "Phoenix_Secret", "text": alice_notes}, headers=alice_hdr).json()
        a_ask = tc.post("/study/ask", json={"query": "What timeout does Project Phoenix use?"}, headers=alice_hdr).json()
        print(f"3️⃣ Alice asks own notes (Grounded={a_ask['grounded']}): {a_ask['answer'][:90]}...")

        # 4. Bob asks the exact same question -> MUST NOT see Alice's notes!
        b_ask = tc.post("/study/ask", json={"query": "What timeout does Project Phoenix use?"}, headers=bob_hdr).json()
        print(f"4️⃣ Bob asks same question (Grounded={b_ask['grounded']}): {b_ask['answer'][:90]}...")

        # 5. Alice starts interview; Bob tries to hijack Alice's session_id -> 404!
        iv = tc.post("/interview/start", json={"target_role": "Backend Engineer"}, headers=alice_hdr).json()
        hijack = tc.post("/interview/answer", json={"session_id": iv["session_id"], "answer": "hack"}, headers=bob_hdr)
        print(f"5️⃣ Bob hijack Alice's interview session -> Status {hijack.status_code}")
    print("=" * 75)
