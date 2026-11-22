import logging

import httpx
import pytest

from app.geocode import (
    NO_MATCH,
    NOT_IN_CO,
    SERVICE_ERROR,
    CensusGeocoder,
    GeocodeError,
    parse_census_response,
)


def census_payload(state_fips="08", with_layers=True):
    geographies = {
        "States": [{"STATE": state_fips, "GEOID": state_fips, "NAME": "Colorado", "BASENAME": "Colorado"}],
        "Counties": [{"GEOID": f"{state_fips}059", "NAME": "Jefferson County", "BASENAME": "Jefferson"}],
        "119th Congressional Districts": [{"GEOID": f"{state_fips}07", "BASENAME": "7"}],
        "2024 State Legislative Districts - Upper": [{"GEOID": f"{state_fips}020", "BASENAME": "20"}],
        "2024 State Legislative Districts - Lower": [{"GEOID": f"{state_fips}023", "BASENAME": "23"}],
    }
    if not with_layers:
        geographies = {"States": geographies["States"]}
    return {"result": {"addressMatches": [{"geographies": geographies}]}}


def test_parse_colorado_address():
    result = parse_census_response(census_payload())
    assert result.state == "CO"
    assert result.county_fips == "08059"
    assert result.county_name == "Jefferson"
    assert (result.congressional, result.state_senate, result.state_house) == ("7", "20", "23")


def test_parse_non_colorado_is_not_in_co():
    with pytest.raises(GeocodeError) as error:
        parse_census_response(census_payload(state_fips="06"))
    assert error.value.code == NOT_IN_CO


def test_parse_no_matches():
    with pytest.raises(GeocodeError) as error:
        parse_census_response({"result": {"addressMatches": []}})
    assert error.value.code == NO_MATCH


def test_parse_missing_county_layer_is_no_match():
    with pytest.raises(GeocodeError) as error:
        parse_census_response(census_payload(with_layers=False))
    assert error.value.code == NO_MATCH


def test_parse_malformed_payload_is_service_error():
    with pytest.raises(GeocodeError) as error:
        parse_census_response({"unexpected": True})
    assert error.value.code == SERVICE_ERROR


def geocoder_with(handler):
    return CensusGeocoder(transport=httpx.MockTransport(handler))


async def test_lookup_sends_address_and_parses():
    seen = {}

    def handler(request: httpx.Request):
        seen["params"] = dict(request.url.params)
        return httpx.Response(200, json=census_payload())

    result = await geocoder_with(handler).lookup("1600 Pennsylvania St, Denver, CO 80203")
    assert seen["params"]["address"] == "1600 Pennsylvania St, Denver, CO 80203"
    assert seen["params"]["layers"] == "all"
    assert result.county_name == "Jefferson"


async def test_lookup_upstream_error_is_service_error():
    with pytest.raises(GeocodeError) as error:
        await geocoder_with(lambda request: httpx.Response(500)).lookup("123 Main St")
    assert error.value.code == SERVICE_ERROR


async def test_lookup_timeout_is_service_error():
    def handler(request):
        raise httpx.ConnectTimeout("slow")

    with pytest.raises(GeocodeError) as error:
        await geocoder_with(handler).lookup("123 Main St")
    assert error.value.code == SERVICE_ERROR


async def test_lookup_invalid_json_is_service_error():
    with pytest.raises(GeocodeError) as error:
        await geocoder_with(lambda request: httpx.Response(200, text="not json")).lookup("123 Main St")
    assert error.value.code == SERVICE_ERROR


async def test_address_never_appears_in_logs(caplog):
    address = "742 Evergreen Terrace Unique Marker, Denver, CO 80203"
    caplog.set_level(logging.DEBUG)
    await geocoder_with(lambda request: httpx.Response(200, json=census_payload())).lookup(address)
    assert address not in caplog.text
    assert "Unique Marker" not in caplog.text
    assert logging.getLogger("httpx").level >= logging.WARNING
