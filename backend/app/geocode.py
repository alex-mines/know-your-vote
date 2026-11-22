import logging
from dataclasses import dataclass

import httpx

CENSUS_URL = "https://geocoding.geo.census.gov/geocoder/geographies/onelineaddress"
TIMEOUT_SECONDS = 5.0
COLORADO_FIPS = "08"

# The httpx logger prints full request URLs, and the address is part of the URL.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)


class GeocodeError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


NOT_IN_CO = "NOT_IN_CO"
NO_MATCH = "NO_MATCH"
SERVICE_ERROR = "SERVICE_ERROR"


@dataclass(frozen=True)
class GeocodeResult:
    state: str
    county_fips: str
    county_name: str
    congressional: str
    state_senate: str
    state_house: str

    def as_dict(self) -> dict:
        return self.__dict__.copy()


def _find_layer(geographies: dict, needle: str) -> dict | None:
    for name, entries in geographies.items():
        if needle in name and entries:
            return entries[0]
    return None


def _district_id(entry: dict | None) -> str:
    if not entry:
        return ""
    for key in ("BASENAME", "NAME", "GEOID"):
        if entry.get(key):
            return str(entry[key])
    return ""


def parse_census_response(payload: dict) -> GeocodeResult:
    try:
        matches = payload["result"]["addressMatches"]
    except (KeyError, TypeError) as error:
        raise GeocodeError(SERVICE_ERROR) from error
    if not matches:
        raise GeocodeError(NO_MATCH)
    geographies = matches[0].get("geographies") or {}
    state_entry = _find_layer(geographies, "States")
    county_entry = _find_layer(geographies, "Counties")
    if not state_entry or not county_entry:
        raise GeocodeError(NO_MATCH)
    if str(state_entry.get("STATE") or state_entry.get("GEOID")) != COLORADO_FIPS:
        raise GeocodeError(NOT_IN_CO)
    return GeocodeResult(
        state="CO",
        county_fips=str(county_entry.get("GEOID", "")),
        county_name=str(county_entry.get("BASENAME") or county_entry.get("NAME", "")),
        congressional=_district_id(_find_layer(geographies, "Congressional Districts")),
        state_senate=_district_id(_find_layer(geographies, "Legislative Districts - Upper")),
        state_house=_district_id(_find_layer(geographies, "Legislative Districts - Lower")),
    )


class CensusGeocoder:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        self._transport = transport

    async def lookup(self, address: str) -> GeocodeResult:
        params = {
            "address": address,
            "benchmark": "Public_AR_Current",
            "vintage": "Current_Current",
            "layers": "all",
            "format": "json",
        }
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, transport=self._transport) as client:
                response = await client.get(CENSUS_URL, params=params)
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise GeocodeError(SERVICE_ERROR) from error
        return parse_census_response(payload)
