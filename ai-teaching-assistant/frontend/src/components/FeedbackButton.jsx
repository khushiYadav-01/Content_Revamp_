/**
 * src/components/FeedbackButton.jsx
 * Works for both matched (UUID conceptId) and fallback (no conceptId) cards.
 * POST /api/feedback → Vite proxy strips /api → backend POST /feedback
 */

import { useState } from "react";

export default function FeedbackButton({
  conceptId,
  transcriptSnippet = "",
  onFeedback,
}) {
  const [submitted, setSubmitted] = useState(null);  // "correct" | "wrong" | null
  const [loading,   setLoading]   = useState(false);
  const [error,     setError]     = useState(null);

  // Pass the real UUID for matched cards, null for fallback cards.
  // Backend accepts null (stored as NULL in feedback_logs.shown_concept_id).
  const effectiveId = conceptId || null;

  async function sendFeedback(wasCorrect) {
    if (submitted || loading) return;
    setLoading(true);
    setError(null);
    try {
      const res = await fetch("/api/feedback", {
        method:  "POST",
        headers: { "Content-Type": "application/json" },
        body:    JSON.stringify({
          transcript_snippet: transcriptSnippet || "",
          shown_concept_id:   effectiveId,   // null for fallback cards — backend stores as NULL
          was_correct:        wasCorrect,
        }),
      });
      if (!res.ok) {
        const text = await res.text().catch(() => res.statusText);
        throw new Error("HTTP " + res.status + ": " + text);
      }
      setSubmitted(wasCorrect ? "correct" : "wrong");
      onFeedback?.({ conceptId: effectiveId, wasCorrect });
    } catch (err) {
      console.error("[FeedbackButton]", err);
      setError("Could not save — try again");
    } finally {
      setLoading(false);
    }
  }

  if (submitted) {
    return (
      <span
        className={`text-xs font-medium px-2 py-1 rounded-full ${
          submitted === "correct"
            ? "bg-emerald-100 text-emerald-700"
            : "bg-red-100 text-red-700"
        }`}
      >
        {submitted === "correct" ? "✓ Logged as Correct" : "✗ Logged as Wrong"}
      </span>
    );
  }

  return (
    <div className="flex flex-col items-end gap-1">
      <div className="flex gap-2" role="group" aria-label="Concept feedback">
        <button
          onClick={() => sendFeedback(true)}
          disabled={loading}
          className="text-xs px-3 py-1 rounded-full border border-emerald-400 text-emerald-700
                     hover:bg-emerald-50 active:bg-emerald-100 transition-colors
                     disabled:opacity-50 disabled:cursor-not-allowed"
          aria-label="Mark this concept as correct"
        >
          {loading ? "Saving..." : "✓ Correct"}
        </button>
        <button
          onClick={() => sendFeedback(false)}
          disabled={loading}
          className="text-xs px-3 py-1 rounded-full border border-red-400 text-red-700
                     hover:bg-red-50 active:bg-red-100 transition-colors
                     disabled:opacity-50 disabled:cursor-not-allowed"
          aria-label="Mark this concept as wrong"
        >
          {loading ? "Saving..." : "✗ Wrong"}
        </button>
      </div>
      {error && <span className="text-xs text-red-500 mt-1">{error}</span>}
    </div>
  );
}
