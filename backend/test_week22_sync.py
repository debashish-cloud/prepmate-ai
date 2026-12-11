"""
================================================================================
Day 110 (MVP-05): Week 22 End-to-End Integration Sync Test
================================================================================
Runs inside an isolated temporary directory so it never touches your real
`prepmate.db` or `chroma_data/`.
================================================================================
"""

import os
import tempfile
from pathlib import Path
from dotenv import load_dotenv, find_dotenv

load_dotenv(find_dotenv())

# Point SQLite & ChromaDB to a temporary directory BEFORE importing app
_tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["PREPMATE_DB_PATH"] = str(Path(_tmp_dir.name) / "test_prepmate.db")
os.environ["PREPMATE_CHROMA_DIR"] = str(Path(_tmp_dir.name) / "test_chroma")

from fastapi.testclient import TestClient
from main import app


def run_week22_sync():
    print("=" * 75)
    print("🧪 DAY 110 (MVP-05): WEEK 22 INTEGRATION SYNC TEST")
    print("=" * 75)

    mock_notes = (
        "TCP uses a three-way handshake (SYN, SYN-ACK, ACK) to establish a reliable "
        "connection before transmitting packets. HTTP is stateless, so web apps use "
        "signed tokens or cookies to preserve user identity across requests."
    )

    with TestClient(app) as tc:
        # 1. Health & 5-table check
        h = tc.get("/health")
        assert h.status_code == 200
        assert len(h.json()["tables"]) == 5
        print("✅ 1. /health OK (5 SQLite tables ready)")

        # 2. Auth Session
        s1 = tc.post("/auth/session", json={"email": "student@university.edu"})
        assert s1.status_code == 200
        u1_hdr = {"Authorization": f"Bearer {s1.json()['token']}"}
        print(f"✅ 2. /auth/session OK (user={s1.json()['user_id']})")

        # 3. Ingest Mock Notes
        ing = tc.post(
            "/ingest",
            json={"title": "Networking_101", "text": mock_notes},
            headers=u1_hdr,
        )
        assert ing.status_code == 200
        doc_id = ing.json()["doc_id"]
        assert ing.json()["chunk_count"] >= 1
        print(f"✅ 3. /ingest OK (doc_id={doc_id}, chunks={ing.json()['chunk_count']})")

        # 4. Grounded Study Q&A + Off-topic Guardrail
        ask_ok = tc.post(
            "/study/ask",
            json={"query": "What steps are in the TCP three-way handshake?", "doc_id": doc_id},
            headers=u1_hdr,
        )
        assert ask_ok.status_code == 200
        assert ask_ok.json()["grounded"] is True
        assert len(ask_ok.json()["citations"]) >= 1
        print("✅ 4a. /study/ask (In-domain) OK -> grounded=True with citations")

        ask_off = tc.post(
            "/study/ask",
            json={"query": "Who won the 2022 FIFA World Cup?", "doc_id": doc_id},
            headers=u1_hdr,
        )
        assert ask_off.status_code == 200
        assert ask_off.json()["grounded"] is False
        print("✅ 4b. /study/ask (Off-topic) OK -> grounded=False (guardrail held)")

        # 5. Structured Quiz Generation
        quiz = tc.post("/study/quiz", json={"doc_id": doc_id}, headers=u1_hdr)
        assert quiz.status_code == 200
        qs = quiz.json()["questions"]
        assert len(qs) == 3
        for q in qs:
            assert len(q["options"]) == 4
            assert 0 <= q["correct_index"] < 4
        print("✅ 5. /study/quiz OK (3 valid 4-option MCQs)")

        # 6. Mock Interview Start + Answer Scoring
        iv1 = tc.post(
            "/interview/start",
            json={"target_role": "Network Software Intern", "doc_id": doc_id},
            headers=u1_hdr,
        )
        assert iv1.status_code == 200
        sess_id = iv1.json()["session_id"]

        iv2 = tc.post(
            "/interview/answer",
            json={
                "session_id": sess_id,
                "answer": "TCP uses SYN, SYN-ACK, and ACK to synchronize sequence numbers before data flows.",
            },
            headers=u1_hdr,
        )
        assert iv2.status_code == 200
        assert 1 <= iv2.json()["last_score"] <= 10
        assert len(iv2.json()["question"]) > 5
        print(f"✅ 6. /interview/* OK (Score={iv2.json()['last_score']}/10 + follow-up generated)")

        # 7. Cross-User Isolation Check
        s2 = tc.post("/auth/session", json={"email": "other@company.com"}).json()
        u2_hdr = {"Authorization": f"Bearer {s2['token']}"}
        hijack = tc.post(
            "/interview/answer",
            json={"session_id": sess_id, "answer": "hijack"},
            headers=u2_hdr,
        )
        assert hijack.status_code == 404
        print("✅ 7. Multi-tenant isolation OK (User 2 blocked with 404)")

    print("=" * 75)
    print("🎉 ALL 7 WEEK-22 INTEGRATION CHECKS PASSED!")
    print("=" * 75)


if __name__ == "__main__":
    try:
        run_week22_sync()
    finally:
        _tmp_dir.cleanup()
