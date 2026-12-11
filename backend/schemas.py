"""
Pydantic API schemas for PrepMate AI.
"""

from typing import List, Optional
from pydantic import BaseModel, Field, field_validator


class HealthResponse(BaseModel):
    status: str
    app: str
    tables: List[str]
    db_storage_bytes: int


class SessionRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=120)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, val: str) -> str:
        cleaned = val.strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError("Please enter a valid email address.")
        return cleaned


class SessionResponse(BaseModel):
    user_id: str
    email: str
    token: str
    daily_requests_used: int
    daily_limit: int


def _strip_non_blank(val: str) -> str:
    cleaned = val.strip()
    if not cleaned:
        raise ValueError("Field cannot be blank or whitespace only.")
    return cleaned


class StudyAskRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    doc_id: Optional[str] = None

    @field_validator("query")
    @classmethod
    def check_query(cls, val: str) -> str:
        return _strip_non_blank(val)


class IngestTextRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    text: str = Field(..., min_length=20, max_length=50000)


class IngestResponse(BaseModel):
    doc_id: str
    title: str
    chunk_count: int


class QuizRequest(BaseModel):
    doc_id: Optional[str] = None


class StudyAskResponse(BaseModel):
    answer: str
    citations: List[str]
    grounded: bool


class MCQItem(BaseModel):
    question: str
    options: List[str]
    correct_index: int
    explanation: str


class QuizResponse(BaseModel):
    questions: List[MCQItem]


class InterviewStartRequest(BaseModel):
    target_role: str = Field(..., min_length=2, max_length=120)
    doc_id: Optional[str] = None


class InterviewAnswerRequest(BaseModel):
    session_id: str
    answer: str = Field(..., min_length=1, max_length=3000)

    @field_validator("answer")
    @classmethod
    def check_answer(cls, val: str) -> str:
        return _strip_non_blank(val)


class InterviewTurnResponse(BaseModel):
    session_id: str
    turn_number: int
    question: str
    last_score: Optional[int] = None
    last_feedback: Optional[str] = None
