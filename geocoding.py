"""Address -> coordinates lookup.

STUB: will call the Google Geocoding API (server-side, keyed by
GOOGLE_GEOCODING_API_KEY) when an appointment with an address is submitted.
The resulting lat/lng are stored on the appointment for the Maps Embed view.
"""


def geocode(address):
    """Return (latitude, longitude) for an address, or None if unavailable.

    Callers must treat None as "not geocoded yet" and never fail the request
    because of it.
    """
    return None
