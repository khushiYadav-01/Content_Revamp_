/**
 * src/App.jsx — Visual Scrapbook v2
 * Dark, board-style classroom UI. Topics with a storyboard fill the screen with
 * one beat at a time; topics without one fall back to the summary card + images.
 */

import { useState, useEffect, useRef } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { useLiveClassSocket } from "./hooks/useWebSocket.js";
import { useAudioRecorder } from "./hooks/useAudioRecorder.js";
import { useAudioStreamer } from "./hooks/useAudioStreamer.js";
import { useBrowserSpeech } from "./hooks/useBrowserSpeech.js";
import StoryboardStage from "./components/StoryboardStage.jsx";

const API_BASE     = import.meta.env.VITE_API_BASE_URL || "";
const MAPBOX_TOKEN = import.meta.env.VITE_MAPBOX_TOKEN || "";
const SESSION_ID   = `sess_${Date.now()}`;
// ?debug=1 adds a box to type what the teacher says — tests matching without a mic.
const DEBUG        = new URLSearchParams(window.location.search).has("debug");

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
    currentTopic, currentBeatId, revealed, latestPart, selectBeat, topicList, isConnected, isReady,
    connectionError, isReconnecting, sendTranscript, resetSession,
    forceTopicById, endSession,
    asrMode, liveCaption, sendAudio, sendControl,
  } = useLiveClassSocket(
    activeSession ? SESSION_ID : null,
    activeSession?.subject,
    activeSession?.name,
  );

  // Three ways to hear the teacher: streaming (low latency) when the server offers
  // it, the browser's own speech recognition when the server says so, otherwise
  // 7-second chunk uploads. All hooks exist; one is in use.
  const chunkMic  = useAudioRecorder({ sendTranscript, language: "hi" });
  const streamMic = useAudioStreamer({ sendAudio, sendControl });
  const speechMic = useBrowserSpeech({ sendControl, language: "hi-IN" });
  const mic = asrMode === "stream" ? streamMic : asrMode === "browser" ? speechMic : chunkMic;
  const caption = asrMode === "browser" ? speechMic.caption : liveCaption;
  const { isRecording, startRecording, stopRecording, error: micError } = mic;

  // Streaming failed mid-class → carry on with chunk uploads without the teacher doing anything.
  useEffect(() => {
    if (asrMode === "chunk" && streamMic.isRecording) {
      streamMic.stopRecording();
      chunkMic.startRecording();
    }
  }, [asrMode, streamMic, chunkMic]);

  const handleStart = () => {
    if (!selSubject || !selChapter) return;
    const ch = chapters.find(c => c.name === selChapter);
    setActiveSession({ subject: selSubject, name: selChapter, ...ch });
  };

  // The connection dropped: stop listening (nothing would reach the board), and
  // pick the mic up again by ourselves once the class is back.
  const resumeMic = useRef(false);
  useEffect(() => {
    if (!activeSession) { resumeMic.current = false; return; }
    if (!isReady && isRecording) {
      resumeMic.current = true;
      stopRecording();
    } else if (isReady && resumeMic.current && !isRecording) {
      resumeMic.current = false;
      startRecording();
    }
  }, [activeSession, isReady, isRecording, startRecording, stopRecording]);

  const handleEnd = () => {
    // All three, whatever the button shows: one may still be starting (permission prompt open).
    resumeMic.current = false;
    chunkMic.stopRecording(); streamMic.stopRecording(); speechMic.stopRecording();
    endSession();
    setActiveSession(null);
  };

  const assets   = currentTopic?.assets || [];
  const images   = assets.filter(a => ["image","photo","portrait"].includes(a.asset_type));
  const maps     = assets.filter(a => a.asset_type === "map");
  const diagrams = assets.filter(a => ["diagram","timeline"].includes(a.asset_type));

  return (
    <div className="min-h-screen flex flex-col text-slate-200"
         style={{ background: "radial-gradient(1200px 600px at 15% -10%, #1b2a55 0%, transparent 60%), #0b1020" }}>

      {/* ── HEADER ─────────────────────────────────────────────────────────── */}
      <header className="sticky top-0 z-30 border-b border-white/10 bg-[#0b1020]/85 backdrop-blur-md">
        <div className="max-w-[1800px] mx-auto px-4 h-14 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-9 h-9 flex-shrink-0 rounded-xl bg-gradient-to-br from-amber-300 to-orange-500
                            flex items-center justify-center shadow-lg shadow-orange-500/20">
              <span className="text-slate-900 text-xs font-extrabold tracking-tight">VS</span>
            </div>
            <div className="leading-tight min-w-0">
              <p className="font-bold text-white text-sm">Visual Scrapbook</p>
              <p className="text-[11px] text-slate-400 truncate">
                {activeSession
                  ? `${activeSession.subject} › ${activeSession.name}`
                  : "Physics Wallah · Govt Exam Wallah"}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {!activeSession ? (
              <>
                <select value={selSubject} aria-label="Subject"
                  onChange={e => setSelSubject(e.target.value)}
                  className="h-9 text-sm rounded-lg px-3 bg-white/5 border border-white/15 text-slate-200 font-medium
                         focus:outline-none focus:ring-2 focus:ring-amber-400/60 disabled:opacity-50
                         [&>option]:text-slate-900">
                  {subjects.map(s => <option key={s.name} value={s.name}>{s.name}</option>)}
                </select>

                <select value={selChapter} aria-label="Chapter"
                  onChange={e => setSelChapter(e.target.value)}
                  disabled={!chapters.length}
                  className="h-9 text-sm rounded-lg px-3 bg-white/5 border border-white/15 text-slate-200 font-medium
                         focus:outline-none focus:ring-2 focus:ring-amber-400/60 disabled:opacity-50
                         [&>option]:text-slate-900 max-w-[260px]">
                  {chapters.map(c => (
                    <option key={c.id} value={c.name}>
                      {c.name.length > 36 ? c.name.slice(0,34)+"…" : c.name}{c.ready ? " ✓" : ""}
                    </option>
                  ))}
                </select>

                <button onClick={handleStart} disabled={!selChapter}
                  className="h-9 text-sm px-4 rounded-lg bg-amber-400 text-slate-900 font-bold
                             hover:bg-amber-300 active:scale-95 transition-all
                             disabled:opacity-40 disabled:cursor-not-allowed">
                  Start class
                </button>
              </>
            ) : (
              <>
                {DEBUG && <TypeTranscript onSend={sendTranscript} disabled={!isReady} />}
                <StatusPill isConnected={isConnected} isReady={isReady} error={connectionError}
                            reconnecting={isReconnecting} />
                <MicBtn isRecording={isRecording} isReady={isReady}
                        onStart={startRecording} onStop={stopRecording} error={micError} />
                <button onClick={resetSession} title="Clear the board"
                  className="h-9 text-sm px-3 rounded-lg bg-white/5 border border-white/15
                             text-slate-300 hover:bg-white/10 transition-colors">Reset</button>
                <button onClick={handleEnd}
                  className="h-9 text-sm px-3 rounded-lg bg-red-500/10 border border-red-400/30
                             text-red-300 hover:bg-red-500/20 transition-colors">End class</button>
              </>
            )}
          </div>
        </div>
      </header>

      {/* ── MAIN ────────────────────────────────────────────────────────────── */}
      <main className={`flex-1 w-full mx-auto px-4 ${
              currentTopic?.storyboard?.beats?.length ? "max-w-[1800px] py-3" : "max-w-7xl py-5"}`}>
        {!activeSession ? (
          <WelcomeScreen chapters={chapters} selChapter={selChapter} onStart={handleStart} />
        ) : currentTopic?.storyboard?.beats?.length ? (
          /* Topic has a storyboard — full-width stage, one beat at a time */
          <div className="space-y-3">
            <StoryboardStage topicId={currentTopic.topic_id}
                             topicText={currentTopic.topic_text}
                             storyboard={currentTopic.storyboard}
                             beatId={currentBeatId}
                             revealed={revealed}
                             latestPart={latestPart}
                             onSelectBeat={selectBeat} />
            {topicList.length > 0 && (
              <TopicRail topics={topicList}
                         currentId={currentTopic.topic_id}
                         onSelect={forceTopicById} />
            )}
          </div>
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

      {/* ── MIC PROBLEM — said out loud, not hidden in a tooltip ───────────────── */}
      {activeSession && micError && !isRecording && (
        <div role="alert"
             className="fixed top-16 left-1/2 -translate-x-1/2 z-40 max-w-[80vw] px-4 py-2 rounded-lg
                        bg-red-950/90 border border-red-400/40 text-red-100 text-sm shadow-lg">
          Mic is not working: {micError}
        </div>
      )}

      {/* ── LIVE CAPTION — what the streaming ASR is hearing ──────────────────── */}
      {activeSession && isRecording && caption?.text && (
        <div aria-live="off"
             className="pointer-events-none fixed bottom-3 left-1/2 -translate-x-1/2 z-40 max-w-[70vw]
                        flex items-center gap-2.5 px-4 py-2 rounded-full bg-black/70 border border-white/10
                        backdrop-blur text-sm">
          <span className="w-2 h-2 flex-shrink-0 rounded-full bg-red-400 animate-pulse" />
          {/* a long sentence shows its latest words */}
          <span className={`truncate ${caption.final ? "text-slate-200" : "text-slate-400"}`}>
            {caption.text.length > 90 ? "…" + caption.text.slice(-90) : caption.text}
          </span>
        </div>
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
    <nav aria-label="Chapter topics"
         className="flex items-center gap-2 overflow-x-auto rounded-2xl border border-white/10
                    bg-white/[0.04] px-3 py-2">
      <span className="flex-shrink-0 pr-1 text-[11px] font-bold uppercase tracking-[0.16em] text-slate-500">
        Topics
      </span>
      {topics.map((t, i) => {
        const active = t.topic_id === currentId;
        return (
          <button key={t.topic_id} type="button" onClick={() => onSelect(t.topic_id)}
            aria-current={active ? "true" : undefined} title={t.topic_text}
            className={`flex-shrink-0 text-sm px-3.5 py-1.5 rounded-full border font-medium transition-all
              ${active
                ? "bg-amber-400 text-slate-900 border-amber-300"
                : "border-white/10 text-slate-300 hover:border-white/30 hover:text-white"}`}>
            <span className={`mr-1.5 tabular-nums ${active ? "text-slate-700" : "text-slate-500"}`}>{i+1}</span>
            {t.topic_text.length > 26 ? t.topic_text.slice(0,24)+"…" : t.topic_text}
          </button>
        );
      })}
    </nav>
  );
}

/* ── Idle card ──────────────────────────────────────────────────────────────── */
function IdleCard({ isReady, isConnected, chapterName }) {
  const msg  = !isConnected ? "Connecting…"
             : isReady      ? "Turn on the mic and start teaching"
             : `Loading "${chapterName}"…`;

  return (
    <motion.div initial={{ opacity:0 }} animate={{ opacity:1 }}
                className="mx-auto max-w-2xl w-full">
      <div className="rounded-3xl border border-white/10 bg-white/[0.04] px-8 py-14 text-center">
        {/* sound bars */}
        <div className="flex items-end justify-center gap-1.5 h-12 mb-6" aria-hidden="true">
          {[0.5, 0.9, 0.6, 1, 0.7, 0.4].map((h, i) => (
            <motion.span key={i} className="w-1.5 rounded-full bg-amber-400"
              animate={{ height: isReady ? [`${h*30}%`, `${h*100}%`, `${h*30}%`] : "20%" }}
              transition={{ repeat: Infinity, duration: 1.1, delay: i * 0.12, ease: "easeInOut" }} />
          ))}
        </div>
        <p className="font-bold text-white text-2xl mb-2">{msg}</p>
        <p className="text-slate-400">
          {isReady
            ? "Say the topic name and its visuals appear on the board."
            : "Getting the chapter's visuals ready…"}
        </p>
      </div>
    </motion.div>
  );
}

/* ── Welcome screen ─────────────────────────────────────────────────────────── */
function WelcomeScreen({ chapters, selChapter, onStart }) {
  const ch    = chapters.find(c => c.name === selChapter);
  const ready = ch?.ready;

  return (
    <div className="flex flex-col items-center justify-center min-h-[72vh] gap-7 px-4 text-center">
      <motion.p initial={{ opacity:0, y:8 }} animate={{ opacity:1, y:0 }}
                className="text-xs font-bold uppercase tracking-[0.22em] text-amber-300">
        Live lecture board
      </motion.p>

      <motion.h1 initial={{ opacity:0, y:10 }} animate={{ opacity:1, y:0, transition:{ delay:.08 } }}
                 className="font-extrabold tracking-tight text-white leading-[1.05]
                            text-[clamp(36px,5.2vw,84px)]">
        You teach.<br />
        <span className="bg-gradient-to-r from-amber-300 to-orange-400 bg-clip-text text-transparent">
          The board follows.
        </span>
      </motion.h1>

      <motion.p initial={{ opacity:0 }} animate={{ opacity:1, transition:{ delay:.18 } }}
                className="max-w-xl text-slate-400 text-lg">
        Pick a chapter, start the class and speak. Maps, timelines and key facts
        appear the moment you name a topic.
      </motion.p>

      <motion.div initial={{ opacity:0, y:8 }} animate={{ opacity:1, y:0, transition:{ delay:.26 } }}
                  className="flex flex-col items-center gap-3">
        <motion.button whileHover={{ scale: ready ? 1.03 : 1 }} whileTap={{ scale: ready ? .97 : 1 }}
          onClick={onStart} disabled={!ready}
          className={`px-9 py-4 rounded-2xl font-bold text-lg transition-all
            ${ready
              ? "bg-amber-400 text-slate-900 hover:bg-amber-300 shadow-xl shadow-amber-500/20"
              : "bg-white/5 text-slate-500 border border-white/10 cursor-not-allowed"}`}>
          {ready ? "Start class" : "Pick a chapter marked ✓"}
        </motion.button>
        {selChapter && (
          <p className="text-sm text-slate-500">
            {selChapter}{ch?.topic_count ? ` · ${ch.topic_count} topics` : ""}
          </p>
        )}
      </motion.div>
    </div>
  );
}

/* ── Shared helpers ─────────────────────────────────────────────────────────── */
function PanelHead({ icon, text }) {
  return (
    <div className="flex items-center gap-1.5 mb-1">
      <span className="text-sm">{icon}</span>
      <span className="text-xs font-semibold text-slate-300 truncate">{text}</span>
    </div>
  );
}

function EmptySide({ icon, text }) {
  return (
    <div className="rounded-xl border-2 border-dashed border-white/15 p-5 text-center opacity-60">
      <div className="text-xl mb-1">{icon}</div>
      <p className="text-xs text-slate-400">{text}</p>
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

/* ── Debug: type a sentence instead of speaking it (?debug=1) ───────────────── */
function TypeTranscript({ onSend, disabled }) {
  const [text, setText] = useState("");
  const submit = (e) => {
    e.preventDefault();
    if (!text.trim()) return;
    onSend(text.trim());
    setText("");
  };
  return (
    <form onSubmit={submit} className="hidden md:block">
      <input value={text} onChange={e => setText(e.target.value)} disabled={disabled}
        aria-label="Type what the teacher says"
        placeholder="Type what the teacher says, press Enter"
        className="h-9 w-[320px] text-sm rounded-lg px-3 bg-white/5 border border-dashed border-white/25
                   text-slate-200 placeholder:text-slate-500 focus:outline-none focus:ring-2
                   focus:ring-amber-400/60 disabled:opacity-50" />
    </form>
  );
}

function StatusPill({ isConnected, isReady, error, reconnecting }) {
  const label = error ? "Error" : isReady ? "Ready" : reconnecting ? "Reconnecting…"
              : isConnected ? "Loading…" : "Connecting…";
  const cls   = error   ? "bg-red-500/10 text-red-300 border-red-400/30"
              : isReady ? "bg-emerald-500/10 text-emerald-300 border-emerald-400/30"
              :           "bg-amber-500/10 text-amber-300 border-amber-400/30";
  const dot   = error   ? "bg-red-400"
              : isReady ? "bg-emerald-400"
              :           "bg-amber-400 animate-pulse";
  return (
    <span className={`inline-flex items-center gap-1.5 h-9 text-sm px-3
                      rounded-lg font-medium border ${cls}`} title={error||label}>
      <span className={`w-2 h-2 rounded-full ${dot}`} />
      {label}
    </span>
  );
}

function MicBtn({ isRecording, isReady, onStart, onStop, error }) {
  return (
    <motion.button whileTap={{ scale:.95 }}
      onClick={isRecording ? onStop : onStart}
      disabled={!isReady && !isRecording}
      title={error || undefined}
      className={`flex items-center gap-2 h-9 text-sm px-4 rounded-lg font-bold transition-all border
        ${isRecording
          ? "bg-red-500 text-white border-red-400"
          : "bg-amber-400 text-slate-900 border-amber-300 hover:bg-amber-300"}
        disabled:opacity-40 disabled:cursor-not-allowed`}>
      <svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
        {isRecording
          ? <rect x="6" y="6" width="12" height="12" rx="2"/>
          : <path d="M12 1a4 4 0 0 1 4 4v6a4 4 0 0 1-8 0V5a4 4 0 0 1 4-4zm6 10.75a.75.75 0 0 1 .75.75 7 7 0 0 1-13.5 0 .75.75 0 0 1 1.5 0 5.5 5.5 0 0 0 11 0 .75.75 0 0 1 .75-.75zM11.25 19v2.25h-2a.75.75 0 0 0 0 1.5h5.5a.75.75 0 0 0 0-1.5h-2V19h-1.5z"/>
        }
      </svg>
      {isRecording ? "Listening — stop" : "Start mic"}
    </motion.button>
  );
}
