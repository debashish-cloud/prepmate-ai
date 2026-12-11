"use client";

import { useState, useEffect } from "react";

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

const SAMPLE_DOCS = [
  {
    id: "sample_rag",
    title: "RAG & FastAPI Study Notes",
    text:
      "FastAPI uses async/await and Python's asyncio event loop to handle concurrent I/O-bound " +
      "requests like calling LLM APIs without blocking other users. In RAG systems, a 55% cosine " +
      "similarity threshold rejects off-domain queries before generation to prevent hallucinations. " +
      "ChromaDB stores 768-dimensional embeddings from gemini-embedding-001 with metadata filtering.",
  },
  {
    id: "sample_jd",
    title: "Backend Python Engineer JD",
    text:
      "Role: Backend Python Engineer. Requirements: Build scalable REST APIs with FastAPI and Pydantic, " +
      "design relational schemas in SQLite or PostgreSQL, implement sliding-window rate limiting and " +
      "TTL caching, and integrate Gemini LLMs with structured JSON outputs and vector search.",
  },
];

export default function PrepMatePage() {
  const [session, setSession] = useState(null);
  const [emailInput, setEmailInput] = useState("");
  const [activeTab, setActiveTab] = useState("study");
  const [showMobileDocs, setShowMobileDocs] = useState(false);
  const [isBusy, setIsBusy] = useState(false);
  const [errorBanner, setErrorBanner] = useState("");

  const [docs, setDocs] = useState([]);
  const [selectedDocId, setSelectedDocId] = useState(null);
  const [pasteTitle, setPasteTitle] = useState("");
  const [pasteText, setPasteText] = useState("");
  const [showPasteBox, setShowPasteBox] = useState(false);

  const [studyMessages, setStudyMessages] = useState([
    {
      id: 1,
      role: "assistant",
      text: "Welcome to PrepMate AI! Load a sample note in the sidebar, then ask a question or generate 3 practice MCQs.",
      citations: [],
      grounded: null,
    },
  ]);
  const [studyInput, setStudyInput] = useState("");
  const [quizItems, setQuizItems] = useState([]);
  const [selectedAnswers, setSelectedAnswers] = useState({});

  const [targetRole, setTargetRole] = useState("Backend Python Engineer");
  const [interviewTurn, setInterviewTurn] = useState(null);
  const [answerInput, setAnswerInput] = useState("");

  const apiFetch = async (path, options = {}, tokenOverride = null) => {
    const token = tokenOverride ?? session?.token;
    const headers = { ...(options.headers || {}) };
    if (!(options.body instanceof FormData)) {
      headers["Content-Type"] = "application/json";
    }
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }

    const res = await fetch(`${API_BASE_URL}${path}`, { ...options, headers });
    const qUsed = res.headers.get("X-Quota-Used");
    const qLimit = res.headers.get("X-Quota-Limit");
    if (qUsed !== null && session) {
      const updated = {
        ...session,
        daily_requests_used: Number(qUsed),
        daily_limit: qLimit ? Number(qLimit) : session.daily_limit,
      };
      setSession(updated);
      window.localStorage.setItem("prepmate_session", JSON.stringify(updated));
    }
    if (res.status === 401) {
      window.localStorage.removeItem("prepmate_session");
      setSession(null);
      throw new Error("Session expired. Please sign in again.");
    }
    if (res.status === 429) {
      const retry = res.headers.get("Retry-After") || "a few";
      throw new Error(`Rate/quota limit reached. Please wait ${retry}s.`);
    }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `Request failed (${res.status})`);
    }
    return data;
  };

  const refreshDocs = async (tokenOverride = null) => {
    try {
      const data = await apiFetch("/documents", { method: "GET" }, tokenOverride);
      setDocs(data.documents || []);
      if (data.documents?.length && !selectedDocId) {
        setSelectedDocId(data.documents[0].doc_id);
      }
    } catch {
      // Ignore initial refresh error if backend is offline
    }
  };

  useEffect(() => {
    const saved = window.localStorage.getItem("prepmate_session");
    if (saved) {
      try {
        const parsed = JSON.parse(saved);
        setSession(parsed);
        refreshDocs(parsed.token);
      } catch {
        window.localStorage.removeItem("prepmate_session");
      }
    }
  }, []);

  const handleSignIn = async (e) => {
    e.preventDefault();
    setErrorBanner("");
    setIsBusy(true);
    try {
      const data = await apiFetch("/auth/session", {
        method: "POST",
        body: JSON.stringify({ email: emailInput.trim() }),
      });
      window.localStorage.setItem("prepmate_session", JSON.stringify(data));
      setSession(data);
      await refreshDocs(data.token);
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      setIsBusy(false);
    }
  };

  const handleSignOut = () => {
    window.localStorage.removeItem("prepmate_session");
    setSession(null);
    setDocs([]);
    setSelectedDocId(null);
    setInterviewTurn(null);
    setQuizItems([]);
  };

  const loadSampleDoc = async (sample) => {
    setErrorBanner("");
    setIsBusy(true);
    try {
      const res = await apiFetch("/ingest", {
        method: "POST",
        body: JSON.stringify({ title: sample.title, text: sample.text }),
      });
      await refreshDocs();
      setSelectedDocId(res.doc_id);
      setShowMobileDocs(false);
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      setIsBusy(false);
    }
  };

  const handlePdfUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file || isBusy) return;
    setErrorBanner("");
    setIsBusy(true);
    try {
      const formData = new FormData();
      formData.append("file", file);
      const res = await apiFetch("/ingest/pdf", {
        method: "POST",
        body: formData,
      });
      await refreshDocs();
      setSelectedDocId(res.doc_id);
      setShowMobileDocs(false);
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      e.target.value = "";
      setIsBusy(false);
    }
  };

  const handlePasteSubmit = async (e) => {
    e.preventDefault();
    if (!pasteTitle.trim() || pasteText.trim().length < 20 || isBusy) return;
    setErrorBanner("");
    setIsBusy(true);
    try {
      const res = await apiFetch("/ingest", {
        method: "POST",
        body: JSON.stringify({ title: pasteTitle.trim(), text: pasteText.trim() }),
      });
      await refreshDocs();
      setSelectedDocId(res.doc_id);
      setPasteTitle("");
      setPasteText("");
      setShowPasteBox(false);
      setShowMobileDocs(false);
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      setIsBusy(false);
    }
  };

  const handleStudyAsk = async (e) => {
    e.preventDefault();
    const q = studyInput.trim();
    if (!q || isBusy) return;
    setErrorBanner("");
    setStudyMessages((prev) => [...prev, { id: Date.now(), role: "user", text: q }]);
    setStudyInput("");
    setIsBusy(true);

    try {
      const data = await apiFetch("/study/ask", {
        method: "POST",
        body: JSON.stringify({ query: q, doc_id: selectedDocId }),
      });
      setStudyMessages((prev) => [
        ...prev,
        {
          id: Date.now() + 1,
          role: "assistant",
          text: data.answer,
          citations: data.citations || [],
          grounded: data.grounded,
        },
      ]);
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      setIsBusy(false);
    }
  };

  const handleGenerateQuiz = async () => {
    if (isBusy) return;
    setErrorBanner("");
    setIsBusy(true);
    setSelectedAnswers({});
    try {
      const data = await apiFetch("/study/quiz", {
        method: "POST",
        body: JSON.stringify({ doc_id: selectedDocId }),
      });
      setQuizItems(data.questions || []);
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      setIsBusy(false);
    }
  };

  const handleStartInterview = async () => {
    if (isBusy) return;
    setErrorBanner("");
    setIsBusy(true);
    try {
      const data = await apiFetch("/interview/start", {
        method: "POST",
        body: JSON.stringify({ target_role: targetRole, doc_id: selectedDocId }),
      });
      setInterviewTurn(data);
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      setIsBusy(false);
    }
  };

  const handleSubmitAnswer = async (e) => {
    e.preventDefault();
    if (!answerInput.trim() || !interviewTurn || isBusy) return;
    setErrorBanner("");
    setIsBusy(true);
    try {
      const data = await apiFetch("/interview/answer", {
        method: "POST",
        body: JSON.stringify({
          session_id: interviewTurn.session_id,
          answer: answerInput.trim(),
        }),
      });
      setInterviewTurn(data);
      setAnswerInput("");
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      setIsBusy(false);
    }
  };

  // ============================================================================
  // 1. LANDING PAGE (LOGGED OUT)
  // ============================================================================
  if (!session) {
    return (
      <main className="min-h-screen bg-slate-950 flex flex-col items-center justify-center px-4 py-12">
        <div className="max-w-2xl w-full text-center space-y-6">
          <span className="inline-block text-xs font-semibold tracking-wider uppercase px-3 py-1 rounded-full bg-sky-500/10 text-sky-400 border border-sky-500/30">
            AI Study & Interview Copilot
          </span>
          <h1 className="text-3xl sm:text-5xl font-bold text-white tracking-tight">
            Turn messy notes & JDs into{" "}
            <span className="text-sky-400">exam & interview readiness</span>.
          </h1>
          <p className="text-slate-400 text-sm sm:text-base max-w-xl mx-auto">
            Built for college students and IT professionals: get citation-backed RAG Q&A,
            instant practice MCQs, and adaptive mock interviews with real scoring.
          </p>

          {errorBanner && (
            <div className="max-w-md mx-auto p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-300">
              {errorBanner}
            </div>
          )}

          <form
            onSubmit={handleSignIn}
            className="flex flex-col sm:flex-row gap-3 max-w-md mx-auto pt-2"
          >
            <input
              type="email"
              required
              value={emailInput}
              onChange={(e) => setEmailInput(e.target.value)}
              placeholder="Enter your email to start..."
              className="flex-1 px-4 py-3 rounded-xl bg-slate-900 border border-slate-700 text-sm text-white placeholder-slate-500 focus:outline-none focus:border-sky-500"
            />
            <button
              type="submit"
              disabled={isBusy}
              className="px-5 py-3 rounded-xl bg-sky-500 hover:bg-sky-400 disabled:opacity-50 text-slate-950 font-semibold text-sm transition-colors"
            >
              {isBusy ? "Signing in..." : "Start Free"}
            </button>
          </form>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-6 text-left">
            <div className="p-4 rounded-xl bg-slate-900/80 border border-slate-800">
              <p className="text-sm font-semibold text-white">Grounded Study Q&A</p>
              <p className="text-xs text-slate-400 mt-1">
                Answers strictly from your notes with inline citations.
              </p>
            </div>
            <div className="p-4 rounded-xl bg-slate-900/80 border border-slate-800">
              <p className="text-sm font-semibold text-white">1-Click Practice MCQs</p>
              <p className="text-xs text-slate-400 mt-1">
                Generate structured quizzes from any uploaded material.
              </p>
            </div>
            <div className="p-4 rounded-xl bg-slate-900/80 border border-slate-800">
              <p className="text-sm font-semibold text-white">Adaptive Mock Interview</p>
              <p className="text-xs text-slate-400 mt-1">
                Get scored 1–10 with actionable tips and follow-up probes.
              </p>
            </div>
          </div>
        </div>
      </main>
    );
  }

  // ============================================================================
  // 2. DASHBOARD (LOGGED IN)
  // ============================================================================
  return (
    <div className="min-h-screen bg-slate-950 flex flex-col">
      <header className="px-4 sm:px-6 py-3 bg-slate-900 border-b border-slate-800 flex items-center justify-between gap-2">
        <div className="flex items-center gap-3">
          <div className="h-8 w-8 rounded-lg bg-sky-500/20 border border-sky-500/40 flex items-center justify-center text-sky-400 font-bold text-xs">
            PM
          </div>
          <span className="font-semibold text-white text-sm sm:text-base">PrepMate AI</span>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setShowMobileDocs((v) => !v)}
            className="md:hidden text-xs px-2.5 py-1.5 rounded-lg bg-slate-800 border border-slate-700 text-slate-200"
          >
            Docs ({docs.length})
          </button>
          <span
            className={`text-xs px-2.5 py-1 rounded-full border ${
              session.daily_requests_used >= session.daily_limit
                ? "bg-rose-500/10 text-rose-400 border-rose-500/30"
                : "bg-emerald-500/10 text-emerald-400 border-emerald-500/20"
            }`}
          >
            {session.daily_requests_used}/{session.daily_limit} today
          </span>
          <button
            type="button"
            onClick={handleSignOut}
            className="text-xs px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700"
          >
            Sign Out
          </button>
        </div>
      </header>

      <div className="flex-1 flex flex-col md:flex-row max-w-6xl w-full mx-auto">
        <aside
          className={`${
            showMobileDocs ? "block" : "hidden"
          } md:block w-full md:w-72 bg-slate-900/60 border-b md:border-b-0 md:border-r border-slate-800 p-4 space-y-4`}
        >
          <div>
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Knowledge Base
            </h2>
            <p className="text-xs text-slate-500 mt-1 truncate">{session.email}</p>
          </div>

          <div className="space-y-2">
            <label className="block w-full text-center cursor-pointer p-2.5 rounded-lg bg-sky-500/15 hover:bg-sky-500/25 border border-sky-500/40 text-xs font-medium text-sky-300 transition-colors">
              + Upload PDF (max 5MB)
              <input
                type="file"
                accept=".pdf"
                disabled={isBusy}
                onChange={handlePdfUpload}
                className="hidden"
              />
            </label>
            <button
              type="button"
              onClick={() => setShowPasteBox((v) => !v)}
              className="w-full p-2 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs text-slate-200"
            >
              {showPasteBox ? "Close Paste Box" : "+ Paste Notes / JD"}
            </button>
          </div>

          {showPasteBox && (
            <form onSubmit={handlePasteSubmit} className="space-y-2 p-2.5 rounded-lg bg-slate-950 border border-slate-800">
              <input
                type="text"
                required
                value={pasteTitle}
                onChange={(e) => setPasteTitle(e.target.value)}
                placeholder="Title (e.g. Resume or OS Notes)"
                className="w-full px-2.5 py-1.5 rounded bg-slate-900 border border-slate-700 text-xs text-white"
              />
              <textarea
                rows={4}
                required
                minLength={20}
                value={pasteText}
                onChange={(e) => setPasteText(e.target.value)}
                placeholder="Paste at least 20 characters..."
                className="w-full px-2.5 py-1.5 rounded bg-slate-900 border border-slate-700 text-xs text-white"
              />
              <button
                type="submit"
                disabled={isBusy}
                className="w-full py-1.5 rounded bg-sky-500 text-slate-950 font-semibold text-xs"
              >
                Index Text
              </button>
            </form>
          )}

          <div className="space-y-2">
            <p className="text-xs font-medium text-slate-300">1-Click Sample Material:</p>
            {SAMPLE_DOCS.map((sample) => (
              <button
                key={sample.id}
                type="button"
                disabled={isBusy}
                onClick={() => loadSampleDoc(sample)}
                className="w-full text-left p-2.5 rounded-lg bg-slate-800/80 hover:bg-slate-800 disabled:opacity-50 border border-slate-700 text-xs text-slate-200 transition-colors"
              >
                + {sample.title}
              </button>
            ))}
          </div>

          <div className="space-y-2 pt-2 border-t border-slate-800">
            <p className="text-xs font-medium text-slate-300">Indexed Docs ({docs.length})</p>
            {docs.length === 0 ? (
              <p className="text-xs text-slate-500">No docs loaded yet.</p>
            ) : (
              docs.map((d) => (
                <button
                  key={d.doc_id}
                  type="button"
                  onClick={() => setSelectedDocId(d.doc_id)}
                  className={`w-full text-left p-2.5 rounded-lg border text-xs ${
                    selectedDocId === d.doc_id
                      ? "bg-sky-500/15 border-sky-500/40 text-sky-300"
                      : "bg-slate-900 border-slate-800 text-slate-300"
                  }`}
                >
                  <div className="font-medium truncate">{d.title}</div>
                  <div className="text-[11px] text-slate-400">{d.chunk_count} chunks</div>
                </button>
              ))
            )}
          </div>
        </aside>

        <section className="flex-1 flex flex-col p-4 sm:p-6 space-y-4">
          {errorBanner && (
            <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-300">
              {errorBanner}
            </div>
          )}

          <div className="flex gap-2 border-b border-slate-800 pb-3">
            <button
              type="button"
              onClick={() => setActiveTab("study")}
              className={`px-4 py-2 rounded-xl text-xs sm:text-sm font-medium transition-colors ${
                activeTab === "study"
                  ? "bg-sky-500 text-slate-950"
                  : "bg-slate-900 text-slate-300 hover:bg-slate-800 border border-slate-800"
              }`}
            >
              Study Q&A & Quiz
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("interview")}
              className={`px-4 py-2 rounded-xl text-xs sm:text-sm font-medium transition-colors ${
                activeTab === "interview"
                  ? "bg-sky-500 text-slate-950"
                  : "bg-slate-900 text-slate-300 hover:bg-slate-800 border border-slate-800"
              }`}
            >
              Mock Interviewer
            </button>
          </div>

          {activeTab === "study" ? (
            <div className="flex-1 flex flex-col space-y-4">
              <div className="flex-1 space-y-3 overflow-y-auto max-h-[50vh] pr-1">
                {studyMessages.map((m) => (
                  <div
                    key={m.id}
                    className={`p-3.5 rounded-xl text-sm max-w-[90%] ${
                      m.role === "user"
                        ? "ml-auto bg-sky-500/20 border border-sky-500/30 text-sky-100"
                        : "bg-slate-900 border border-slate-800 text-slate-200"
                    }`}
                  >
                    {m.grounded === false && (
                      <span className="inline-block mb-1.5 text-[10px] px-2 py-0.5 rounded bg-amber-500/10 text-amber-300 border border-amber-500/30">
                        Not found in notes
                      </span>
                    )}
                    <p>{m.text}</p>
                    {m.citations?.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {m.citations.map((c, idx) => (
                          <span
                            key={idx}
                            className="text-[11px] px-2 py-0.5 rounded bg-slate-800 text-sky-300 border border-slate-700"
                          >
                            {c}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>

              {quizItems.length > 0 && (
                <div className="p-4 rounded-xl bg-slate-900 border border-slate-800 space-y-4">
                  <p className="text-xs font-semibold text-sky-400 uppercase">
                    Interactive Practice Quiz ({quizItems.length} MCQs)
                  </p>
                  {quizItems.map((q, qIdx) => {
                    const chosen = selectedAnswers[qIdx];
                    return (
                      <div key={qIdx} className="space-y-2 border-t border-slate-800 pt-3 first:border-t-0 first:pt-0">
                        <p className="text-sm font-medium text-white">
                          {qIdx + 1}. {q.question}
                        </p>
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                          {q.options.map((opt, oIdx) => {
                            const isPicked = chosen === oIdx;
                            const isCorrect = oIdx === q.correct_index;
                            let style = "bg-slate-950 border-slate-800 text-slate-300 hover:border-slate-600";
                            if (chosen !== undefined) {
                              if (isCorrect) style = "bg-emerald-500/15 border-emerald-500/50 text-emerald-300";
                              else if (isPicked) style = "bg-rose-500/15 border-rose-500/50 text-rose-300";
                            }
                            return (
                              <button
                                key={oIdx}
                                type="button"
                                onClick={() => setSelectedAnswers((prev) => ({ ...prev, [qIdx]: oIdx }))}
                                className={`text-left text-xs p-2.5 rounded-lg border transition-colors ${style}`}
                              >
                                {opt}
                              </button>
                            );
                          })}
                        </div>
                        {chosen !== undefined && (
                          <p className="text-xs text-slate-400">{q.explanation}</p>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}

              <div className="space-y-2">
                <button
                  type="button"
                  disabled={isBusy || docs.length === 0}
                  onClick={handleGenerateQuiz}
                  className="text-xs px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-sky-300 border border-slate-700"
                >
                  {isBusy ? "Working..." : "Generate 3 Practice MCQs"}
                </button>
                <form onSubmit={handleStudyAsk} className="flex gap-2">
                  <input
                    type="text"
                    value={studyInput}
                    onChange={(e) => setStudyInput(e.target.value)}
                    placeholder="Ask a question about your notes..."
                    className="flex-1 px-4 py-2.5 rounded-xl bg-slate-900 border border-slate-700 text-sm text-white placeholder-slate-500 focus:outline-none focus:border-sky-500"
                  />
                  <button
                    type="submit"
                    disabled={isBusy}
                    className="px-4 py-2.5 rounded-xl bg-sky-500 hover:bg-sky-400 disabled:opacity-50 text-slate-950 font-semibold text-sm"
                  >
                    Ask
                  </button>
                </form>
              </div>
            </div>
          ) : (
            <div className="space-y-4">
              <div className="flex flex-col sm:flex-row gap-2">
                <input
                  type="text"
                  value={targetRole}
                  onChange={(e) => setTargetRole(e.target.value)}
                  placeholder="Target role (e.g. Backend Python Engineer)"
                  className="flex-1 px-4 py-2.5 rounded-xl bg-slate-900 border border-slate-700 text-sm text-white"
                />
                <button
                  type="button"
                  disabled={isBusy}
                  onClick={handleStartInterview}
                  className="px-4 py-2.5 rounded-xl bg-sky-500 hover:bg-sky-400 disabled:opacity-50 text-slate-950 font-semibold text-sm"
                >
                  {isBusy ? "Starting..." : interviewTurn ? "Restart Interview" : "Start Interview"}
                </button>
              </div>

              {interviewTurn && (
                <div className="space-y-4 p-4 rounded-xl bg-slate-900 border border-slate-800">
                  {interviewTurn.last_score !== null && (
                    <div className="p-3 rounded-lg bg-emerald-500/10 border border-emerald-500/20 text-xs text-emerald-300">
                      <strong>Last Score: {interviewTurn.last_score}/10</strong> — {interviewTurn.last_feedback}
                    </div>
                  )}
                  <div>
                    <span className="text-xs text-sky-400 font-semibold uppercase">
                      Question #{interviewTurn.turn_number}
                    </span>
                    <p className="text-sm text-white mt-1">{interviewTurn.question}</p>
                  </div>
                  <form onSubmit={handleSubmitAnswer} className="space-y-2">
                    <textarea
                      rows={4}
                      value={answerInput}
                      onChange={(e) => setAnswerInput(e.target.value)}
                      placeholder="Type your interview answer..."
                      className="w-full p-3 rounded-xl bg-slate-950 border border-slate-700 text-sm text-white placeholder-slate-500 focus:outline-none focus:border-sky-500"
                    />
                    <button
                      type="submit"
                      disabled={isBusy}
                      className="px-4 py-2 rounded-xl bg-sky-500 hover:bg-sky-400 disabled:opacity-50 text-slate-950 font-semibold text-sm"
                    >
                      {isBusy ? "Grading..." : "Submit Answer"}
                    </button>
                  </form>
                </div>
              )}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
