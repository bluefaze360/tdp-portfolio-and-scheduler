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

import requests
from flask import current_app

log = logging.getLogger(__name__)

GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"
TIMEOUT_SECONDS = 5


def geocode(address):
    """Return (latitude, longitude) for an address, or None if unavailable.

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

    location = data["results"][0]["geometry"]["location"]
    return round(float(location["lat"]), 6), round(float(location["lng"]), 6)
