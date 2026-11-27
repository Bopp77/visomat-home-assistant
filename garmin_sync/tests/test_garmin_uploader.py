"""Tests for the Garmin uploader (dedupe and payload handling)."""

from datetime import UTC, datetime

from garmin_sync.garmin_uploader import GarminUploader, _fmt_gmt
from garmin_sync.mqtt_listener import Measurement


class _FakeGarmin:
    def __init__(self):
        self.uploaded = []
        self.stored = {}

    def get_blood_pressure(self, date_str):
        return {"bloodPressureList": self.stored.get(date_str, [])}

    def set_blood_pressure(self, **kwargs):
        self.uploaded.append(kwargs)


class _FakeConfig:
    def __init__(self):
        self.email = "a@b.de"
        self.password = "secret"
        self.timezone = "Europe/Berlin"
        self.token_path = "~/.garminconnect"


def _measurement(hour=20, minute=0, systolic=120, diastolic=80, pulse=60):
    return Measurement(
        measurement_time=datetime(2026, 8, 18, hour, minute, tzinfo=UTC),
        systolic=systolic,
        diastolic=diastolic,
        pulse=pulse,
    )


def test_upload_when_not_present():
    uploader = GarminUploader(_FakeConfig())
    fake = _FakeGarmin()
    uploader._client = fake
    result = uploader.sync_measurement(_measurement())
    assert result is True
    assert len(fake.uploaded) == 1
    payload = fake.uploaded[0]
    assert payload["systolic"] == 120
    assert payload["diastolic"] == 80
    assert payload["pulse"] == 60
    assert payload["timestamp"].startswith("2026-08-18T22:00")  # UTC+2 Europe/Berlin


def test_upload_skipped_when_already_present():
    uploader = GarminUploader(_FakeConfig())
    fake = _FakeGarmin()
    existing_gmt = _fmt_gmt(_measurement().measurement_time)
    fake.stored["2026-08-18"] = [{"measurementTimestampGMT": existing_gmt}]
    uploader._client = fake
    result = uploader.sync_measurement(_measurement())
    assert result is False
    assert fake.uploaded == []


def test_upload_requires_auth():
    uploader = GarminUploader(_FakeConfig())
    try:
        uploader.sync_measurement(_measurement())
    except RuntimeError as exc:
        assert "not authenticated" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")


def test_is_fatal_auth_error():
    from garmin_sync.garmin_uploader import is_fatal_auth_error

    class CustomException(Exception):
        pass

    exc = CustomException("Normal error")
    assert not is_fatal_auth_error(exc)

    exc_401 = CustomException("API Error 401 - Unauthorized")
    assert is_fatal_auth_error(exc_401)

    exc_mfa = CustomException("MFA-Code required")
    assert is_fatal_auth_error(exc_mfa)

    # Test chained exceptions
    cause_exc = CustomException("API Error 401")
    exc_chain = CustomException("Wrapper error")
    exc_chain.__cause__ = cause_exc
    assert is_fatal_auth_error(exc_chain)


def test_login_fatal_auth_raises():
    import pytest
    from unittest.mock import patch
    from garminconnect import GarminConnectAuthenticationError
    from garmin_sync.garmin_uploader import FatalAuthenticationError

    uploader = GarminUploader(_FakeConfig())
    with patch("garmin_sync.garmin_uploader.Garmin") as mock_garmin:
        mock_instance = mock_garmin.return_value
        mock_instance.login.side_effect = GarminConnectAuthenticationError("API Error 401 - Unauthorized")
        
        with pytest.raises(FatalAuthenticationError) as exc_info:
            uploader.login()
        
        assert "MFA erforderlich" in str(exc_info.value) or "Login" in str(exc_info.value)

