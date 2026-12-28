/**
 * src/components/StoryboardStage.jsx
 * ───────────────────────────────────
 * The smart-board view of one topic's storyboard.
 *
 * A storyboard is an ordered list of "beats"; the stage shows one beat at a
 * time, large enough to read from the back of a classroom. The beat changes
 *   - by itself, when the teacher says one of the beat's trigger words
 *     (the server sends a "beat" message), or
 *   - by hand: tap a chip, or use ← / → or a presenter clicker (PageUp/PageDown).
 *
 * Inside a beat, elements appear one by one as the teacher talks about them
 * (the server sends "reveal"); picking a beat by hand shows all of it.
 *
 * Structured beats (facts, timeline, map, comparison, flow) are drawn here from
 * data, so they are always sharp and need no download. Each beat type has its
 * own accent colour, so the board visibly changes as the lesson moves on.
 */

import { Suspense, lazy, useEffect, useMemo, useRef } from "react";
import { AnimatePresence, motion } from "framer-motion";

// Mapbox is heavy; load it only when a map beat is first shown.
const MapBeat = lazy(() => import("./MapBeat.jsx"));

// Full class names (not built from parts) so Tailwind keeps them.
const THEME = {
  key_facts: { label: "Key facts", text: "text-amber-300",   solid: "bg-amber-400",   soft: "bg-amber-400/10",   border: "border-amber-400/40",   glow: "bg-amber-500/20" },
  timeline:  { label: "Timeline",  text: "text-violet-300",  solid: "bg-violet-400",  soft: "bg-violet-400/10",  border: "border-violet-400/40",  glow: "bg-violet-500/20" },
  map:       { label: "Map",       text: "text-emerald-300", solid: "bg-emerald-400", soft: "bg-emerald-400/10", border: "border-emerald-400/40", glow: "bg-emerald-500/20" },
  compare:   { label: "Compare",   text: "text-sky-300",     solid: "bg-sky-400",     soft: "bg-sky-400/10",     border: "border-sky-400/40",     glow: "bg-sky-500/20" },
  flow:      { label: "Flow",      text: "text-orange-300",  solid: "bg-orange-400",  soft: "bg-orange-400/10",  border: "border-orange-400/40",  glow: "bg-orange-500/20" },
  image:     { label: "Picture",   text: "text-rose-300",    solid: "bg-rose-400",    soft: "bg-rose-400/10",    border: "border-rose-400/40",    glow: "bg-rose-500/20" },
};

/* ── Reveal ─────────────────────────────────────────────────────────────────────
   A beat builds up piece by piece. `shown` is the set of visible element
   indexes (null = show everything) and `latest` is the one the teacher just
   spoke about. A hidden element keeps its place as a faint empty slot, so the
   layout never jumps when it appears. */

const isShown = (shown, i) => !shown || shown.has(i);

/** Motion props for element i: fade up on first paint (staggered), then follow `shown`. */
function usePart(shown, latest) {
  const first = useRef(true);
  useEffect(() => { first.current = false; }, []);
  return (i) => {
    const visible = isShown(shown, i);
    return {
      initial: { opacity: 0, y: 16 },
      animate: { opacity: visible ? 1 : 0.28, y: 0, scale: latest === i ? [1.04, 1] : 1 },
      transition: { duration: 0.35, ease: "easeOut", delay: first.current ? 0.08 + i * 0.08 : 0 },
      "aria-hidden": visible ? undefined : true,
    };
  };
}

const hideUnless = (visible) => (visible ? undefined : { visibility: "hidden" });
const LATEST = "ring-2 ring-white/70";

/* ── Beat renderers ─────────────────────────────────────────────────────────── */

function KeyFacts({ data, theme, shown, latest }) {
  const part = usePart(shown, latest);
  return (
    <ol className="min-h-full flex flex-col justify-center gap-[2.4vh] list-none m-0 p-0">
      {data.points.map((point, i) => (
        <motion.li key={i} {...part(i)}
                   className={`flex items-center gap-5 rounded-2xl border ${theme.border} ${theme.soft} px-6 py-[1.6vh]
                               ${latest === i ? LATEST : ""}`}>
          <span className={`flex-shrink-0 font-extrabold tabular-nums ${theme.text} text-[clamp(22px,2.6vw,52px)]`}>
            {String(i + 1).padStart(2, "0")}
          </span>
          <span style={hideUnless(isShown(shown, i))}
                className="text-slate-100 leading-snug text-[clamp(18px,2vw,40px)]">{point}</span>
        </motion.li>
      ))}
    </ol>
  );
}

function TimelineBeat({ data, theme, shown, latest }) {
  const part = usePart(shown, latest);
  return (
    <div className="min-h-full flex flex-col justify-center">
      <ol className="relative grid gap-4 list-none m-0 p-0"
          style={{ gridTemplateColumns: `repeat(${data.events.length}, minmax(0, 1fr))` }}>
        {/* axis, drawn through the middle of the year pills */}
        <div className="absolute left-0 right-0 top-[1.05em] h-[3px] rounded bg-white/15
                        text-[clamp(15px,1.5vw,28px)]" aria-hidden="true" />
        {data.events.map((event, i) => {
          const visible = isShown(shown, i);
          return (
            <motion.li key={i} {...part(i)} className="relative flex flex-col items-center text-center">
              <span className={`relative z-10 px-[0.7em] py-1 rounded-full font-extrabold whitespace-nowrap
                                text-[clamp(11px,1.3vw,28px)]
                                ${visible ? `text-slate-900 ${theme.solid}` : "text-transparent bg-slate-600"}`}>
                {event.label}
              </span>
              <span className="w-[3px] h-6 bg-white/15" aria-hidden="true" />
              <div className={`w-full rounded-2xl border ${theme.border} ${theme.soft} px-2 py-4
                               ${latest === i ? LATEST : ""}`}>
                <div style={hideUnless(visible)}>
                  <p className="font-bold text-white leading-snug [overflow-wrap:break-word]
                                text-[clamp(13px,1.35vw,34px)]">{event.title}</p>
                  {event.detail && (
                    <p className="mt-1 text-slate-300 leading-snug text-[clamp(12px,1.15vw,22px)]">{event.detail}</p>
                  )}
                </div>
              </div>
            </motion.li>
          );
        })}
      </ol>
    </div>
  );
}

function Compare({ data, theme, shown, latest }) {
  return (
    <div className="min-h-full flex items-center">
      <motion.div initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }}
                  className="w-full rounded-2xl overflow-hidden border border-white/10">
        <table className="w-full border-collapse text-[clamp(15px,1.6vw,32px)]">
          <thead>
            <tr className={theme.soft}>
              {data.columns.map((col, i) => (
                <th key={i} scope="col"
                    className={`text-left font-bold uppercase tracking-wider px-6 py-[1.6vh]
                                ${theme.text} text-[clamp(12px,1.1vw,22px)]`}>
                  {col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.rows.map((row, r) => {
              const visible = isShown(shown, r);
              return (
                <tr key={r} aria-hidden={visible ? undefined : true}
                    className={`border-t border-white/10 transition-colors duration-700
                                ${latest === r ? theme.soft : r % 2 ? "bg-white/[0.03]" : ""}`}>
                  {row.map((cell, c) => (
                    <td key={c}
                        className={`px-6 py-[1.5vh] leading-snug align-top
                                    ${c === 0 ? "font-bold text-white" : "text-slate-300"}`}>
                      <motion.span className="block" initial={false}
                                   animate={{ opacity: visible ? 1 : 0, x: visible ? 0 : -10 }}
                                   transition={{ duration: 0.3, delay: visible ? c * 0.08 : 0 }}>
                        {cell}
                      </motion.span>
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </motion.div>
    </div>
  );
}

function Flow({ data, theme, shown, latest }) {
  const part = usePart(shown, latest);
  return (
    <ol className="min-h-full flex items-center justify-center gap-3 list-none m-0 p-0">
      {data.steps.map((step, i) => (
        <motion.li key={i} {...part(i)} className="flex items-center gap-3 flex-1 min-w-0">
          <div className={`flex-1 min-w-0 rounded-2xl border ${theme.border} ${theme.soft} px-4 py-6 text-center
                           ${latest === i ? LATEST : ""}`}>
            <span className={`inline-flex items-center justify-center w-[2.2em] h-[2.2em] rounded-full mb-3
                              font-extrabold text-slate-900 ${theme.solid} text-[clamp(13px,1.2vw,24px)]`}>
              {i + 1}
            </span>
            <div style={hideUnless(isShown(shown, i))}>
              <p className="font-bold text-white leading-snug text-[clamp(17px,1.8vw,36px)]">{step.title}</p>
              {step.detail && (
                <p className="mt-2 text-slate-300 leading-snug text-[clamp(12px,1.15vw,22px)]">{step.detail}</p>
              )}
            </div>
          </div>
          {i < data.steps.length - 1 && (
            <svg className={`flex-shrink-0 w-[clamp(20px,2.2vw,44px)] ${theme.text}`} viewBox="0 0 24 24"
                 fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"
                 strokeLinejoin="round" aria-hidden="true">
              <path d="M4 12h16M14 6l6 6-6 6" />
            </svg>
          )}
        </motion.li>
      ))}
    </ol>
  );
}

function ImageBeat({ data, alt }) {
  return (
    <motion.img src={data.url} alt={alt} decoding="async"
                initial={{ opacity: 0, scale: 1.03 }} animate={{ opacity: 1, scale: 1 }}
                transition={{ duration: 0.35 }}
                className="w-full h-full object-contain rounded-2xl bg-black/30" />
  );
}

function BeatBody({ beat, theme, topicText, shown, latest }) {
  const reveal = { shown, latest };
  switch (beat.type) {
    case "key_facts": return <KeyFacts data={beat.data} theme={theme} {...reveal} />;
    case "timeline":  return <TimelineBeat data={beat.data} theme={theme} {...reveal} />;
    case "compare":   return <Compare data={beat.data} theme={theme} {...reveal} />;
    case "flow":      return <Flow data={beat.data} theme={theme} {...reveal} />;
    case "image":     return <ImageBeat data={beat.data} alt={beat.title || topicText} />;
    case "map":
      return (
        <Suspense fallback={<div className="h-full rounded-2xl bg-white/5 animate-pulse" />}>
          <MapBeat data={beat.data} {...reveal} />
        </Suspense>
      );
    default:
      return null;
  }
}

/* ── Stage ──────────────────────────────────────────────────────────────────── */

export default function StoryboardStage({ topicId, topicText, storyboard, beatId, onSelectBeat, revealed, latestPart }) {
  const beats = storyboard.beats;
  const index = Math.max(0, beats.findIndex((b) => b.id === beatId));
  const beat  = beats[index];
  const theme = THEME[beat.type] || THEME.key_facts;

  // Without `revealed` (the /demo page, old storyboards) the whole beat is visible.
  const visible = revealed?.[beat.id];
  const shown   = useMemo(() => (visible ? new Set(visible) : null), [visible]);
  const latest  = latestPart?.[beat.id] ?? null;
  // Beat ids repeat across topics (every topic has a "b1"): the visual must change with the topic too.
  const stageKey = `${topicId ?? topicText}:${beat.id}`;

  // With many beats the strip scrolls; keep the active chip in view.
  const stripRef = useRef(null);
  useEffect(() => {
    // Scroll the strip itself: scrollIntoView would also shift the stage behind it.
    const strip = stripRef.current;
    const chip  = strip?.querySelector('[aria-current="step"]');
    if (!chip) return;
    const left = chip.offsetLeft - strip.offsetLeft - (strip.clientWidth - chip.offsetWidth) / 2;
    strip.scrollTo({ left: Math.max(0, left), behavior: "smooth" });
  }, [stageKey]);

  // ← / → and presenter clickers (PageUp / PageDown)
  useEffect(() => {
    const onKey = (e) => {
      if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;     // Alt+← is the browser's Back
      if (e.target.closest?.("input, select, textarea, [contenteditable]")) return;
      const step = ["ArrowRight", "PageDown"].includes(e.key) ? 1
                 : ["ArrowLeft", "PageUp"].includes(e.key)    ? -1 : 0;
      const next = beats[index + step];
      if (step && next) {
        e.preventDefault();
        onSelectBeat(next.id);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [beats, index, onSelectBeat]);

  return (
    <section className="relative isolate flex flex-col h-[calc(100vh-150px)] min-h-[440px] overflow-hidden
                        rounded-3xl border border-white/10 bg-[#111a33]
                        shadow-[0_30px_80px_-20px_rgba(0,0,0,0.7)]">

      {/* soft glow in the beat's colour */}
      <div className={`pointer-events-none absolute -z-10 -top-40 -right-32 w-[46rem] h-[46rem] rounded-full
                       blur-3xl transition-colors duration-700 ${theme.glow}`} aria-hidden="true" />

      {/* progress: one segment per beat */}
      <div className="flex gap-1.5 px-7 pt-5" aria-hidden="true">
        {beats.map((b, i) => (
          <span key={b.id}
                className={`h-1.5 flex-1 rounded-full transition-colors duration-300
                            ${i <= index ? (THEME[b.type] || theme).solid : "bg-white/10"}`} />
        ))}
      </div>

      {/* heading */}
      <header className="px-8 pt-4 pb-1">
        <p className="flex items-center gap-2.5 font-semibold uppercase tracking-[0.18em]
                      text-[clamp(11px,0.95vw,18px)]">
          <span className="text-slate-400">{topicText}</span>
          <span className="text-slate-600" aria-hidden="true">/</span>
          <span className={theme.text}>{theme.label}</span>
        </p>
        <AnimatePresence mode="wait">
          <motion.h2 key={stageKey}
                     initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }}
                     exit={{ opacity: 0, transition: { duration: 0.1 } }}
                     className="mt-1 font-extrabold tracking-tight text-white leading-tight
                                text-[clamp(24px,2.9vw,58px)]">
            {beat.title || topicText}
          </motion.h2>
        </AnimatePresence>
      </header>

      {/* the visual */}
      <div className="flex-1 min-h-0 px-8 py-4">
        <AnimatePresence mode="wait">
          <motion.div key={stageKey} className="h-full overflow-y-auto overflow-x-hidden"
                      initial={{ opacity: 0 }} animate={{ opacity: 1 }}
                      exit={{ opacity: 0, transition: { duration: 0.12 } }}>
            <BeatBody beat={beat} theme={theme} topicText={topicText} shown={shown} latest={latest} />
          </motion.div>
        </AnimatePresence>
      </div>

      {/* caption */}
      {beat.caption && (
        <p className={`mx-8 mb-4 pl-4 border-l-4 ${theme.border} text-slate-300
                       text-[clamp(14px,1.3vw,26px)]`}>
          {beat.caption}
        </p>
      )}

      {/* beat strip */}
      <nav aria-label="Storyboard beats" ref={stripRef}
           className="px-5 py-3 border-t border-white/10 bg-black/25 flex items-center gap-2 overflow-x-auto">
        {beats.map((b, i) => {
          const active = i === index;
          const t = THEME[b.type] || theme;
          return (
            <button key={b.id} type="button" onClick={() => onSelectBeat(b.id)}
                    aria-current={active ? "step" : undefined}
                    className={`flex-shrink-0 flex items-center gap-2 px-4 py-2 rounded-full border font-medium
                                transition-all text-[clamp(12px,1vw,18px)]
                                ${active
                                  ? `${t.soft} ${t.border} text-white`
                                  : "border-white/10 text-slate-400 hover:text-slate-200 hover:border-white/25"}`}>
              <span className={`w-2.5 h-2.5 rounded-full ${t.solid}`} aria-hidden="true" />
              <span className="max-w-[18ch] truncate">{b.title || t.label}</span>
            </button>
          );
        })}
        <span className="ml-auto flex-shrink-0 pl-3 text-slate-500 tabular-nums text-[clamp(11px,0.9vw,16px)]">
          {index + 1} / {beats.length}
        </span>
      </nav>
    </section>
  );
}
