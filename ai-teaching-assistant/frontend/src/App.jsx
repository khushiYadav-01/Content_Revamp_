/**
 * src/App.jsx — Visual Scrapbook v2
 * Cinematic classroom UI with summary cards + animated visuals
 */

import { useState, useEffect, useCallback } from "react";
import { motion, AnimatePresence, useAnimationControls } from "framer-motion";
import { useLiveClassSocket } from "./hooks/useWebSocket.js";
import { useAudioRecorder } from "./hooks/useAudioRecorder.js";

const API_BASE     = import.meta.env.VITE_API_BASE_URL || "";
const MAPBOX_TOKEN = import.meta.env.VITE_MAPBOX_TOKEN || "";
const SESSION_ID   = `sess_${Date.now()}`;

/* ─── animation presets ────────────────────────────────────────────────────── */
const SPRING = { type: "spring", stiffness: 300, damping: 28 };

const cardEnter = {
  initial: { opacity: 0, y: 32, scale: 0.94 },
  animate: { opacity: 1, y: 0,  scale: 1, transition: { ...SPRING, delay: 0.05 } },
  exit:    { opacity: 0, y: -20, scale: 0.96, transition: { duration: 0.2 } },
};

const staggerChildren = {
  animate: { transition: { staggerChildren: 0.08, delayChildren: 0.15 } },
};

const fadeUp = {
  initial: { opacity: 0, y: 12 },
  animate: { opacity: 1, y: 0, transition: { duration: 0.35 } },
};

/* ─── App ────────────────────────────────────────────────────────────────────  */
export default function App() {
  const [subjects,      setSubjects]      = useState([]);
  const [chapters,      setChapters]      = useState([]);
  const [selSubject,    setSelSubject]    = useState("");
  const [selChapter,    setSelChapter]    = useState("");
  const [activeSession, setActiveSession] = useState(null);

  useEffect(() => {
    fetch(`${API_BASE}/api/subjects`)
      .then(r => r.ok ? r.json() : [])
      .then(d => { setSubjects(d); if (d.length) setSelSubject(d[0].name); })
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!selSubject) return;
    setChapters([]); setSelChapter("");
    fetch(`${API_BASE}/api/subjects/${encodeURIComponent(selSubject)}/chapters`)
      .then(r => r.ok ? r.json() : [])
      .then(d => { setChapters(d); if (d.length) setSelChapter(d[0].name); })
      .catch(() => {});
  }, [selSubject]);

  const {
    currentTopic, topicList, isConnected, isReady,
    connectionError, sendTranscript, resetSession,
    forceTopicById, endSession,
  } = useLiveClassSocket(
    activeSession ? SESSION_ID : null,
    activeSession?.subject,
    activeSession?.name,
  );

  const { isRecording, startRecording, stopRecording, error: micError } =
    useAudioRecorder({ sendTranscript, language: "hi" });

  const handleStart = () => {
    if (!selSubject || !selChapter) return;
    const ch = chapters.find(c => c.name === selChapter);
    setActiveSession({ subject: selSubject, name: selChapter, ...ch });
  };

  const handleEnd = () => {
    if (isRecording) stopRecording();
    endSession();
    setActiveSession(null);
  };

  const assets   = currentTopic?.assets || [];
  const images   = assets.filter(a => ["image","photo","portrait"].includes(a.asset_type));
  const maps     = assets.filter(a => a.asset_type === "map");
  const diagrams = assets.filter(a => ["diagram","timeline"].includes(a.asset_type));

  return (
    <div className="min-h-screen flex flex-col"
         style={{ background: "linear-gradient(160deg,#fdf6e3 0%,#f0e0b8 100%)" }}>

      {/* ── HEADER ─────────────────────────────────────────────────────────── */}
      <header className="sticky top-0 z-30 border-b border-amber-200/80 shadow-sm"
              style={{ background: "rgba(232,201,138,0.95)", backdropFilter: "blur(12px)" }}>
        <div className="max-w-7xl mx-auto px-4 py-2.5 flex items-center justify-between gap-3 flex-wrap">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-amber-700 flex items-center justify-center shadow">
              <span className="text-white text-xs font-bold">VS</span>
            </div>
            <div className="leading-tight">
              <p className="font-bold text-stone-800 text-sm">Visual Scrapbook</p>
              <p className="text-[10px] text-stone-500">Physics Wallah · Govt Exam Wallah</p>
            </div>
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            <select value={selSubject}
              onChange={e => { setSelSubject(e.target.value); if (activeSession) handleEnd(); }}
              disabled={!!activeSession}
              className="text-xs border border-amber-400 rounded-lg px-2.5 py-1.5 bg-white
                         text-stone-700 font-medium focus:outline-none focus:ring-2
                         focus:ring-amber-400 disabled:opacity-50 shadow-sm">
              {subjects.map(s => <option key={s.name} value={s.name}>{s.name}</option>)}
            </select>

            <select value={selChapter}
              onChange={e => setSelChapter(e.target.value)}
              disabled={!!activeSession || !chapters.length}
              className="text-xs border border-amber-400 rounded-lg px-2.5 py-1.5 bg-white
                         text-stone-700 font-medium focus:outline-none focus:ring-2
                         focus:ring-amber-400 disabled:opacity-50 shadow-sm max-w-[200px]">
              {chapters.map(c => (
                <option key={c.id} value={c.name}>
                  {c.name.length > 36 ? c.name.slice(0,34)+"…" : c.name}{c.ready ? " ✓" : ""}
                </option>
              ))}
            </select>

            {!activeSession ? (
              <button onClick={handleStart} disabled={!selChapter}
                className="text-xs px-3.5 py-1.5 rounded-lg bg-emerald-600 text-white
                           font-semibold hover:bg-emerald-700 active:scale-95 transition-all
                           shadow-sm disabled:opacity-40 disabled:cursor-not-allowed">
                ▶ Start Class
              </button>
            ) : (
              <div className="flex items-center gap-1.5">
                <StatusPill isConnected={isConnected} isReady={isReady} error={connectionError} />
                <MicBtn isRecording={isRecording} isReady={isReady}
                        onStart={startRecording} onStop={stopRecording} error={micError} />
                <button onClick={resetSession}
                  className="text-xs px-2.5 py-1.5 rounded-lg bg-white/70 border border-stone-300
                             text-stone-600 hover:bg-white transition-colors">↺</button>
                <button onClick={handleEnd}
                  className="text-xs px-2.5 py-1.5 rounded-lg bg-red-50 border border-red-200
                             text-red-600 hover:bg-red-100 transition-colors">■ End</button>
              </div>
            )}
          </div>
        </div>
      </header>

      {/* ── MAIN ────────────────────────────────────────────────────────────── */}
      <main className="flex-1 max-w-7xl w-full mx-auto px-4 py-5">
        {!activeSession ? (
          <WelcomeScreen chapters={chapters} selChapter={selChapter} onStart={handleStart} />
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-[210px_1fr_210px] gap-4 items-start">

            {/* LEFT — images with pan animation */}
            <AnimatePresence mode="wait">
              {images.length > 0 ? (
                <motion.aside key={`imgs-${currentTopic?.topic_id}`}
                  initial={{ opacity:0, x:-20 }}
                  animate={{ opacity:1, x:0, transition:{ duration:.4, ease:"easeOut" } }}
                  exit={{ opacity:0, x:-20, transition:{ duration:.2 } }}
                  className="space-y-3 hidden lg:flex lg:flex-col">
                  <PanelHead icon="🖼️" text="Images" />
                  {images.slice(0,3).map((img,i) => (
                    <AnimatedPhoto key={img.id||i} img={img} index={i}
                                   alt={currentTopic.topic_text} />
                  ))}
                </motion.aside>
              ) : (
                <div className="hidden lg:block">
                  {currentTopic && <EmptySide icon="🖼️" text="No images" />}
                </div>
              )}
            </AnimatePresence>

            {/* CENTRE — summary card + topic rail */}
            <div className="space-y-3 min-w-0">
              <AnimatePresence mode="wait">
                {currentTopic
                  ? <TopicCard key={currentTopic.topic_id} topic={currentTopic} />
                  : <IdleCard  key="idle" isReady={isReady} isConnected={isConnected}
                               chapterName={activeSession?.name} />
                }
              </AnimatePresence>

              {topicList.length > 0 && (
                <TopicRail topics={topicList}
                           currentId={currentTopic?.topic_id}
                           onSelect={forceTopicById} />
              )}
            </div>

            {/* RIGHT — maps + diagrams */}
            <AnimatePresence mode="wait">
              {(maps.length > 0 || diagrams.length > 0) ? (
                <motion.aside key={`right-${currentTopic?.topic_id}`}
                  initial={{ opacity:0, x:20 }}
                  animate={{ opacity:1, x:0, transition:{ duration:.4, ease:"easeOut" } }}
                  exit={{ opacity:0, x:20, transition:{ duration:.2 } }}
                  className="space-y-3 hidden lg:flex lg:flex-col">
                  {maps.slice(0,1).map((m,i) => (
                    <div key={m.id||i}>
                      <PanelHead icon="🗺️" text={m.display_config?.place_name || "Map"} />
                      <motion.div initial={{ scale:.95, opacity:0 }}
                        animate={{ scale:1, opacity:1, transition:{ delay:.2, duration:.4 } }}
                        className="rounded-xl overflow-hidden shadow-lg border border-amber-200"
                        style={{ transform:`rotate(${i%2?1:-1}deg)` }}>
                        <MapStatic config={m.display_config||{}} />
                      </motion.div>
                    </div>
                  ))}
                  {[...diagrams].slice(0,2).map((d,i) => (
                    <AnimatedPhoto key={d.id||i} img={d} index={i+3}
                                   alt={d.display_config?.title||"diagram"} />
                  ))}
                </motion.aside>
              ) : (
                <div className="hidden lg:block">
                  {currentTopic && <EmptySide icon="🗺️" text="No map" />}
                </div>
              )}
            </AnimatePresence>
          </div>
        )}
      </main>

      {/* ── FOOTER ──────────────────────────────────────────────────────────── */}
      {activeSession && (
        <footer className="border-t border-amber-200 px-4 py-1.5 text-xs text-stone-500"
                style={{ background: "rgba(232,201,138,0.7)" }}>
          <div className="max-w-7xl mx-auto flex items-center justify-between gap-2">
            <span className="truncate max-w-[45%] font-medium">
              {activeSession.subject} › {activeSession.name}
            </span>
            <AnimatePresence mode="wait">
              {currentTopic && (
                <motion.span key={currentTopic.topic_id}
                  initial={{ opacity:0, y:4 }} animate={{ opacity:1, y:0 }}
                  exit={{ opacity:0, y:-4 }}
                  className="text-emerald-700 font-semibold truncate max-w-[45%]">
                  ● {currentTopic.topic_text}
                  {currentTopic.score && (
                    <span className="text-stone-400 font-normal ml-1">
                      ({Math.round(currentTopic.score*100)}%)
                    </span>
                  )}
                </motion.span>
              )}
            </AnimatePresence>
            <span>{topicList.length} topics</span>
          </div>
        </footer>
      )}
    </div>
  );
}

/* ── Topic Card — the main card with summary + animated image grid ──────────── */
function TopicCard({ topic }) {
  const [fb, setFb]               = useState(null);
  const [activeImg, setActiveImg] = useState(0);   // spotlight image index
  const approved = (topic.assets || []).filter(a => a.cdn_url || a.source_url);
  const summary  = topic.summary || {};

  // Auto-cycle spotlight image every 4s
  useEffect(() => {
    if (approved.length <= 1) return;
    const t = setInterval(() => {
      setActiveImg(p => (p + 1) % Math.min(approved.length, 4));
    }, 4000);
    return () => clearInterval(t);
  }, [approved.length, topic.topic_id]);

  // Reset on topic change
  useEffect(() => { setActiveImg(0); }, [topic.topic_id]);

  const sendFb = (correct) => {
    setFb(correct ? "correct" : "wrong");
    fetch(`${API_BASE}/api/feedback`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ shown_topic_id: topic.topic_id, was_correct: correct }),
    }).catch(() => {});
  };

  return (
    <motion.div {...cardEnter} className="relative mx-auto max-w-xl w-full">

      {/* sticky tape */}
      <div className="absolute -top-3 left-1/2 -translate-x-1/2 w-14 h-5 rounded-sm z-10 opacity-60"
           style={{ background:"rgba(251,191,36,0.7)", transform:"translateX(-50%) rotate(-1.5deg)" }}
           aria-hidden="true" />

      <div className="bg-white rounded-2xl shadow-2xl border border-amber-100 overflow-hidden">

        {/* score bar */}
        {topic.score > 0 && (
          <motion.div className="h-1.5 bg-gradient-to-r from-emerald-400 via-amber-400 to-orange-400"
            initial={{ width: 0 }}
            animate={{ width: `${Math.min(100, topic.score*100)}%` }}
            transition={{ duration: 0.8, ease: "easeOut" }} />
        )}

        <div className="p-5">
          {/* title */}
          <motion.h2 {...fadeUp}
            className="text-xl font-bold text-stone-800 mb-3 leading-snug">
            {topic.topic_text}
          </motion.h2>

          {/* ── IMAGES SECTION ── */}
          {approved.length > 0 ? (
            <motion.div variants={staggerChildren} initial="initial" animate="animate"
                        className="mb-4">

              {/* spotlight — large main image with ken-burns pan */}
              <AnimatePresence mode="wait">
                <motion.div key={activeImg}
                  initial={{ opacity:0, scale:1.04 }}
                  animate={{ opacity:1, scale:1, transition:{ duration:0.5 } }}
                  exit={{ opacity:0, transition:{ duration:0.25 } }}
                  className="relative rounded-xl overflow-hidden bg-stone-100 mb-2 shadow-md"
                  style={{ aspectRatio:"16/9" }}>
                  <motion.img
                    src={approved[activeImg]?.cdn_url || approved[activeImg]?.source_url}
                    alt={topic.topic_text}
                    className="w-full h-full object-cover"
                    initial={{ scale: 1.08 }}
                    animate={{ scale: 1.0 }}
                    transition={{ duration: 6, ease: "linear" }}
                    loading="lazy"
                    onError={e => e.currentTarget.closest("div").style.display="none"}
                  />
                  {/* type badge */}
                  <span className="absolute top-2 left-2 text-[10px] px-2 py-0.5 rounded-full
                                   bg-black/50 text-white capitalize font-medium">
                    {approved[activeImg]?.asset_type}
                  </span>
                  {/* image counter */}
                  {approved.length > 1 && (
                    <span className="absolute bottom-2 right-2 text-[10px] px-1.5 py-0.5
                                     rounded-full bg-black/50 text-white">
                      {activeImg+1}/{Math.min(approved.length,4)}
                    </span>
                  )}
                </motion.div>
              </AnimatePresence>

              {/* thumbnail strip */}
              {approved.length > 1 && (
                <div className="flex gap-1.5 overflow-x-auto pb-1">
                  {approved.slice(0,4).map((a,i) => (
                    <motion.button key={a.id||i} variants={fadeUp}
                      onClick={() => setActiveImg(i)}
                      whileHover={{ scale: 1.05 }} whileTap={{ scale: 0.97 }}
                      className={`relative flex-shrink-0 rounded-lg overflow-hidden border-2 transition-all
                        ${i === activeImg
                          ? "border-amber-400 shadow-md"
                          : "border-transparent opacity-60 hover:opacity-90"}`}
                      style={{ width: 60, height: 45 }}>
                      <img src={a.cdn_url || a.source_url} alt=""
                           className="w-full h-full object-cover"
                           loading="lazy"
                           onError={e => e.currentTarget.closest("button").style.display="none"} />
                    </motion.button>
                  ))}
                </div>
              )}
            </motion.div>
          ) : (
            <div className="rounded-xl bg-amber-50 border border-amber-100 p-5 mb-4 text-center">
              <p className="text-xl mb-1">📚</p>
              <p className="text-xs text-stone-400">Visuals loading…</p>
            </div>
          )}

          {/* ── SUMMARY SECTION ── */}
          {(summary.summary || summary.key_points?.length > 0) && (
            <motion.div variants={staggerChildren} initial="initial" animate="animate"
                        className="space-y-2.5 border-t border-stone-100 pt-3">

              {/* summary text */}
              {summary.summary && (
                <motion.p variants={fadeUp}
                  className="text-xs text-stone-600 leading-relaxed">
                  {summary.summary}
                </motion.p>
              )}

              {/* key points */}
              {summary.key_points?.length > 0 && (
                <motion.div variants={fadeUp} className="space-y-1">
                  {summary.key_points.map((pt, i) => (
                    <div key={i} className="flex items-start gap-1.5">
                      <span className="text-amber-500 font-bold text-xs mt-0.5 flex-shrink-0">▸</span>
                      <p className="text-xs text-stone-700 leading-snug">{pt}</p>
                    </div>
                  ))}
                </motion.div>
              )}

              {/* time period + quick fact row */}
              <div className="flex gap-2 flex-wrap">
                {summary.time_period && (
                  <motion.span variants={fadeUp}
                    className="inline-flex items-center gap-1 text-[10px] px-2 py-0.5
                               rounded-full bg-blue-50 text-blue-700 border border-blue-100 font-medium">
                    🕐 {summary.time_period}
                  </motion.span>
                )}
                {summary.quick_fact && (
                  <motion.div variants={fadeUp}
                    className="flex items-start gap-1 flex-1 min-w-[160px]">
                    <span className="text-amber-500 text-xs flex-shrink-0 mt-0.5">💡</span>
                    <p className="text-[10px] text-stone-500 italic leading-snug">
                      {summary.quick_fact}
                    </p>
                  </motion.div>
                )}
              </div>
            </motion.div>
          )}

          {/* ── FEEDBACK ── */}
          <div className="flex items-center justify-between mt-3 pt-2.5 border-t border-stone-100">
            <span className="text-xs text-stone-400">{approved.length} visual{approved.length!==1?"s":""}</span>
            {fb === null ? (
              <div className="flex gap-2">
                <button onClick={() => sendFb(true)}
                  className="text-xs px-3 py-1.5 rounded-full bg-emerald-50 text-emerald-700
                             border border-emerald-200 hover:bg-emerald-100 transition-all
                             active:scale-95 font-medium">
                  ✓ Correct
                </button>
                <button onClick={() => sendFb(false)}
                  className="text-xs px-3 py-1.5 rounded-full bg-red-50 text-red-600
                             border border-red-200 hover:bg-red-100 transition-all
                             active:scale-95 font-medium">
                  ✗ Wrong
                </button>
              </div>
            ) : (
              <motion.span initial={{ opacity:0 }} animate={{ opacity:1 }}
                className={`text-xs font-medium ${fb==="correct"?"text-emerald-600":"text-red-500"}`}>
                {fb==="correct" ? "✓ Marked correct" : "✗ Marked wrong"} — thanks!
              </motion.span>
            )}
          </div>
        </div>
      </div>
    </motion.div>
  );
}

/* ── Animated photo for side panels ────────────────────────────────────────── */
function AnimatedPhoto({ img, index, alt }) {
  const url = img.cdn_url || img.source_url;
  if (!url) return null;
  const rotate = index % 2 === 0 ? -2 : 2;

  return (
    <motion.figure
      initial={{ opacity:0, y:16, rotate: rotate - 2 }}
      animate={{ opacity:1, y:0, rotate, transition:{ delay: index * 0.1, duration:0.4, ease:"easeOut" } }}
      whileHover={{ scale:1.03, rotate: 0, transition:{ duration:0.2 } }}
      className="rounded-xl overflow-hidden shadow-lg bg-white border border-amber-100 cursor-pointer">
      <div className="relative overflow-hidden" style={{ aspectRatio:"4/3" }}>
        <motion.img src={url} alt={alt}
          className="w-full h-full object-cover"
          initial={{ scale:1.1 }}
          animate={{ scale:1 }}
          transition={{ duration:0.6, ease:"easeOut" }}
          loading="lazy"
          onError={e => e.currentTarget.closest("figure").style.display="none"} />
        {/* shimmer overlay on load */}
        <motion.div className="absolute inset-0 bg-gradient-to-r from-transparent via-white/20 to-transparent"
          initial={{ x: "-100%" }}
          animate={{ x: "200%" }}
          transition={{ duration: 0.8, delay: index*0.15, ease:"easeInOut" }} />
      </div>
      {img.display_config?.title && (
        <figcaption className="px-2 py-0.5 text-[10px] text-stone-400 italic text-center truncate bg-white">
          {img.display_config.title}
        </figcaption>
      )}
    </motion.figure>
  );
}

/* ── Topic rail ─────────────────────────────────────────────────────────────── */
function TopicRail({ topics, currentId, onSelect }) {
  return (
    <div className="bg-white/70 backdrop-blur-sm rounded-xl border border-amber-100
                    shadow-sm px-3 py-2.5">
      <p className="text-[10px] font-bold text-stone-400 uppercase tracking-widest mb-2">
        Chapter Topics — tap to jump
      </p>
      <div className="flex flex-wrap gap-1.5 max-h-28 overflow-y-auto">
        {topics.map((t, i) => {
          const active = t.topic_id === currentId;
          return (
            <motion.button key={t.topic_id}
              onClick={() => onSelect(t.topic_id)}
              whileHover={{ scale: 1.04 }} whileTap={{ scale: 0.96 }}
              className={`text-xs px-2.5 py-1 rounded-full border font-medium transition-all
                ${active
                  ? "bg-amber-400 text-stone-800 border-amber-500 shadow-sm"
                  : "bg-stone-50 text-stone-600 border-stone-200 hover:bg-amber-50 hover:border-amber-300"
                }`}
              title={t.topic_text}>
              <span className="text-[9px] text-stone-400 mr-1">{i+1}.</span>
              {t.topic_text.length > 24 ? t.topic_text.slice(0,22)+"…" : t.topic_text}
            </motion.button>
          );
        })}
      </div>
    </div>
  );
}

/* ── Idle card ──────────────────────────────────────────────────────────────── */
function IdleCard({ isReady, isConnected, chapterName }) {
  const icon = !isConnected ? "⏳" : isReady ? "🎤" : "⚙️";
  const msg  = !isConnected ? "Connecting…"
             : isReady      ? "Ready! Press Mic and start teaching"
             : `Loading "${chapterName}"…`;

  return (
    <motion.div initial={{ opacity:0 }} animate={{ opacity:1 }}
                className="mx-auto max-w-xl w-full">
      <div className="bg-white/60 backdrop-blur-sm rounded-2xl shadow-xl border border-amber-100
                      p-10 text-center">
        <motion.div animate={{ scale:[1,1.08,1] }}
                    transition={{ repeat: Infinity, duration:2 }}
                    className="text-5xl mb-4">{icon}</motion.div>
        <p className="font-bold text-stone-700 text-lg mb-1">{msg}</p>
        <p className="text-sm text-stone-400">
          {isReady ? "Cards appear automatically as you speak." : "Loading embeddings…"}
        </p>
        <div className="mt-6 space-y-2 opacity-25">
          {[70,100,55,80,45].map((w,i) => (
            <motion.div key={i} className="h-2.5 bg-stone-300 rounded-full mx-auto"
              animate={{ opacity:[0.4,1,0.4] }}
              transition={{ repeat: Infinity, duration:1.8, delay:i*0.2 }}
              style={{ width:`${w}%` }} />
          ))}
        </div>
      </div>
    </motion.div>
  );
}

/* ── Welcome screen ─────────────────────────────────────────────────────────── */
function WelcomeScreen({ chapters, selChapter, onStart }) {
  const ch    = chapters.find(c => c.name === selChapter);
  const ready = ch?.ready;

  return (
    <div className="flex flex-col items-center justify-center min-h-[70vh] gap-8 px-4 text-center">
      <motion.div initial={{ scale:.9, opacity:0 }}
                  animate={{ scale:1, opacity:1, transition:{ duration:.4 } }}
                  className="w-20 h-20 rounded-2xl bg-gradient-to-br from-amber-400 to-amber-600
                             shadow-xl flex items-center justify-center text-4xl rotate-3">
        📚
      </motion.div>

      <motion.div initial={{ opacity:0, y:8 }} animate={{ opacity:1, y:0, transition:{ delay:.15 } }}>
        <h1 className="text-2xl font-bold text-stone-800">Visual Scrapbook</h1>
      </motion.div>

      <motion.button initial={{ opacity:0, y:8 }} animate={{ opacity:1, y:0, transition:{ delay:.25 } }}
        whileHover={{ scale: ready ? 1.04 : 1 }} whileTap={{ scale: ready ? .97 : 1 }}
        onClick={onStart} disabled={!ready}
        className={`px-10 py-3.5 rounded-2xl font-bold text-base shadow-lg transition-all
          ${ready
            ? "bg-gradient-to-r from-amber-500 to-amber-600 text-white hover:shadow-xl"
            : "bg-stone-200 text-stone-400 cursor-not-allowed"}`}>
        {ready ? "▶ Start Class" : "Select a ready chapter ✓"}
      </motion.button>
    </div>
  );
}

/* ── Shared helpers ─────────────────────────────────────────────────────────── */
function PanelHead({ icon, text }) {
  return (
    <div className="flex items-center gap-1.5 mb-1">
      <span className="text-sm">{icon}</span>
      <span className="text-xs font-semibold text-stone-500 truncate">{text}</span>
    </div>
  );
}

function EmptySide({ icon, text }) {
  return (
    <div className="rounded-xl border-2 border-dashed border-amber-200 p-5
                    text-center opacity-40">
      <div className="text-xl mb-1">{icon}</div>
      <p className="text-xs text-stone-400">{text}</p>
    </div>
  );
}

function MapStatic({ config }) {
  if (!MAPBOX_TOKEN) return (
    <div className="h-32 bg-stone-100 flex items-center justify-center
                    text-xs text-stone-400 rounded-xl">
      Map (add VITE_MAPBOX_TOKEN)
    </div>
  );
  const { lat=20.59, lng=78.96, zoom=4, place_name } = config;
  const src = `https://api.mapbox.com/styles/v1/mapbox/outdoors-v12/static/`
            + `${lng},${lat},${zoom}/280x200@2x?access_token=${MAPBOX_TOKEN}`;
  return (
    <div className="relative">
      <img src={src} alt={place_name||"Map"}
           className="w-full object-cover rounded-xl" style={{ height:155 }} loading="lazy" />
      {place_name && (
        <div className="absolute bottom-0 left-0 right-0 rounded-b-xl
                        bg-gradient-to-t from-black/60 to-transparent
                        text-white text-[10px] px-2 py-1.5 truncate">
          📍 {place_name}
        </div>
      )}
    </div>
  );
}

function StatusPill({ isConnected, isReady, error }) {
  const label = error ? "Error" : isReady ? "Ready ✓" : isConnected ? "Loading…" : "Connecting…";
  const cls   = error   ? "bg-red-100 text-red-700 border-red-200"
              : isReady ? "bg-emerald-100 text-emerald-700 border-emerald-200"
              :           "bg-amber-100 text-amber-700 border-amber-200";
  const dot   = error   ? "bg-red-500"
              : isReady ? "bg-emerald-500 animate-pulse"
              :           "bg-amber-500 animate-pulse";
  return (
    <span className={`inline-flex items-center gap-1 text-xs px-2.5 py-1
                      rounded-full font-medium border ${cls}`} title={error||label}>
      <span className={`w-1.5 h-1.5 rounded-full ${dot}`} />
      {label}
    </span>
  );
}

function MicBtn({ isRecording, isReady, onStart, onStop, error }) {
  return (
    <motion.button whileTap={{ scale:.93 }}
      onClick={isRecording ? onStop : onStart}
      disabled={!isReady}
      title={error || (isRecording ? "Stop mic" : "Start mic")}
      className={`flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-full font-semibold
        transition-all border shadow-sm
        ${isRecording
          ? "bg-red-500 text-white border-red-600 animate-pulse"
          : "bg-white text-stone-700 border-stone-300 hover:bg-amber-50 hover:border-amber-400"}
        disabled:opacity-40 disabled:cursor-not-allowed`}>
      <svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
        {isRecording
          ? <rect x="6" y="6" width="12" height="12" rx="2"/>
          : <path d="M12 1a4 4 0 0 1 4 4v6a4 4 0 0 1-8 0V5a4 4 0 0 1 4-4zm6 10.75a.75.75 0 0 1 .75.75 7 7 0 0 1-13.5 0 .75.75 0 0 1 1.5 0 5.5 5.5 0 0 0 11 0 .75.75 0 0 1 .75-.75zM11.25 19v2.25h-2a.75.75 0 0 0 0 1.5h5.5a.75.75 0 0 0 0-1.5h-2V19h-1.5z"/>
        }
      </svg>
      {isRecording ? "● Stop" : "🎤 Mic"}
    </motion.button>
  );
}
