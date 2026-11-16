import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.models import Profile

FIXTURE = Path(__file__).resolve().parents[2] / "shared" / "fixtures" / "profile.sample.json"


def load():
    return json.loads(FIXTURE.read_text())


def test_sample_profile_from_frontend_validates():
    Profile.model_validate(load())


def test_rejects_non_colorado_state():
    data = load()
    data["location"]["state"] = "CA"
    with pytest.raises(ValidationError):
        Profile.model_validate(data)


def test_rejects_out_of_range_stance():
    data = load()
    data["answers"][0]["stance"] = 3
    with pytest.raises(ValidationError):
        Profile.model_validate(data)


def test_rejects_extra_fields_such_as_raw_address():
    data = load()
    data["location"]["address"] = "1 Main St"
    with pytest.raises(ValidationError):
        Profile.model_validate(data)


def test_rejects_bad_hash():
    data = load()
    data["profile_hash"] = "abc"
    with pytest.raises(ValidationError):
        Profile.model_validate(data)


def test_rejects_non_complete_status():
    data = load()
    data["status"] = "draft"
    with pytest.raises(ValidationError):
        Profile.model_validate(data)


def test_importance_unsure_is_required_and_a_list_of_topic_ids():
    data = load()
    assert data["importance_unsure"], "sample should include a topic the user was not sure how to rank"
    Profile.model_validate(data)
    del data["importance_unsure"]
    with pytest.raises(ValidationError):
        Profile.model_validate(data)
