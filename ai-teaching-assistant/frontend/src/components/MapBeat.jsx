/**
 * src/components/MapBeat.jsx
 * ───────────────────────────
 * Map beat of a storyboard. The map opens on the whole region; a pin drops for
 * each place as the teacher names it, and the camera flies there. With nothing
 * held back (a beat picked by hand) every place is shown and the view fits
 * them all. Coordinates come from the storyboard, so there is no geocoding
 * call in class.
 *
 * Loaded lazily by StoryboardStage (Mapbox is a large bundle). Without a
 * VITE_MAPBOX_TOKEN the places are listed instead.
 */

import { useEffect, useRef, useState } from "react";
import Map, { Marker } from "react-map-gl";
import "mapbox-gl/dist/mapbox-gl.css";

const MAPBOX_TOKEN = import.meta.env.VITE_MAPBOX_TOKEN || "";
const FLY_ZOOM = 5.6;      // close enough to place it, wide enough to keep its neighbours in view
// labels sit above their pins, so leave more room at the top
const FIT = { padding: { top: 90, bottom: 40, left: 110, right: 110 }, maxZoom: 7 };

function boundsOf(places) {
  const lngs = places.map((p) => p.lng);
  const lats = places.map((p) => p.lat);
  return [[Math.min(...lngs), Math.min(...lats)], [Math.max(...lngs), Math.max(...lats)]];
}

function viewFor(places) {
  if (places.length === 1) {
    return { longitude: places[0].lng, latitude: places[0].lat, zoom: 6 };
  }
  return { bounds: boundsOf(places), fitBoundsOptions: FIT };
}

export default function MapBeat({ data, shown, latest }) {
  const { places } = data;
  const mapRef = useRef(null);
  const [ready, setReady] = useState(false);     // the map exists; before that there is nothing to move
  const visible = places.filter((_, i) => !shown || shown.has(i));
  const everything = visible.length === places.length;

  // Follow the teacher: fly to the place just named; once all are up, show them together.
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    if (latest != null && places[latest] && !everything) {
      map.flyTo({ center: [places[latest].lng, places[latest].lat], zoom: FLY_ZOOM, duration: 1400, essential: true });
    } else if (everything && places.length > 1) {
      map.fitBounds(boundsOf(places), { ...FIT, duration: 1200, essential: true });
    }
  }, [latest, everything, places, ready]);

  if (!MAPBOX_TOKEN) {
    return (
      <ul className="h-full flex flex-col justify-center gap-3 list-none m-0 p-0 text-[clamp(16px,1.8vw,34px)]">
        {visible.map((p) => (
          <li key={`${p.name}|${p.lng}|${p.lat}`} className="pin-drop text-slate-100">
            📍 <span className="font-semibold">{p.name}</span>
            {p.note && <span className="text-slate-400"> — {p.note}</span>}
          </li>
        ))}
      </ul>
    );
  }

  return (
    <div className="h-full rounded-2xl overflow-hidden border border-white/10">
      <Map
        ref={mapRef}
        // remount when the set of places changes, so the view refits
        key={places.map((p) => `${p.name}@${p.lng},${p.lat}`).join("|")}
        reuseMaps
        onLoad={() => setReady(true)}
        initialViewState={viewFor(places)}
        style={{ width: "100%", height: "100%" }}
        mapStyle="mapbox://styles/mapbox/outdoors-v12"
        projection="mercator"
        mapboxAccessToken={MAPBOX_TOKEN}
        attributionControl={false}
      >
        {places.map((p, i) => (!shown || shown.has(i)) && (
          <Marker key={i} longitude={p.lng} latitude={p.lat} anchor="bottom"
                  style={{ zIndex: latest === i ? 2 : 1 }}>
            <div className="pin-drop flex flex-col items-center" title={p.note || p.name}>
              <span className={`px-2.5 py-1 rounded-lg bg-white/95 border shadow font-semibold text-stone-800
                                whitespace-nowrap text-center text-[clamp(12px,1.1vw,20px)]
                                ${latest === i ? "border-emerald-500 ring-4 ring-emerald-400/50" : "border-amber-400"}`}>
                {p.name}
                {latest === i && p.note && (
                  <span className="block font-normal text-stone-600 text-[0.8em]">{p.note}</span>
                )}
              </span>
              <span className="w-3.5 h-3.5 -mt-0.5 rounded-full bg-red-500 border-2 border-white shadow" />
            </div>
          </Marker>
        ))}
      </Map>
    </div>
  );
}
