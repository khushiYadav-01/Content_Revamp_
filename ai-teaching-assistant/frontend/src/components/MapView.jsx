/**
 * src/components/MapView.jsx
 * ────────────────────────────
 * Renders an interactive map card using react-map-gl + Mapbox (Section 8).
 *
 * The map configuration comes from assets.display_config stored in Postgres:
 *   { place_name, lat, lng, zoom, mapbox_token }
 *
 * If lat/lng are both 0 (placeholder from offline prep), the component uses
 * the Mapbox Geocoding API to look up coordinates for place_name automatically.
 *
 * Map tiles and all geodata come from Mapbox's own servers — nothing is scraped
 * or stored locally (per spec Section 6.5).
 */

import { useState, useEffect } from "react";
import Map, { Marker, Popup, NavigationControl } from "react-map-gl";
import "mapbox-gl/dist/mapbox-gl.css";

const MAPBOX_TOKEN = import.meta.env.VITE_MAPBOX_TOKEN || "";

export default function MapView({ config = {}, className = "" }) {
  const {
    place_name = "",
    lat        = 0,
    lng        = 0,
    zoom       = 5,
  } = config;

  const [coords,      setCoords]      = useState({ lat, lng });
  const [showPopup,   setShowPopup]   = useState(false);
  const [geocodeDone, setGeocodeDone] = useState(false);

  // If lat/lng are both 0, geocode the place_name via Mapbox
  useEffect(() => {
    if ((lat !== 0 || lng !== 0) || !place_name || !MAPBOX_TOKEN) {
      setCoords({ lat, lng });
      setGeocodeDone(true);
      return;
    }

    const query = encodeURIComponent(place_name);
    fetch(
      `https://api.mapbox.com/geocoding/v5/mapbox.places/${query}.json` +
      `?access_token=${MAPBOX_TOKEN}&limit=1`
    )
      .then((r) => r.json())
      .then((data) => {
        const feature = data.features?.[0];
        if (feature) {
          const [gLng, gLat] = feature.center;
          setCoords({ lat: gLat, lng: gLng });
        }
        setGeocodeDone(true);
      })
      .catch(() => setGeocodeDone(true));
  }, [place_name, lat, lng]);

  if (!MAPBOX_TOKEN) {
    return (
      <div className={`rounded border border-amber-300 bg-amber-50 p-3 text-sm text-amber-700 ${className}`}>
        <strong>Map:</strong> {place_name || "location"}{" "}
        <span className="text-xs">(Set VITE_MAPBOX_TOKEN to enable interactive maps)</span>
      </div>
    );
  }

  if (!geocodeDone) {
    return (
      <div className={`h-48 rounded bg-stone-100 flex items-center justify-center text-stone-400 text-sm ${className}`}>
        Loading map…
      </div>
    );
  }

  const hasValidCoords = coords.lat !== 0 || coords.lng !== 0;

  return (
    <div className={`rounded overflow-hidden border border-stone-200 shadow-sm ${className}`} style={{ height: 220 }}>
      <Map
        initialViewState={{
          longitude: hasValidCoords ? coords.lng : 78.9629,
          latitude:  hasValidCoords ? coords.lat : 20.5937,
          zoom:      zoom,
        }}
        style={{ width: "100%", height: "100%" }}
        mapStyle="mapbox://styles/mapbox/outdoors-v12"
        mapboxAccessToken={MAPBOX_TOKEN}
        attributionControl={false}
      >
        <NavigationControl position="top-right" showCompass={false} />

        {hasValidCoords && (
          <>
            <Marker
              longitude={coords.lng}
              latitude={coords.lat}
              anchor="bottom"
              onClick={() => setShowPopup(true)}
            >
              {/* Custom pin SVG */}
              <svg width="28" height="36" viewBox="0 0 28 36" fill="none">
                <ellipse cx="14" cy="34" rx="6" ry="2" fill="rgba(0,0,0,0.15)" />
                <path d="M14 0C8.477 0 4 4.477 4 10c0 8.25 10 22 10 22s10-13.75 10-22C24 4.477 19.523 0 14 0z" fill="#e84040" />
                <circle cx="14" cy="10" r="4" fill="white" />
              </svg>
            </Marker>

            {showPopup && (
              <Popup
                longitude={coords.lng}
                latitude={coords.lat}
                anchor="bottom"
                offset={36}
                onClose={() => setShowPopup(false)}
                closeButton
                closeOnClick={false}
              >
                <p className="font-kalam text-sm font-bold text-stone-800 m-0">{place_name}</p>
              </Popup>
            )}
          </>
        )}
      </Map>
    </div>
  );
}
