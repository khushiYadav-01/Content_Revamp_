/**
 * src/pages/Review.jsx — Content Team Review Screen
 * ───────────────────────────────────────────────────
 * Shows pending visual assets for a chapter.
 * Content team can Keep ✓ or Reject ✗ each image,
 * add a reject reason, and suggest a visual type.
 *
 * URL: /review?subject=History&chapter=Gandhian+Era+First+Phase
 */

import { useState, useEffect, useCallback } from "react";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "";

const TYPE_OPTIONS = ["image", "map", "portrait", "timeline", "diagram", "photo"];

export default function ReviewPage() {
  const params  = new URLSearchParams(window.location.search);
  const subject = params.get("subject") || "";
  const chapter = params.get("chapter") || "";

  const [assets,     setAssets]     = useState([]);
  const [loading,    setLoading]    = useState(false);
  const [filter,     setFilter]     = useState("pending");
  const [stats,      setStats]      = useState({ pending: 0, approved: 0, rejected: 0 });
  const [subjects,   setSubjects]   = useState([]);
  const [chapters,   setChapters]   = useState([]);
  const [selSubject, setSelSubject] = useState(subject);
  const [selChapter, setSelChapter] = useState(chapter);

  // Load subjects
  useEffect(() => {
    fetch(`${API_BASE}/api/subjects`)
      .then(r => r.json())
      .then(d => { setSubjects(d); if (!selSubject && d.length) setSelSubject(d[0].name); })
      .catch(() => {});
  }, []);

  // Load chapters when subject changes
  useEffect(() => {
    if (!selSubject) return;
    fetch(`${API_BASE}/api/subjects/${encodeURIComponent(selSubject)}/chapters`)
      .then(r => r.json())
      .then(d => { setChapters(d); if (!selChapter && d.length) setSelChapter(d[0].name); })
      .catch(() => {});
  }, [selSubject]);

  // Load assets
  const loadAssets = useCallback(() => {
    if (!selSubject || !selChapter) return;
    setLoading(true);
    const qs = new URLSearchParams({ subject: selSubject, chapter: selChapter });
    fetch(`${API_BASE}/api/review/pending?${qs}`)
      .then(r => r.json())
      .then(data => {
        setAssets(data);
        setStats({
          pending:  data.filter(a => a.status === "pending").length,
          approved: data.filter(a => a.status === "approved").length,
          rejected: data.filter(a => a.status === "rejected").length,
        });
      })
      .catch(() => setAssets([]))
      .finally(() => setLoading(false));
  }, [selSubject, selChapter]);

  useEffect(() => { loadAssets(); }, [loadAssets]);

  // Review action
  const reviewAsset = useCallback(async (assetId, action, reason = "", typeSuggestion = "") => {
    const res = await fetch(`${API_BASE}/api/review/asset/${assetId}`, {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify({ action, reason, type_suggestion: typeSuggestion }),
    });
    if (res.ok) {
      setAssets(prev => prev.map(a =>
        a.id === assetId
          ? { ...a, status: action === "approve" ? "approved" : "rejected" }
          : a
      ));
      setStats(prev => ({
        ...prev,
        pending:  prev.pending - 1,
        [action === "approve" ? "approved" : "rejected"]:
          prev[action === "approve" ? "approved" : "rejected"] + 1,
      }));
    }
  }, []);

  const filtered = assets.filter(a =>
    filter === "all" ? true : a.status === filter
  );

  return (
    <div className="min-h-screen" style={{ background: "#f5e6c8" }}>

      {/* Header */}
      <header className="px-4 py-3 border-b border-amber-200 shadow"
              style={{ background: "#e8c98a" }}>
        <div className="max-w-6xl mx-auto flex items-center justify-between gap-3 flex-wrap">
          <div>
            <h1 className="font-bold text-xl text-stone-800">Visual Review</h1>
            <p className="text-xs text-stone-600">Content Team — Keep or Reject visuals</p>
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            <select
              value={selSubject}
              onChange={e => { setSelSubject(e.target.value); setSelChapter(""); }}
              className="text-sm border border-amber-400 rounded px-2 py-1 bg-white
                         text-stone-700 focus:outline-none"
              aria-label="Select subject"
            >
              {subjects.map(s => <option key={s.name} value={s.name}>{s.name}</option>)}
            </select>

            <select
              value={selChapter}
              onChange={e => setSelChapter(e.target.value)}
              className="text-sm border border-amber-400 rounded px-2 py-1 bg-white
                         text-stone-700 focus:outline-none max-w-[220px]"
              aria-label="Select chapter"
            >
              {chapters.map(c => (
                <option key={c.id} value={c.name}>
                  {c.name.length > 40 ? c.name.slice(0, 38) + "…" : c.name}
                </option>
              ))}
            </select>

            <button
              onClick={loadAssets}
              className="text-xs px-3 py-1.5 rounded bg-stone-700 text-white hover:bg-stone-800"
            >
              ↻ Refresh
            </button>
          </div>
        </div>
      </header>

      <div className="max-w-6xl mx-auto px-4 py-5">

        {/* Stats bar */}
        <div className="flex items-center gap-4 mb-5 flex-wrap">
          {["pending", "approved", "rejected", "all"].map(f => (
            <button
              key={f}
              onClick={() => setFilter(f)}
              className={`text-xs px-3 py-1.5 rounded-full border font-medium capitalize
                transition-colors
                ${filter === f
                  ? "bg-stone-700 text-white border-stone-700"
                  : "bg-white text-stone-600 border-stone-300 hover:border-stone-500"
                }`}
            >
              {f === "all" ? `All (${assets.length})` :
               f === "pending"  ? `Pending (${stats.pending})` :
               f === "approved" ? `Approved (${stats.approved})` :
               `Rejected (${stats.rejected})`}
            </button>
          ))}

          {loading && <span className="text-xs text-stone-400 animate-pulse">Loading…</span>}
        </div>

        {/* Asset grid */}
        {filtered.length === 0 ? (
          <div className="text-center py-20 text-stone-400">
            <div className="text-4xl mb-3">
              {filter === "pending" ? "🎉" : "📭"}
            </div>
            <p className="font-medium">
              {filter === "pending"
                ? "All done! No more pending assets."
                : `No ${filter} assets.`}
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
            {filtered.map(asset => (
              <AssetCard
                key={asset.id}
                asset={asset}
                onReview={reviewAsset}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

// ── Asset card ────────────────────────────────────────────────────────────────

function AssetCard({ asset, onReview }) {
  const [reason,      setReason]      = useState("");
  const [typeSuggest, setTypeSuggest] = useState(asset.asset_type || "image");
  const [showReject,  setShowReject]  = useState(false);
  const [done,        setDone]        = useState(false);

  const imageUrl = asset.cdn_url || asset.source_url;
  const isActioned = asset.status !== "pending" || done;

  const statusColor = {
    approved: "border-emerald-400 bg-emerald-50",
    rejected: "border-red-300 bg-red-50",
    pending:  "border-amber-200 bg-white",
  }[asset.status] || "border-amber-200 bg-white";

  return (
    <div className={`rounded-xl border-2 ${statusColor} shadow-sm overflow-hidden
                     flex flex-col transition-all`}>
      {/* Image */}
      <div className="relative bg-stone-100" style={{ aspectRatio: "4/3" }}>
        {imageUrl ? (
          <img
            src={imageUrl}
            alt={asset.display_config?.title || asset.topic_text}
            className="w-full h-full object-cover"
            loading="lazy"
            onError={e => { e.target.src = ""; e.target.style.display = "none"; }}
          />
        ) : (
          <div className="w-full h-full flex items-center justify-center text-stone-300 text-3xl">
            🖼
          </div>
        )}

        {/* Status badge */}
        {asset.status !== "pending" && (
          <div className={`absolute top-2 right-2 text-xs px-2 py-0.5 rounded-full font-semibold
            ${asset.status === "approved" ? "bg-emerald-500 text-white" : "bg-red-500 text-white"}`}>
            {asset.status === "approved" ? "✓ Approved" : "✗ Rejected"}
          </div>
        )}

        {/* Score badge */}
        {asset.score && (
          <div className="absolute bottom-2 left-2 text-xs px-1.5 py-0.5 rounded
                          bg-black/50 text-white font-mono">
            {asset.score.toFixed(1)}/10
          </div>
        )}
      </div>

      {/* Info */}
      <div className="p-3 flex-1 flex flex-col gap-2">
        <div>
          <p className="text-xs font-semibold text-stone-700 line-clamp-2 leading-snug">
            {asset.topic_text}
          </p>
          {asset.display_config?.title && (
            <p className="text-xs text-stone-400 line-clamp-1 mt-0.5">
              {asset.display_config.title}
            </p>
          )}
        </div>

        <div className="flex items-center gap-1 flex-wrap">
          <span className="text-xs bg-stone-100 text-stone-500 px-1.5 py-0.5 rounded">
            {asset.source}
          </span>
          <span className="text-xs bg-stone-100 text-stone-500 px-1.5 py-0.5 rounded">
            {asset.asset_type}
          </span>
          {asset.license && (
            <span className="text-xs bg-blue-50 text-blue-500 px-1.5 py-0.5 rounded">
              {asset.license}
            </span>
          )}
        </div>

        {/* Type suggestion selector */}
        {!isActioned && (
          <select
            value={typeSuggest}
            onChange={e => setTypeSuggest(e.target.value)}
            className="text-xs border border-stone-200 rounded px-1.5 py-1 w-full
                       focus:outline-none focus:ring-1 focus:ring-amber-400"
            aria-label="Visual type suggestion"
          >
            {TYPE_OPTIONS.map(t => <option key={t} value={t}>{t}</option>)}
          </select>
        )}

        {/* Action buttons */}
        {!isActioned && !showReject && (
          <div className="flex gap-2 mt-auto">
            <button
              onClick={() => { onReview(asset.id, "approve", "", typeSuggest); setDone(true); }}
              className="flex-1 text-xs py-1.5 rounded-lg bg-emerald-500 text-white
                         font-semibold hover:bg-emerald-600 transition-colors"
            >
              ✓ Keep
            </button>
            <button
              onClick={() => setShowReject(true)}
              className="flex-1 text-xs py-1.5 rounded-lg bg-red-100 text-red-600
                         font-semibold hover:bg-red-200 transition-colors border border-red-200"
            >
              ✗ Reject
            </button>
          </div>
        )}

        {/* Reject with reason */}
        {!isActioned && showReject && (
          <div className="space-y-2 mt-auto">
            <textarea
              value={reason}
              onChange={e => setReason(e.target.value)}
              placeholder="Rejection reason (optional)…"
              className="w-full text-xs border border-red-200 rounded px-2 py-1.5
                         focus:outline-none focus:ring-1 focus:ring-red-400 resize-none"
              rows={2}
              aria-label="Rejection reason"
            />
            <div className="flex gap-2">
              <button
                onClick={() => {
                  onReview(asset.id, "reject", reason, typeSuggest);
                  setDone(true);
                  setShowReject(false);
                }}
                className="flex-1 text-xs py-1.5 rounded-lg bg-red-500 text-white
                           font-semibold hover:bg-red-600 transition-colors"
              >
                Confirm Reject
              </button>
              <button
                onClick={() => setShowReject(false)}
                className="text-xs px-3 py-1.5 rounded-lg border border-stone-300
                           text-stone-500 hover:bg-stone-100 transition-colors"
              >
                Cancel
              </button>
            </div>
          </div>
        )}

        {isActioned && (
          <p className="text-xs text-stone-400 text-center mt-auto pt-1">
            {asset.status === "approved" ? "✓ Kept" : "✗ Rejected"}
            {done && asset.status === "pending" ? " (this session)" : ""}
          </p>
        )}
      </div>
    </div>
  );
}
