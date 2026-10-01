/**
 * src/components/ScrapbookCard.jsx
 * Renders the scrapbook card. Exports partitionAssets() for App.jsx side panels.
 */

import { motion, AnimatePresence } from "framer-motion";
import MapView        from "./MapView.jsx";
import Timeline       from "./Timeline.jsx";
import FeedbackButton from "./FeedbackButton.jsx";

function randomRotation() {
  return (Math.random() * 5 - 2).toFixed(1);
}

export function partitionAssets(assets = []) {
  const images    = assets.filter(a => a.asset_type === "image" || a.asset_type === "person");
  const maps      = assets.filter(a => a.asset_type === "map");
  const timelines = assets.filter(a => a.asset_type === "timeline" || a.asset_type === "fact" || a.asset_type === "diagram");
  return { images, maps, timelines };
}

export default function ScrapbookCard({ card, onFeedback }) {
  if (!card) return null;

  const isFallback = card.action === "show_fallback";
  const meta       = card.metadata  || {};
  const assets     = card.assets    || [];

  const displayAssets = isFallback
    ? [
        ...(card.images || []).map(img => ({
          asset_type:     "image",
          asset_url:      img.url,
          source:         img.source,
          display_config: { title: img.title || "" },
        })),
        ...(card.facts || []).map(fact => ({
          asset_type:     "fact",
          asset_url:      fact.url,
          source:         "tavily",
          display_config: { title: fact.title, content: fact.content },
        })),
      ]
    : assets;

  const rotation = randomRotation();

  return (
    <AnimatePresence mode="wait">
      <motion.div
        key={card.concept_id || card.query || Math.random()}
        initial={{ opacity: 0, rotate: parseFloat(rotation) - 4, scale: 0.88, y: 30 }}
        animate={{ opacity: 1, rotate: parseFloat(rotation),      scale: 1,    y: 0  }}
        exit={{    opacity: 0, rotate: parseFloat(rotation) + 4, scale: 0.92, y: -20 }}
        transition={{ type: "spring", stiffness: 200, damping: 22 }}
        className="scrapbook-card"
        style={{ rotate: `${rotation}deg` }}
      >
        <div className="pin" aria-hidden="true" />

        {isFallback && (
          <span className="fallback-badge">Live Search</span>
        )}

        <h2 className="scrapbook-heading">
          {isFallback ? (card.query || "Live Result") : (meta.title || "Concept")}
        </h2>

        {meta.summary && (
          <p className="scrapbook-body mb-3">{meta.summary}</p>
        )}

        {meta.relatable_example && (
          <div className="mt-2 p-2 bg-amber-50 border-l-4 border-amber-400 rounded">
            <p className="text-xs font-semibold text-amber-700 uppercase tracking-wide mb-0.5">
              Real-life example
            </p>
            <p className="scrapbook-body text-sm">{meta.relatable_example}</p>
          </div>
        )}

        {meta.interesting_fact && (
          <div className="mt-2 p-2 bg-emerald-50 border-l-4 border-emerald-500 rounded">
            <p className="text-xs font-semibold text-emerald-700 uppercase tracking-wide mb-0.5">
              Did you know?
            </p>
            <p className="scrapbook-body text-sm">{meta.interesting_fact}</p>
          </div>
        )}

        {displayAssets.map((asset, idx) => (
          <AssetRenderer key={idx} asset={asset} />
        ))}

        <div className="mt-4 flex justify-end">
          <FeedbackButton
            conceptId={card.concept_id}
            transcriptSnippet={card.transcript_snippet || ""}
            onFeedback={onFeedback}
          />
        </div>
      </motion.div>
    </AnimatePresence>
  );
}

function AssetRenderer({ asset }) {
  const { asset_type, asset_url, display_config = {} } = asset;

  if (asset_type === "image" || asset_type === "person") {
    return (
      <figure className="my-3">
        <img
          src={asset_url}
          alt={display_config.title || display_config.description || "concept image"}
          className="scrapbook-image"
          loading="lazy"
          onError={e => { e.target.style.display = "none"; }}
        />
        {(display_config.title || display_config.credit) && (
          <figcaption className="text-xs text-stone-400 mt-1 italic text-center">
            {display_config.title || ""}{display_config.credit ? ` — ${display_config.credit}` : ""}
          </figcaption>
        )}
      </figure>
    );
  }

  if (asset_type === "map") {
    return <MapView config={display_config} className="my-3" />;
  }

  if (asset_type === "timeline") {
    return (
      <Timeline
        facts={display_config.content ? [display_config] : []}
        className="my-3"
      />
    );
  }

  if (asset_type === "fact" || asset_type === "diagram") {
    return (
      <div className="my-2 p-2 bg-stone-50 border border-stone-200 rounded text-sm scrapbook-body">
        {display_config.title && (
          <p className="font-semibold text-stone-700 mb-1">{display_config.title}</p>
        )}
        {display_config.content && (
          <p className="text-stone-600 line-clamp-4">{display_config.content}</p>
        )}
        {asset_url && (
          <a href={asset_url} target="_blank" rel="noopener noreferrer"
             className="text-xs text-blue-600 hover:underline mt-1 block">
            Read more ↗
          </a>
        )}
      </div>
    );
  }

  return null;
}
