"""Address -> coordinates lookup with the Google Geocoding API.

Called once when an appointment with an address is submitted (server-side,
keyed by GOOGLE_GEOCODING_API_KEY). The lat/lng are stored on the
appointment, so showing its map on the owner dashboard (Maps Embed API,
free) never geocodes again.

Without GOOGLE_GEOCODING_API_KEY, geocode() returns None and appointments
simply have no coordinates. `flask geocode-appointments` fills in any that
were missed.
"""

import logging
from datetime import datetime, timezone
from typing import NamedTuple

import requests
from flask import current_app

log = logging.getLogger(__name__)

GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"
TIMEOUT_SECONDS = 5
MAX_ADDRESS_LENGTH = 300

# Google's location_type values that pin a specific address. The others,
# GEOMETRIC_CENTER and APPROXIMATE, are the middle of a street, ZIP, or city.
PRECISE_LOCATION_TYPES = {"ROOFTOP", "RANGE_INTERPOLATED"}


class GeocodeResult(NamedTuple):
    latitude: float
    longitude: float
    # Google's cleaned-up version of the address, e.g.
    # "18115 Campus Way NE, Bothell, WA 98011, USA".
    formatted_address: str
    # True when the pin may not be the job site: Google matched only part of
    # the address (often a corrected typo) or could only place it at the
    # center of an area such as a city or ZIP code.
    approximate: bool


def apply_geocode(appointment, result):
    """Store a GeocodeResult on an appointment (the caller commits)."""
    appointment.latitude = result.latitude
    appointment.longitude = result.longitude
    appointment.geocoded_address = result.formatted_address
    appointment.geocode_approximate = result.approximate
    appointment.geocoded_at = datetime.now(timezone.utc)


def geocode(address):
    """Return a GeocodeResult for an address, or None if unavailable.

    Never raises: callers treat None as "not geocoded" and must not fail the
    request because of it.
    """
    key = current_app.config.get("GOOGLE_GEOCODING_API_KEY")
    address = (address or "").strip()
    if not key or not address:
        return None

    params = {"address": address, "key": key}
    region = current_app.config.get("GEOCODING_REGION")
    if region:
        params["region"] = region  # prefer results in this country

    try:
        response = requests.get(GEOCODE_URL, params=params, timeout=TIMEOUT_SECONDS)
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError):
        log.warning("Geocoding request failed", exc_info=True)
        return None

    status = data.get("status")
    if status != "OK" or not data.get("results"):
        # ZERO_RESULTS is just an address Google can't find; anything else
        # (REQUEST_DENIED, OVER_QUERY_LIMIT, ...) is a setup or quota problem.
        if status != "ZERO_RESULTS":
            log.warning("Geocoding returned %s: %s", status, data.get("error_message", ""))
        return None

    best = data["results"][0]
    geometry = best["geometry"]
    location = geometry["location"]
    return GeocodeResult(
        latitude=round(float(location["lat"]), 6),
        longitude=round(float(location["lng"]), 6),
        formatted_address=best.get("formatted_address") or address,
        approximate=bool(best.get("partial_match"))
        or geometry.get("location_type") not in PRECISE_LOCATION_TYPES,
    )
