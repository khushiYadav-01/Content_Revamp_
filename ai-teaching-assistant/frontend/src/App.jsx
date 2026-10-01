/**
 * src/App.jsx
 * ────────────
 * 3-column classroom layout:
 *
 *  ┌──────────────┬─────────────────────────┬──────────────┐
 *  │  LEFT PANEL  │     CENTRE CARD         │ RIGHT PANEL  │
 *  │  Images /    │  ScrapbookCard          │  Maps /      │
 *  │  Photos      │  (title, summary,       │  Timelines   │
 *  │              │   example, fact)        │              │
 *  └──────────────┴─────────────────────────┴──────────────┘
 *
 * Assets come from GET /api/concept/{id} after a WS "show" event.
 */

import { useState, useCallback } from "react";
import { motion, AnimatePresence } from "framer-motion";

import ScrapbookCard, { partitionAssets } from "./components/ScrapbookCard.jsx";
import MapView        from "./components/MapView.jsx";
import FeedbackButton from "./components/FeedbackButton.jsx";
import { useLiveClassSocket } from "./hooks/useWebSocket.js";
import { useAudioRecorder   } from "./hooks/useAudioRecorder.js";

const SUBJECTS        = ["History", "Geography", "Polity", "Economics", "Science", "General Studies"];
const DEFAULT_LECTURE = "lecture-001";

function getParam(key, fallback) {
  return new URLSearchParams(window.location.search).get(key) || fallback;
}

// ── Side-panel animations ─────────────────────────────────────────────────────
const panelVariants = {
  hidden: { opacity: 0, x: 0, scale: 0.92 },
  show:   { opacity: 1, x: 0, scale: 1, transition: { staggerChildren: 0.12 } },
  exit:   { opacity: 0, scale: 0.9 },
};
const itemVariants = {
  hidden: { opacity: 0, y: 20 },
  show:   { opacity: 1, y: 0,  transition: { type: "spring", stiffness: 200, damping: 20 } },
};

export default function App() {
  const [subject,     setSubject]     = useState(getParam("subject",   "History"));
  const [lectureId]                   = useState(getParam("lectureId", DEFAULT_LECTURE));
  const [feedbackLog, setFeedbackLog] = useState([]);

  const { currentCard, isConnected, connectionError, sendTranscript, resetSession } =
    useLiveClassSocket(lectureId, subject);

  const { isRecording, startRecording, stopRecording, error: micError } =
    useAudioRecorder({ sendTranscript, language: "hi" });

  const handleFeedback = useCallback((fb) => {
    setFeedbackLog(prev => [fb, ...prev].slice(0, 20));
  }, []);

  // ── Asset partitioning for side panels ───────────────────────────────────
  const isFallback = currentCard?.action === "show_fallback";
  const assets     = currentCard?.assets || [];

  // Images: matched cards use DB assets; fallback cards use Wikimedia/Unsplash
  const allImages = isFallback
    ? (currentCard?.images || [])
        .map(img => ({ asset_type: "image", asset_url: img.url, display_config: { title: img.title || currentCard?.query || "" } }))
        .filter(img => img.asset_url)
    : partitionAssets(assets).images.filter(img => img.asset_url);

  // Maps: matched cards use DB map assets; fallback synthesises from query
  const allMaps = isFallback
    ? (currentCard?.query
        ? [{ asset_type: "map", asset_url: null, display_config: { place_name: currentCard.query, lat: 0, lng: 0, zoom: 5 } }]
        : [])
    : partitionAssets(assets).maps;

  const allTimelines = isFallback
    ? (currentCard?.facts || []).map(f => ({ asset_type: "timeline", asset_url: f.url || "", display_config: { title: f.title || "", content: f.content || "" } }))
    : partitionAssets(assets).timelines;

  const hasCard = !!currentCard;

  return (
    <div className="min-h-screen flex flex-col" style={{ backgroundColor: "#f5e6c8" }}>

      {/* ── Header ────────────────────────────────────────────────────────── */}
      <header className="px-4 py-3 shadow-sm border-b border-amber-200"
              style={{ backgroundColor: "#e8c98a" }}>
        <div className="max-w-7xl mx-auto flex items-center justify-between gap-3 flex-wrap">
          <div>
            <h1 className="font-kalam text-xl font-bold text-stone-800 leading-tight">
              AI Teaching Assistant
            </h1>
            <p className="text-xs text-stone-600">Physics Wallah — Government Wallah</p>
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            <label className="sr-only" htmlFor="subject-select">Subject</label>
            <select
              id="subject-select"
              value={subject}
              onChange={e => { setSubject(e.target.value); resetSession(); }}
              className="text-sm border border-amber-400 rounded px-2 py-1 bg-white
                         text-stone-700 focus:outline-none focus:ring-2 focus:ring-amber-500"
            >
              {SUBJECTS.map(s => <option key={s} value={s}>{s}</option>)}
            </select>

            <ConnectionBadge isConnected={isConnected} error={connectionError} />
            <MicButton isRecording={isRecording} isConnected={isConnected}
                       onStart={startRecording} onStop={stopRecording} error={micError} />
            <button onClick={resetSession}
                    className="text-xs px-3 py-1 rounded border border-stone-400 text-stone-600
                               hover:bg-stone-100 transition-colors">
              ↺ Reset
            </button>
          </div>
        </div>
      </header>

      {/* ── Main 3-column layout ──────────────────────────────────────────── */}
      <main className="flex-1 max-w-7xl w-full mx-auto px-4 py-6">
        <div className="grid grid-cols-1 lg:grid-cols-[1fr_2fr_1fr] gap-6 items-start">

          {/* ── LEFT PANEL — Images ───────────────────────────────────────── */}
          <AnimatePresence mode="wait">
            {hasCard && allImages.length > 0 ? (
              <motion.div
                key="left-panel"
                variants={panelVariants}
                initial="hidden" animate="show" exit="exit"
                className="space-y-4"
              >
                <PanelLabel text="Images" icon="🖼" />
                {allImages.map((img, i) => (
                  <motion.figure key={i} variants={itemVariants}
                    className="rounded-lg overflow-hidden shadow-md bg-white border border-amber-200"
                    style={{ transform: `rotate(${(i % 2 === 0 ? -1.5 : 1.5)}deg)` }}
                  >
                    <img
                      src={img.asset_url}
                      alt={img.display_config?.title || img.display_config?.description || "concept image"}
                      className="w-full object-cover"
                      style={{ maxHeight: 200 }}
                      loading="lazy"
                      onError={e => { e.target.closest("figure").style.display = "none"; }}
                    />
                    {img.display_config?.title && (
                      <figcaption className="px-2 py-1 text-xs text-stone-500 italic text-center bg-white">
                        {img.display_config.title}
                      </figcaption>
                    )}
                  </motion.figure>
                ))}
              </motion.div>
            ) : (
              <div className="hidden lg:block">
                {hasCard && allImages.length === 0 && (
                  <EmptySidePanel icon="🖼" label="No images for this concept" />
                )}
              </div>
            )}
          </AnimatePresence>

          {/* ── CENTRE — Scrapbook card ───────────────────────────────────── */}
          <div className="flex justify-center">
            <div className="w-full max-w-md">
              <AnimatePresence mode="wait">
                {currentCard ? (
                  <ScrapbookCard
                    key={currentCard.concept_id || currentCard.query || "card"}
                    card={currentCard}
                    onFeedback={handleFeedback}
                  />
                ) : (
                  <EmptyCard subject={subject} isConnected={isConnected} />
                )}
              </AnimatePresence>
            </div>
          </div>

          {/* ── RIGHT PANEL — Maps + Timelines ────────────────────────────── */}
          <AnimatePresence mode="wait">
            {hasCard && (allMaps.length > 0 || allTimelines.length > 0) ? (
              <motion.div
                key="right-panel"
                variants={panelVariants}
                initial="hidden" animate="show" exit="exit"
                className="space-y-4"
              >
                {/* Maps */}
                {allMaps.map((mapAsset, i) => (
                  <motion.div key={i} variants={itemVariants}>
                    <PanelLabel text={mapAsset.display_config?.place_name || "Map"} icon="🗺" />
                    <div className="rounded-lg overflow-hidden shadow-md border border-amber-200"
                         style={{ transform: `rotate(${i % 2 === 0 ? 1 : -1}deg)` }}>
                      <MapView config={mapAsset.display_config || {}} />
                    </div>
                  </motion.div>
                ))}

                {/* Timelines / Facts */}
                {allTimelines.length > 0 && (
                  <motion.div variants={itemVariants}>
                    <PanelLabel text="Sources" icon="📜" />
                    <div className="space-y-2">
                      {allTimelines.slice(0, 3).map((t, i) => (
                        <div key={i}
                             className="p-2 rounded-lg bg-white border border-amber-200 shadow-sm text-xs text-stone-700"
                             style={{ transform: `rotate(${i % 2 === 0 ? -0.8 : 0.8}deg)` }}>
                          {t.display_config?.title && (
                            <p className="font-semibold mb-0.5 line-clamp-2">{t.display_config.title}</p>
                          )}
                          {t.display_config?.content && (
                            <p className="text-stone-500 line-clamp-3">{t.display_config.content}</p>
                          )}
                          {t.asset_url && (
                            <a href={t.asset_url} target="_blank" rel="noopener noreferrer"
                               className="text-blue-500 hover:underline mt-1 block">
                              Read more ↗
                            </a>
                          )}
                        </div>
                      ))}
                    </div>
                  </motion.div>
                )}
              </motion.div>
            ) : (
              <div className="hidden lg:block">
                {hasCard && (
                  <EmptySidePanel icon="🗺" label="No map for this concept" />
                )}
              </div>
            )}
          </AnimatePresence>

        </div>
      </main>

      {/* ── Footer ────────────────────────────────────────────────────────── */}
      <footer className="px-4 py-2 border-t border-amber-200 text-xs text-stone-500"
              style={{ backgroundColor: "#e8c98a" }}>
        <div className="max-w-7xl mx-auto flex items-center justify-between">
          <span>Lecture: <code className="bg-white px-1 rounded">{lectureId}</code></span>
          <span>{subject}</span>
          <span>
            {feedbackLog.length > 0 &&
              `${feedbackLog.filter(f => !f.wasCorrect).length} wrong / ${feedbackLog.length} feedback`}
          </span>
        </div>
      </footer>
    </div>
  );
}

// ── Sub-components ────────────────────────────────────────────────────────────

function PanelLabel({ text, icon }) {
  return (
    <div className="flex items-center gap-1 mb-2">
      <span className="text-base">{icon}</span>
      <span className="font-kalam text-sm font-bold text-stone-700 truncate">{text}</span>
    </div>
  );
}

function EmptySidePanel({ icon, label }) {
  return (
    <div className="rounded-lg border-2 border-dashed border-amber-200 p-6 text-center opacity-40">
      <div className="text-3xl mb-2">{icon}</div>
      <p className="text-xs text-stone-500">{label}</p>
    </div>
  );
}

function ConnectionBadge({ isConnected, error }) {
  return (
    <span title={error || (isConnected ? "Connected" : "Connecting…")}
          className={`inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded-full font-medium ${
            isConnected ? "bg-emerald-100 text-emerald-700" : "bg-red-100 text-red-600"
          }`}>
      <span className={`w-1.5 h-1.5 rounded-full ${isConnected ? "bg-emerald-500" : "bg-red-500"}`}
            aria-hidden="true" />
      {isConnected ? "Live" : "Offline"}
    </span>
  );
}

function MicButton({ isRecording, isConnected, onStart, onStop, error }) {
  return (
    <button
      onClick={isRecording ? onStop : onStart}
      disabled={!isConnected}
      title={error || (isRecording ? "Stop listening" : "Start listening")}
      className={`flex items-center gap-1.5 text-xs px-3 py-1 rounded-full font-medium
        transition-all border
        ${isRecording
          ? "bg-red-500 text-white border-red-600 animate-pulse"
          : "bg-white text-stone-700 border-stone-300 hover:bg-stone-50"
        }
        disabled:opacity-40 disabled:cursor-not-allowed`}
    >
      <svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
        {isRecording
          ? <rect x="6" y="6" width="12" height="12" rx="2" />
          : <path d="M12 1a4 4 0 0 1 4 4v6a4 4 0 0 1-8 0V5a4 4 0 0 1 4-4zm6.364 9.364a.75.75 0 0 1 .75.75 7.002 7.002 0 0 1-6.364 6.962V20h2.5a.75.75 0 0 1 0 1.5h-6.5a.75.75 0 0 1 0-1.5h2.5v-1.924A7.002 7.002 0 0 1 4.886 11.114a.75.75 0 1 1 1.228.86A5.5 5.5 0 0 0 17.5 11.114a.75.75 0 0 1 .864-.75z" />
        }
      </svg>
      {isRecording ? "Stop" : "Mic"}
    </button>
  );
}

function EmptyCard({ subject, isConnected }) {
  return (
    <motion.div
      key="empty"
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0 }}
      className="text-center"
    >
      <div className="scrapbook-card mx-auto opacity-60 max-w-sm" style={{ transform: "rotate(-1deg)" }}>
        <div className="pin" />
        <div className="h-4 bg-stone-200 rounded mb-3 w-3/4 mx-auto" />
        <div className="h-3 bg-stone-100 rounded mb-2" />
        <div className="h-3 bg-stone-100 rounded mb-2 w-5/6" />
        <div className="h-3 bg-stone-100 rounded w-2/3" />
        <div className="h-24 bg-stone-100 rounded mt-4" />
      </div>
      <p className="mt-4 font-kalam text-stone-600 text-lg">
        {isConnected ? `Listening for ${subject} concepts…` : "Connecting to live class…"}
      </p>
      <p className="text-xs text-stone-400 mt-1">
        Cards will appear automatically as the teacher speaks.
      </p>
    </motion.div>
  );
}
