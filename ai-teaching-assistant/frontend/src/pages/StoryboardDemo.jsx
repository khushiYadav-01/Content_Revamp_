/**
 * src/pages/StoryboardDemo.jsx  —  open /demo
 * ────────────────────────────────────────────
 * Preview of the storyboard stage with a hand-written sample, so the board can
 * be checked without the backend, the database or a microphone.
 *
 * The sample has the same shape the server sends for a topic in "ready"
 * (see app/prep/storyboard.py). Step through it with the chips or ← / →.
 */

import { useState } from "react";
import StoryboardStage from "../components/StoryboardStage.jsx";

const SAMPLE_IMAGE =
  "data:image/svg+xml;utf8," +
  encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900">
       <rect width="1600" height="900" fill="#e7dcc3"/>
       <text x="800" y="450" font-family="sans-serif" font-size="56" fill="#78716c"
             text-anchor="middle">Approved image goes here</text>
     </svg>`
  );

const SAMPLE = {
  topic_text: "Major sites",
  storyboard: {
    version: 1,
    beats: [
      {
        id: "b1", type: "map", title: "Where the sites are",
        caption: "The sites spread from Punjab and Sindh down to Gujarat.",
        triggers: ["harappa", "mohenjodaro", "lothal"],
        data: { places: [
          { name: "Harappa",      lat: 30.63, lng: 72.87, note: "Ravi river, Punjab" },
          { name: "Mohenjo-daro", lat: 27.33, lng: 68.14, note: "Indus river, Sindh" },
          { name: "Kalibangan",   lat: 29.47, lng: 74.13, note: "Ghaggar river, Rajasthan" },
          { name: "Rakhigarhi",   lat: 29.29, lng: 76.11, note: "Haryana" },
          { name: "Dholavira",    lat: 23.89, lng: 70.21, note: "Rann of Kutch, Gujarat" },
          { name: "Lothal",       lat: 22.52, lng: 72.25, note: "Bhogava river, Gujarat" },
        ] },
      },
      {
        id: "b2", type: "timeline", title: "When they were found",
        caption: "Harappa was found first, which is why it is called the Harappan civilization.",
        triggers: ["daya ram sahni", "1921", "banerji"],
        data: { events: [
          { label: "1921", title: "Harappa",      detail: "Daya Ram Sahni" },
          { label: "1922", title: "Mohenjo-daro", detail: "R. D. Banerji" },
          { label: "1953", title: "Kalibangan",   detail: "A. Ghosh" },
          { label: "1954", title: "Lothal",       detail: "S. R. Rao" },
          { label: "1967", title: "Dholavira",    detail: "J. P. Joshi" },
        ] },
      },
      {
        id: "b3", type: "compare", title: "Site and its famous find",
        caption: "Match each site with its river and its best-known find.",
        triggers: ["great bath", "dockyard", "ploughed field"],
        data: {
          columns: ["Site", "River", "Famous for"],
          rows: [
            ["Harappa",      "Ravi",    "Granaries, cemetery R-37"],
            ["Mohenjo-daro", "Indus",   "Great Bath, Dancing Girl"],
            ["Lothal",       "Bhogava", "Dockyard"],
            ["Kalibangan",   "Ghaggar", "Ploughed field, fire altars"],
            ["Dholavira",    "—",       "Water reservoirs, signboard"],
          ],
        },
      },
      {
        id: "b4", type: "image", title: "The Great Bath",
        caption: "Notice the steps on two sides and the brick lining.",
        triggers: ["snanagar"],
        data: { asset_id: "sample", url: SAMPLE_IMAGE },
      },
      {
        id: "b5", type: "flow", title: "How a city was laid out",
        caption: "The same plan repeats across the major sites.",
        triggers: ["citadel", "lower town", "drainage"],
        data: { steps: [
          { title: "Citadel",     detail: "Raised western part with public buildings" },
          { title: "Lower town",  detail: "Homes on a grid of straight streets" },
          { title: "Drainage",    detail: "Covered drains along every street" },
        ] },
      },
      {
        id: "b6", type: "key_facts", title: "Remember for the exam",
        caption: "",
        triggers: ["rakhigarhi", "unesco"],
        data: { points: [
          "Harappa was the first site to be excavated, in 1921.",
          "Lothal had a dockyard and traded by sea.",
          "Kalibangan gives the earliest evidence of a ploughed field.",
          "Dholavira became a UNESCO World Heritage Site in 2021.",
        ] },
      },
    ],
  },
};

export default function StoryboardDemo() {
  const [beatId, setBeatId] = useState(SAMPLE.storyboard.beats[0].id);

  return (
    <div className="min-h-screen px-4 py-3 text-slate-200"
         style={{ background: "radial-gradient(1200px 600px at 15% -10%, #1b2a55 0%, transparent 60%), #0b1020" }}>
      <p className="mb-2 text-xs text-slate-500">
        Storyboard preview with sample data. In class the beat follows what the teacher says.
      </p>
      <div className="max-w-[1800px] mx-auto">
        <StoryboardStage topicText={SAMPLE.topic_text} storyboard={SAMPLE.storyboard}
                         beatId={beatId} onSelectBeat={setBeatId} />
      </div>
    </div>
  );
}
