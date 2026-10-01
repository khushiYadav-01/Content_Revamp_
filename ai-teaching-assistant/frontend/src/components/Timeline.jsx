/**
 * src/components/Timeline.jsx
 * ─────────────────────────────
 * Renders a vertical scrapbook-style timeline for concepts whose
 * visual_type includes "timeline".
 *
 * Receives an array of fact objects (from Tavily or pre-indexed assets):
 *   [{ title, content, url? }, ...]
 *
 * Each item is displayed as a node on a vertical line with a Framer Motion
 * stagger animation — items appear one after another like being pinned.
 */

import { motion } from "framer-motion";

const containerVariants = {
  hidden: {},
  show: {
    transition: { staggerChildren: 0.15 },
  },
};

const itemVariants = {
  hidden: { opacity: 0, x: -20 },
  show:   { opacity: 1, x: 0, transition: { type: "spring", stiffness: 180, damping: 18 } },
};

export default function Timeline({ facts = [], title = "Timeline", className = "" }) {
  if (!facts || facts.length === 0) return null;

  return (
    <div className={`my-3 ${className}`}>
      {title && (
        <p className="font-kalam text-base font-bold text-stone-700 mb-2">{title}</p>
      )}

      {/* Vertical guide line */}
      <div className="relative">
        <div
          className="absolute left-3 top-0 bottom-0 w-0.5 bg-amber-300"
          aria-hidden="true"
        />

        <motion.ol
          className="space-y-3 pl-8 list-none m-0"
          variants={containerVariants}
          initial="hidden"
          animate="show"
        >
          {facts.map((fact, idx) => (
            <motion.li key={idx} variants={itemVariants} className="relative">
              {/* Timeline dot */}
              <span
                className="absolute -left-5 top-1.5 w-3 h-3 rounded-full bg-amber-400 border-2 border-white shadow-sm"
                aria-hidden="true"
              />

              <div className="bg-amber-50 border border-amber-200 rounded p-2 shadow-sm">
                {fact.title && (
                  <p className="font-semibold text-stone-800 text-sm mb-0.5 leading-snug">
                    {fact.title}
                  </p>
                )}
                {fact.content && (
                  <p className="text-stone-600 text-xs leading-relaxed line-clamp-3">
                    {fact.content}
                  </p>
                )}
                {fact.url && (
                  <a
                    href={fact.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-xs text-blue-500 hover:underline mt-1 block"
                  >
                    Source ↗
                  </a>
                )}
              </div>
            </motion.li>
          ))}
        </motion.ol>
      </div>
    </div>
  );
}
