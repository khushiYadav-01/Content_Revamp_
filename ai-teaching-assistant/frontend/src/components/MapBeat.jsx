/**
 * src/components/MapBeat.jsx
 * ───────────────────────────
 * Map beat of a storyboard: every place of the beat as a labelled pin, with the
 * view fitted to show them all. Coordinates come from the storyboard, so there
 * is no geocoding call in class.
 *
 * Loaded lazily by StoryboardStage (Mapbox is a large bundle). Without a
 * VITE_MAPBOX_TOKEN the places are listed instead.
 */

import Map, { Marker } from "react-map-gl";
import "mapbox-gl/dist/mapbox-gl.css";

const MAPBOX_TOKEN = import.meta.env.VITE_MAPBOX_TOKEN || "";

function viewFor(places) {
  if (places.length === 1) {
    return { longitude: places[0].lng, latitude: places[0].lat, zoom: 6 };
  }
  const lngs = places.map((p) => p.lng);
  const lats = places.map((p) => p.lat);
  return {
    bounds: [[Math.min(...lngs), Math.min(...lats)], [Math.max(...lngs), Math.max(...lats)]],
    // labels sit above their pins, so leave more room at the top
    fitBoundsOptions: { padding: { top: 90, bottom: 40, left: 110, right: 110 }, maxZoom: 7 },
  };
}

export default function MapBeat({ data }) {
  const { places } = data;

  if (!MAPBOX_TOKEN) {
    return (
      <ul className="h-full flex flex-col justify-center gap-3 list-none m-0 p-0 text-[clamp(16px,1.8vw,34px)]">
        {places.map((p) => (
          <li key={p.name} className="text-stone-800">
            📍 <span className="font-semibold">{p.name}</span>
            {p.note && <span className="text-stone-500"> — {p.note}</span>}
          </li>
        ))}
      </ul>
    );
  }

  return (
    <div className="h-full rounded-xl overflow-hidden border border-amber-200">
      <Map
        // remount when the set of places changes, so the view refits
        key={places.map((p) => p.name).join("|")}
        reuseMaps
        initialViewState={viewFor(places)}
        style={{ width: "100%", height: "100%" }}
        mapStyle="mapbox://styles/mapbox/outdoors-v12"
        projection="mercator"
        mapboxAccessToken={MAPBOX_TOKEN}
        attributionControl={false}
      >
        {places.map((p) => (
          <Marker key={p.name} longitude={p.lng} latitude={p.lat} anchor="bottom">
            <div className="flex flex-col items-center" title={p.note || p.name}>
              <span className="px-2.5 py-1 rounded-lg bg-white/95 border border-amber-400 shadow font-semibold
                               text-stone-800 whitespace-nowrap text-[clamp(12px,1.1vw,20px)]">
                {p.name}
              </span>
              <span className="w-3.5 h-3.5 -mt-0.5 rounded-full bg-red-500 border-2 border-white shadow" />
            </div>
          </Marker>
        ))}
      </Map>
    </div>
  );
}
