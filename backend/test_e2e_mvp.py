"""
================================================================================
Day 114 (MVP-09): Comprehensive E2E System Test Suite for PrepMate AI
================================================================================
Tests happy paths + edge cases in an isolated temporary directory:
- Blank query rejection (422) without burning quota
- Invalid file upload rejection (400)
- Document listing (GET /documents)
- Grounded RAG Q&A + 3-MCQ Quiz + Mock Interview scoring
- Persistent usage_logs telemetry (GET /metrics/cost)
- Daily quota enforcement (429 when DAILY_QUOTA_LIMIT is reached)
================================================================================
"""

import os
import tempfile
from pathlib import Path
from dotenv import load_dotenv, find_dotenv

load_dotenv(find_dotenv())

_tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["PREPMATE_DB_PATH"] = str(Path(_tmp_dir.name) / "e2e_prepmate.db")
os.environ["PREPMATE_CHROMA_DIR"] = str(Path(_tmp_dir.name) / "e2e_chroma")
os.environ["DAILY_QUOTA_LIMIT"] = "4"

from fastapi.testclient import TestClient
from main import app


def run_e2e_suite():
    print("=" * 75)
    print("🧪 DAY 114 (MVP-09): PREPMATE AI FULL E2E SYSTEM TEST")
    print("=" * 75)

    notes = (
        "SQLite enforces foreign keys only when PRAGMA foreign_keys = ON is executed. "
        "FastAPI Depends() runs security and quota guards before the route handler."
    )

    with TestClient(app) as tc:
        # 1. Health
        assert tc.get("/health").status_code == 200
        print("✅ 1. /health OK")

        # 2. Auth
        sess = tc.post("/auth/session", json={"email": "e2e@prepmate.ai"}).json()
        hdr = {"Authorization": f"Bearer {sess['token']}"}
        assert sess["daily_limit"] == 4
        print(f"✅ 2. /auth/session OK (limit={sess['daily_limit']})")

        # 3. Blank query -> 422 (must NOT burn quota)
        r_blank = tc.post("/study/ask", json={"query": "   "}, headers=hdr)
        assert r_blank.status_code == 422
        print("✅ 3. Blank query rejected with 422 (quota preserved)")

        # 4. Bad file upload -> 400 (must NOT burn quota)
        r_bad_pdf = tc.post(
            "/ingest/pdf",
            files={"file": ("notes.txt", b"not a pdf", "text/plain")},
            headers=hdr,
        )
        assert r_bad_pdf.status_code == 400
        print("✅ 4. Non-PDF upload rejected with 400 (quota preserved)")

        # 5. Ingest + GET /documents (#1)
        ing = tc.post("/ingest", json={"title": "SQLite_Notes", "text": notes}, headers=hdr)
        assert ing.status_code == 200
        assert ing.headers.get("X-Quota-Used") == "1", f"Expected '1', got {ing.headers.get('X-Quota-Used')!r}"
        doc_id = ing.json()["doc_id"]

        docs = tc.get("/documents", headers=hdr)
        assert docs.status_code == 200
        assert len(docs.json()["documents"]) == 1
        print("✅ 5. /ingest + GET /documents OK (X-Quota-Used=1)")

        # 6. Grounded Study Q&A (#2)
        ask = tc.post(
            "/study/ask",
            json={"query": "How does SQLite enforce foreign keys?", "doc_id": doc_id},
            headers=hdr,
        )
        assert ask.status_code == 200
        assert ask.json()["grounded"] is True
        assert ask.headers.get("X-Quota-Used") == "2"
        print("✅ 6. /study/ask OK (Grounded=True, X-Quota-Used=2)")

        # 7. Practice Quiz (#3) & Mock Interview Start (#4 — hits daily limit of 4)
        quiz = tc.post("/study/quiz", json={"doc_id": doc_id}, headers=hdr)
        assert quiz.status_code == 200
        assert quiz.headers.get("X-Quota-Used") == "3"

        iv = tc.post(
            "/interview/start",
            json={"target_role": "Backend Engineer", "doc_id": doc_id},
            headers=hdr,
        )
        assert iv.status_code == 200
        assert iv.headers.get("X-Quota-Used") == "4"
        print("✅ 7. /study/quiz & /interview/start OK (X-Quota-Used=4/4)")

        # 8. 5th AI request MUST be blocked by Daily Quota (429)!
        blocked = tc.post(
            "/study/quiz",
            json={"doc_id": doc_id},
            headers=hdr,
        )
        assert blocked.status_code == 429
        assert "Daily free quota" in blocked.json()["detail"]
        print("✅ 8. Daily quota enforcement OK (5th request -> 429)")

        # 9. Verify persistent usage_logs telemetry
        metrics = tc.get("/metrics/cost").json()
        total_tokens = metrics["total_input_tokens"] + metrics["total_output_tokens"]
        assert metrics["total_logged_requests"] >= 2
        assert total_tokens > 0
        assert metrics["total_llm_cost_usd"] > 0
        print(f"✅ 9. /metrics/cost OK (tokens={total_tokens}, cost=${metrics['total_llm_cost_usd']})")

    print("=" * 75)
    print("🎉 ALL 9 E2E SYSTEM CHECKS PASSED! READY FOR DAY 115 DEPLOYMENT!")
    print("=" * 75)


if __name__ == "__main__":
    try:
        run_e2e_suite()
    finally:
        _tmp_dir.cleanup()
