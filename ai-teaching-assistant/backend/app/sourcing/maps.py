"""
app/sourcing/maps.py
─────────────────────
Mapbox / Leaflet.js map configuration builder (Section 6.5).

Maps don't need any content fetching — Mapbox / Leaflet already ship with
complete world map data. The concept just needs a location name or
coordinates; the frontend renders and highlights it directly.

The dict returned here is stored in assets.display_config (JSONB) and
consumed by the React <MapView /> component via react-map-gl / Leaflet.

Test independently:
    cd backend
    python -c "
    from app.sourcing.maps import build_map_config
    print(build_map_config('Tropic of Cancer', lat=23.5, lng=77.0, zoom=5))
    "
"""

import os
from dotenv import load_dotenv

load_dotenv()

_MAPBOX_TOKEN = os.getenv("MAPBOX_ACCESS_TOKEN", "")


def build_map_config(
    place_name: str,
    lat: float,
    lng: float,
    zoom: int = 6,
    highlight_region: str | None = None,
) -> dict:
    """
    Build a map configuration dict for a geographic location.

    Parameters
    ----------
    place_name        : Human-readable location label (e.g. "Tropic of Cancer")
    lat               : Latitude of the focal point
    lng               : Longitude of the focal point
    zoom              : Initial zoom level (1–20; 6 is good for country-level)
    highlight_region  : Optional GeoJSON region name to highlight (future use)

    Returns
    -------
    dict — stored in assets.display_config and passed to the frontend MapView.
    """
    return {
        "type":             "map",
        "place_name":       place_name,
        "lat":              lat,
        "lng":              lng,
        "zoom":             zoom,
        "mapbox_token":     _MAPBOX_TOKEN,
        "highlight_region": highlight_region,
    }


def build_map_config_from_llm(llm_map_hint: dict) -> dict:
    """
    Convenience wrapper when the LLM returns a map hint in concept JSON.
    Expects llm_map_hint to have at minimum: place_name, lat, lng.
    """
    return build_map_config(
        place_name=llm_map_hint.get("place_name", ""),
        lat=float(llm_map_hint.get("lat", 0.0)),
        lng=float(llm_map_hint.get("lng", 0.0)),
        zoom=int(llm_map_hint.get("zoom", 6)),
        highlight_region=llm_map_hint.get("highlight_region"),
    )
