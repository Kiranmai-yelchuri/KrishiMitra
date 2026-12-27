import asyncio
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import settings
from app.main import app
from app.schemas.phase1 import (
    ReportRequest,
    TechnicalDetails,
    TreatmentSchedule,
    TreatmentScheduleOption,
    UploadResponse,
)
from app.schemas.phase2 import ImageMetadata
from app.services.auth.security import create_access_token
from app.services.history_service import save_diagnosis_record
from app.services.observability import reset_observability_client, trace_endpoint
from app.services.report.pdf_service import generate_crop_report_pdf


SAMPLE_OPEN_METEO_FORECAST = {
    "latitude": 16.31,
    "longitude": 80.44,
    "timezone": "Asia/Kolkata",
    "timezone_abbreviation": "IST",
    "current_units": {
        "time": "iso8601",
        "temperature_2m": "°C",
        "relative_humidity_2m": "%",
        "precipitation": "mm",
        "rain": "mm",
        "wind_speed_10m": "km/h",
    },
    "current": {
        "time": "2026-12-26T13:00",
        "temperature_2m": 31.4,
        "relative_humidity_2m": 84,
        "precipitation": 1.2,
        "rain": 1.2,
        "wind_speed_10m": 12.5,
    },
    "daily_units": {
        "time": "iso8601",
        "temperature_2m_max": "°C",
        "temperature_2m_min": "°C",
        "precipitation_sum": "mm",
        "precipitation_probability_max": "%",
        "wind_speed_10m_max": "km/h",
    },
    "daily": {
        "time": ["2026-12-26", "2026-12-27"],
        "temperature_2m_max": [33.0, 32.5],
        "temperature_2m_min": [22.1, 21.8],
        "precipitation_sum": [6.5, 0.0],
        "precipitation_probability_max": [70, 15],
        "wind_speed_10m_max": [18.0, 14.0],
    },
}

SAMPLE_GEOCODING_RESULT = {
    "results": [
        {
            "name": "Guntur",
            "latitude": 16.3067,
            "longitude": 80.4365,
            "country": "India",
            "admin1": "Andhra Pradesh",
            "timezone": "Asia/Kolkata",
        }
    ]
}


class InsertResult:
    def __init__(self, inserted_id: ObjectId):
        self.inserted_id = inserted_id


class FakeCursor:
    def __init__(self, docs: list[dict[str, Any]]):
        self._docs = list(docs)

    def sort(self, field: str, direction: int) -> "FakeCursor":
        self._docs.sort(key=lambda d: d.get(field, ""), reverse=(direction < 0))
        return self

    def skip(self, count: int) -> "FakeCursor":
        self._docs = self._docs[count:]
        return self

    def limit(self, count: int) -> "FakeCursor":
        self._docs = self._docs[:count]
        return self

    async def to_list(self, length: int | None = None) -> list[dict[str, Any]]:
        if length is None:
            return deepcopy(self._docs)
        return deepcopy(self._docs[:length])


class FakeCollection:
    def __init__(self, should_fail: bool = False):
        self.docs: list[dict[str, Any]] = []
        self.should_fail = should_fail

    def _matches(self, doc: dict[str, Any], query: dict[str, Any]) -> bool:
        return all(doc.get(k) == v for k, v in query.items())

    async def find_one(self, query: dict[str, Any]) -> dict[str, Any] | None:
        if self.should_fail:
            raise RuntimeError("Simulated MongoDB read error")
        for doc in self.docs:
            if self._matches(doc, query):
                return deepcopy(doc)
        return None

    async def insert_one(self, doc: dict[str, Any]) -> InsertResult:
        if self.should_fail:
            raise RuntimeError("Simulated MongoDB write error")
        new_doc = deepcopy(doc)
        new_doc["_id"] = new_doc.get("_id") or ObjectId()
        self.docs.append(new_doc)
        return InsertResult(new_doc["_id"])

    async def count_documents(self, query: dict[str, Any]) -> int:
        if self.should_fail:
            raise RuntimeError("Simulated MongoDB count error")
        return sum(1 for doc in self.docs if self._matches(doc, query))

    def find(self, query: dict[str, Any]) -> FakeCursor:
        return FakeCursor([doc for doc in self.docs if self._matches(doc, query)])


class FakeDatabase:
    def __init__(self):
        self.collections = {
            "users": FakeCollection(),
            "crop_health_history": FakeCollection(),
        }

    def __getitem__(self, name: str) -> FakeCollection:
        return self.collections[name]


@pytest.fixture
def phase2_client():
    fake_db = FakeDatabase()
    with (
        patch.object(settings, "MONGODB_URI", ""),
        patch.object(settings, "JWT_SECRET", "phase2-unit-test-secret-not-for-prod-123"),
        patch("app.services.auth.security.get_database", return_value=fake_db),
        patch("app.services.history_service.get_database", return_value=fake_db),
    ):
        with TestClient(app) as client:
            yield client, fake_db


def _make_mock_async_client(handler):
    transport = httpx.MockTransport(handler)
    return httpx.AsyncClient(transport=transport)


# ---------------------------------------------------------------------------
# Module 5: Weather Tests
# ---------------------------------------------------------------------------


def test_weather_valid_coordinates(phase2_client):
    client, _ = phase2_client

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.open-meteo.com"
        assert request.url.params["latitude"] == "16.31"
        assert request.url.params["longitude"] == "80.44"
        assert "temperature_2m" in request.url.params["current"]
        assert "relative_humidity_2m" in request.url.params["current"]
        assert "precipitation" in request.url.params["current"]
        assert "rain" in request.url.params["current"]
        assert "wind_speed_10m" in request.url.params["current"]
        return httpx.Response(200, json=SAMPLE_OPEN_METEO_FORECAST)

    with patch(
        "app.services.weather_service.httpx.AsyncClient",
        return_value=_make_mock_async_client(handler),
    ):
        res = client.get("/weather", params={"lat": 16.31, "lon": 80.44, "language": "en"})

    assert res.status_code == 200
    body = res.json()
    assert body["source"] == "open-meteo"
    assert body["location"]["timezone"] == "Asia/Kolkata"
    assert body["current"]["time"] == "2026-12-26T13:00"
    assert body["current"]["temperature_2m"] == 31.4
    assert body["current_units"]["temperature_2m"] == "°C"
    assert body["current_units"]["wind_speed_10m"] == "km/h"
    assert len(body["forecast"]) == 2
    assert body["forecast"][0]["date"] == "2026-12-26"
    assert body["forecast_units"]["precipitation_sum"] == "mm"
    # Current conditions and forecast are strictly separate objects.
    assert "temperature_2m_max" not in body["current"]
    assert "relative_humidity_2m" not in body["forecast"][0]
    assert len(body["advisory_notes"]) >= 1


def test_weather_valid_location_geocoding_telugu(phase2_client):
    client, _ = phase2_client

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "geocoding-api.open-meteo.com":
            assert request.url.params["name"] == "Guntur"
            return httpx.Response(200, json=SAMPLE_GEOCODING_RESULT)
        return httpx.Response(200, json=SAMPLE_OPEN_METEO_FORECAST)

    with patch(
        "app.services.weather_service.httpx.AsyncClient",
        return_value=_make_mock_async_client(handler),
    ):
        res = client.get("/weather", params={"location": "Guntur", "language": "te"})

    assert res.status_code == 200
    body = res.json()
    assert body["location"]["name"] == "Guntur"
    assert body["location"]["country"] == "India"
    assert body["location"]["admin1"] == "Andhra Pradesh"
    assert any("\u0c00" <= ch <= "\u0c7f" for ch in " ".join(body["advisory_notes"]))


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"lat": 16.3},
        {"lon": 80.4},
        {"lat": 95.0, "lon": 80.4},
        {"lat": 16.3, "lon": -190.0},
        {"lat": 16.3, "lon": 80.4, "location": "Guntur"},
        {"location": "   "},
    ],
)
def test_weather_invalid_and_conflicting_inputs(phase2_client, params):
    client, _ = phase2_client
    res = client.get("/weather", params=params)
    assert res.status_code == 400
    assert "detail" in res.json()


def test_weather_location_not_found(phase2_client):
    client, _ = phase2_client

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"results": []})

    with patch(
        "app.services.weather_service.httpx.AsyncClient",
        return_value=_make_mock_async_client(handler),
    ):
        res = client.get("/weather", params={"location": "NowhereVillageXYZ"})

    assert res.status_code == 404
    assert "not found" in res.json()["detail"].lower()


def test_weather_timeout_returns_504(phase2_client):
    client, _ = phase2_client

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    with patch(
        "app.services.weather_service.httpx.AsyncClient",
        return_value=_make_mock_async_client(handler),
    ):
        res = client.get("/weather", params={"lat": 16.3, "lon": 80.4})

    assert res.status_code == 504
    assert "timed out" in res.json()["detail"].lower()


def test_weather_upstream_failure_returns_502(phase2_client):
    client, _ = phase2_client

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"reason": "internal error"})

    with patch(
        "app.services.weather_service.httpx.AsyncClient",
        return_value=_make_mock_async_client(handler),
    ):
        res = client.get("/weather", params={"lat": 16.3, "lon": 80.4})

    assert res.status_code == 502
    assert "detail" in res.json()


def test_weather_incomplete_payload_returns_502(phase2_client):
    client, _ = phase2_client

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"latitude": 16.3})

    with patch(
        "app.services.weather_service.httpx.AsyncClient",
        return_value=_make_mock_async_client(handler),
    ):
        res = client.get("/weather", params={"lat": 16.3, "lon": 80.4})

    assert res.status_code == 502


# ---------------------------------------------------------------------------
# Module 6: Crop Health History Tests
# ---------------------------------------------------------------------------


def _seed_user(fake_db: FakeDatabase, identifier: str) -> tuple[str, dict[str, str]]:
    oid = ObjectId()
    fake_db.collections["users"].docs.append(
        {
            "_id": oid,
            "full_name": identifier,
            "identifier": identifier,
            "password_hash": "hashed",
            "preferred_language": "en",
            "created_at": "2026-12-26T00:00:00+00:00",
        }
    )
    token = create_access_token(str(oid), identifier)
    return str(oid), {"Authorization": f"Bearer {token}"}


def test_history_list_pagination_and_user_isolation(phase2_client):
    client, fake_db = phase2_client
    user1_id, headers1 = _seed_user(fake_db, "farmer1@example.com")
    user2_id, headers2 = _seed_user(fake_db, "farmer2@example.com")

    # Seed 3 records for user1 and 1 for user2
    oid1 = ObjectId()
    oid2 = ObjectId()
    oid3 = ObjectId()
    oid_other = ObjectId()
    fake_db.collections["crop_health_history"].docs.extend(
        [
            {
                "_id": oid1,
                "user_id": user1_id,
                "crop_name": "Tomato",
                "growth_stage": "vegetative",
                "visible_symptoms": ["spots"],
                "possible_diseases": ["Early blight"],
                "advisory_summary": "Summary 1",
                "image_metadata": {"filename": "a.png", "size_bytes": 123, "content_type": "image/png"},
                "language": "en",
                "created_at": "2026-12-24T10:00:00+00:00",
            },
            {
                "_id": oid2,
                "user_id": user1_id,
                "crop_name": "Rice",
                "growth_stage": "flowering",
                "visible_symptoms": [],
                "possible_diseases": ["No disease detected"],
                "advisory_summary": "Summary 2",
                "image_metadata": {"filename": "b.jpg", "size_bytes": 456, "content_type": "image/jpeg"},
                "language": "en",
                "created_at": "2026-12-25T10:00:00+00:00",
            },
            {
                "_id": oid3,
                "user_id": user1_id,
                "crop_name": "Chilli",
                "growth_stage": None,
                "visible_symptoms": ["curling"],
                "possible_diseases": ["Leaf curl"],
                "advisory_summary": "Summary 3",
                "image_metadata": {"filename": "c.png", "size_bytes": 789, "content_type": "image/png"},
                "language": "te",
                "created_at": "2026-12-26T10:00:00+00:00",
            },
            {
                "_id": oid_other,
                "user_id": user2_id,
                "crop_name": "Cotton",
                "growth_stage": None,
                "visible_symptoms": [],
                "possible_diseases": [],
                "advisory_summary": "User 2 private",
                "image_metadata": {},
                "language": "en",
                "created_at": "2026-12-26T11:00:00+00:00",
            },
        ]
    )

    # Unauthenticated returns 401
    assert client.get("/history").status_code == 401

    # Paginated list for user1 (newest first, total=3)
    res = client.get("/history", params={"limit": 2, "skip": 0}, headers=headers1)
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 3
    assert body["limit"] == 2
    assert body["skip"] == 0
    assert [item["record_id"] for item in body["items"]] == [str(oid3), str(oid2)]
    assert all(isinstance(item["record_id"], str) for item in body["items"])

    # Second page
    res_page2 = client.get("/history", params={"limit": 2, "skip": 2}, headers=headers1)
    assert [item["record_id"] for item in res_page2.json()["items"]] == [str(oid1)]

    # Single record owned by user1
    single = client.get(f"/history/{oid2}", headers=headers1)
    assert single.status_code == 200
    assert single.json()["record_id"] == str(oid2)
    assert single.json()["crop_name"] == "Rice"

    # Cross-user access is denied with 404
    assert client.get(f"/history/{oid_other}", headers=headers1).status_code == 404
    assert client.get(f"/history/{oid1}", headers=headers2).status_code == 404

    # Invalid ID format -> 400; missing valid ObjectId -> 404
    assert client.get("/history/not-an-object-id", headers=headers1).status_code == 400
    assert client.get(f"/history/{ObjectId()}", headers=headers1).status_code == 404


def test_save_diagnosis_record_helper_and_db_failure_fallback(phase2_client):
    _, fake_db = phase2_client

    async def _run():
        saved = await save_diagnosis_record(
            user_id="user-123",
            crop_name="Tomato",
            growth_stage="flowering",
            visible_symptoms=["yellow spots"],
            possible_diseases=["Early blight"],
            advisory_summary="Monitor lower leaves.",
            image_metadata=ImageMetadata(
                filename="leaf.png", size_bytes=2048, content_type="image/png"
            ),
            language="en",
        )
        assert saved is not None
        assert isinstance(saved.record_id, str)
        assert ObjectId.is_valid(saved.record_id)
        assert "image_bytes" not in fake_db.collections["crop_health_history"].docs[0]

        # Graceful fallback when insert fails
        fake_db.collections["crop_health_history"].should_fail = True
        failed = await save_diagnosis_record(
            user_id="user-123",
            crop_name="Tomato",
            growth_stage=None,
            visible_symptoms=[],
            possible_diseases=[],
            advisory_summary="",
            image_metadata=ImageMetadata(),
            language="en",
        )
        assert failed is None

        # Graceful fallback when DB is None
        with patch("app.services.history_service.get_database", return_value=None):
            unavailable = await save_diagnosis_record(
                user_id="user-123",
                crop_name="Tomato",
                growth_stage=None,
                visible_symptoms=[],
                possible_diseases=[],
                advisory_summary="",
                image_metadata=ImageMetadata(),
                language="en",
            )
            assert unavailable is None

    asyncio.run(_run())


def test_history_mongodb_unavailable_returns_503():
    fake_db = FakeDatabase()
    with (
        patch.object(settings, "MONGODB_URI", ""),
        patch.object(settings, "JWT_SECRET", "phase2-unit-test-secret-not-for-prod-123"),
        patch("app.services.auth.security.get_database", return_value=fake_db),
        patch("app.services.history_service.get_database", return_value=None),
    ):
        _, headers = _seed_user(fake_db, "farmer_offline@example.com")
        with TestClient(app) as client:
            assert client.get("/history", headers=headers).status_code == 503
            assert client.get(f"/history/{ObjectId()}", headers=headers).status_code == 503


# ---------------------------------------------------------------------------
# Module 7: Government Schemes Tests
# ---------------------------------------------------------------------------


def test_schemes_chat_mocked_live_en_and_te(phase2_client):
    client, _ = phase2_client

    with patch(
        "app.services.schemes_service._call_groq_schemes",
        return_value="PM-KISAN gives ₹6,000 per year in 3 installments of ₹2,000.",
    ) as mock_llm:
        res_en = client.post(
            "/schemes/chat",
            json={"question": "What is PM-KISAN eligibility?", "language": "en"},
        )
    assert res_en.status_code == 200
    body_en = res_en.json()
    mock_llm.assert_called_once()
    assert body_en["status"] == "ok"
    assert body_en["language"] == "en"
    assert "6,000" in body_en["answer"]
    assert any("pmkisan.gov.in" in src for src in body_en["sources"])

    with patch(
        "app.services.schemes_service._call_groq_schemes",
        return_value="అన్నదాత సుఖీభవ / రైతు భరోసా ఆంధ్రప్రదేశ్ రైతులకు పెట్టుబడి మద్దతు అందిస్తుంది.",
    ):
        res_te = client.post(
            "/schemes/chat",
            json={"question": "రైతు భరోసా పథకం వివరాలు ఏమిటి?", "language": "te"},
        )
    assert res_te.status_code == 200
    body_te = res_te.json()
    assert body_te["status"] == "ok"
    assert body_te["language"] == "te"
    assert any("\u0c00" <= ch <= "\u0c7f" for ch in body_te["answer"])
    assert any("annadathasukhibhava.ap.gov.in" in src for src in body_te["sources"])


def test_schemes_chat_fallback_when_groq_fails(phase2_client):
    client, _ = phase2_client

    with patch(
        "app.services.schemes_service._call_groq_schemes",
        side_effect=RuntimeError("Groq timeout"),
    ):
        res = client.post(
            "/schemes/chat",
            json={"question": "Tell me about PMFBY crop insurance", "language": "en"},
        )
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "fallback"
    assert body["language"] == "en"
    assert "PMFBY" in body["answer"]
    assert any("pmfby.gov.in" in src for src in body["sources"])


def test_upload_auto_saves_history_when_authenticated(phase2_client):
    client, fake_db = phase2_client
    user_id, headers = _seed_user(fake_db, "uploader@example.com")

    structured_response = UploadResponse(
        crop="Tomato",
        visible_symptoms=["Brown concentric leaf spots"],
        possible_diseases=["Early blight"],
        confidence=0.6,
        image_quality="acceptable",
        advisory_summary="Preliminary summary.",
        disclaimer="Consult KVK before spraying.",
        condition_name="Early blight",
        confidence_percent=65,
        confidence_label="Moderate",
        severity="Moderate",
        one_line_summary="Likely early blight symptoms on lower tomato leaves.",
        what_we_see=["Brown concentric leaf spots"],
        immediate_actions=["Remove severely affected lower leaves"],
        prevention_steps=["Rotate crops every season"],
        treatment_schedule=TreatmentSchedule(
            spray_effective=True,
            spray_note="Confirm with KVK before applying any fungicide.",
            options=[
                TreatmentScheduleOption(
                    purpose="Prevent spread",
                    recommended_input="Consult local Agricultural Officer",
                    duration_and_interval="As advised on label",
                )
            ],
        ),
        technical_details=TechnicalDetails(
            growth_stage_note="Watch lower canopy during vegetative stage.",
            alternative_causes=["Nutrient deficiency"],
            disclaimer="Preliminary AI assessment, not a lab confirmation.",
        ),
    )

    with patch("app.routers.upload._run_ai_pipeline", return_value=structured_response):
        res = client.post(
            "/upload",
            files={"file": ("leaf.png", b"\x89PNG\r\n\x1a\nfake", "image/png")},
            data={"crop_type": "Tomato", "growth_stage": "vegetative", "language": "en"},
            headers=headers,
        )

    assert res.status_code == 200
    body = res.json()
    assert body["condition_name"] == "Early blight"
    assert body["confidence_percent"] == 65
    assert body["confidence_label"] == "Moderate"
    assert body["severity"] == "Moderate"
    assert body["one_line_summary"] == "Likely early blight symptoms on lower tomato leaves."
    assert body["treatment_schedule"]["spray_effective"] is True
    assert len(body["treatment_schedule"]["options"]) == 1
    assert body["technical_details"]["alternative_causes"] == ["Nutrient deficiency"]

    # Record automatically saved to history for authenticated user
    hist_res = client.get("/history", headers=headers)
    assert hist_res.status_code == 200
    assert hist_res.json()["total"] == 1
    assert hist_res.json()["items"][0]["user_id"] == user_id
    assert hist_res.json()["items"][0]["crop_name"] == "Tomato"

    # Upload still succeeds even when MongoDB write fails
    fake_db.collections["crop_health_history"].should_fail = True
    with patch("app.routers.upload._run_ai_pipeline", return_value=structured_response):
        res_db_down = client.post(
            "/upload",
            files={"file": ("leaf2.png", b"\x89PNG\r\n\x1a\nfake", "image/png")},
            data={"crop_type": "Tomato", "language": "en"},
            headers=headers,
        )
    assert res_db_down.status_code == 200
    fake_db.collections["crop_health_history"].should_fail = False

    # Unauthenticated upload succeeds without saving a history record
    with patch("app.routers.upload._run_ai_pipeline", return_value=structured_response):
        res_anon = client.post(
            "/upload",
            files={"file": ("anon.png", b"\x89PNG\r\n\x1a\nfake", "image/png")},
            data={"crop_type": "Tomato", "language": "en"},
        )
    assert res_anon.status_code == 200
    assert len(fake_db.collections["crop_health_history"].docs) == 1


def test_structured_schema_backward_compat_and_pdf_table():
    # Backward compatibility: legacy-only UploadResponse omits all new optional fields
    legacy = UploadResponse(
        crop="Rice",
        visible_symptoms=["yellowing"],
        possible_diseases=["Blast"],
        confidence=0.5,
        image_quality="acceptable",
        advisory_summary="Legacy summary",
        disclaimer="Consult KVK",
    )
    assert legacy.condition_name is None
    assert legacy.treatment_schedule is None
    assert legacy.what_we_see == []

    # Structured ReportRequest with treatment table & Telugu script
    pdf_bytes = generate_crop_report_pdf(
        ReportRequest(
            crop="టమాటా",
            growth_stage="పుష్పించే దశ",
            condition_name="ముందస్తు ఎండు తెగులు",
            confidence_label="Moderate",
            confidence_percent=65,
            severity="Moderate",
            one_line_summary="కింది ఆకులపై మచ్చలు కనిపిస్తున్నాయి.",
            what_we_see=["గోధుమ రంగు మచ్చలు"],
            possible_diseases=["ముందస్తు ఎండు తెగులు"],
            immediate_actions=["ప్రభావిత ఆకులను తొలగించండి"],
            prevention_steps=["పంట మార్పిడి పాటించండి"],
            treatment_schedule=TreatmentSchedule(
                spray_effective=True,
                spray_note="మందుల వాడకానికి ముందు KVK ను సంప్రదించండి.",
                options=[
                    TreatmentScheduleOption(
                        purpose="వ్యాప్తి నివారణ",
                        recommended_input="వ్యవసాయ అధికారి సూచన మేరకు",
                        duration_and_interval="7 రోజులకు ఒకసారి",
                    )
                ],
            ),
            technical_details=TechnicalDetails(
                growth_stage_note="పుష్పించే దశలో జాగ్రత్త అవసరం.",
                alternative_causes=["పోషక లోపం"],
                disclaimer="ఇది ప్రాథమిక AI అంచనా మాత్రమే.",
            ),
            language="te",
        )
    )
    assert pdf_bytes.startswith(b"%PDF")
    assert len(pdf_bytes) > 1000


def test_schemes_chat_invalid_question_returns_422(phase2_client):
    client, _ = phase2_client
    assert client.post("/schemes/chat", json={"question": "", "language": "en"}).status_code == 422
    assert client.post("/schemes/chat", json={"question": "   ", "language": "en"}).status_code == 422


# ---------------------------------------------------------------------------
# Application Docs & Route Integrity
# ---------------------------------------------------------------------------


def test_docs_and_no_duplicate_routes():
    with patch.object(settings, "MONGODB_URI", ""):
        with TestClient(app) as client:
            docs_res = client.get("/docs")
            assert docs_res.status_code == 200

            openapi = app.openapi()
            seen_ops: set[tuple[str, str]] = set()
            for path, methods in openapi["paths"].items():
                for method in methods:
                    key = (path, method.upper())
                    assert key not in seen_ops, f"Duplicate route detected: {key}"
                    seen_ops.add(key)

            for expected in (
                ("/health", "GET"),
                ("/upload", "POST"),
                ("/chat", "POST"),
                ("/transcribe", "POST"),
                ("/tts", "POST"),
                ("/report", "POST"),
                ("/weather", "GET"),
                ("/history", "GET"),
                ("/history/{record_id}", "GET"),
                ("/schemes/chat", "POST"),
                ("/metrics", "GET"),
            ):
                assert expected in seen_ops, f"Missing expected route: {expected}"


# ---------------------------------------------------------------------------
# Observability: Prometheus /metrics & Langfuse Tracing Helper
# ---------------------------------------------------------------------------


def test_prometheus_metrics_endpoint(phase2_client):
    client, _ = phase2_client
    # Trigger at least one request so HTTP metrics are recorded.
    assert client.get("/health").status_code == 200

    res = client.get("/metrics")
    assert res.status_code == 200
    assert "text/plain" in res.headers["content-type"]
    text = res.text
    assert "http_requests_total" in text or "http_request_duration" in text


def test_langfuse_helper_is_safe_noop_when_keys_unset(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "LANGFUSE_PUBLIC_KEY", "")
    monkeypatch.setattr(settings, "LANGFUSE_SECRET_KEY", "")
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    reset_observability_client()

    with trace_endpoint(
        "/chat",
        language="te",
        metadata={"crop": "tomato", "authorization": "Bearer secret", "image_bytes": b"raw"},
    ) as ctx:
        assert ctx["endpoint"] == "/chat"
        assert ctx["language"] == "te"
        assert "authorization" not in ctx["metadata"]
        assert "image_bytes" not in ctx["metadata"]
        assert ctx["metadata"]["crop"] == "tomato"

    assert ctx["status"] == "ok"
    assert ctx["latency_ms"] >= 0.0

    # Exceptions still propagate cleanly while status/error are recorded
    with pytest.raises(ValueError, match="boom"):
        with trace_endpoint("/upload", language="en") as err_ctx:
            raise ValueError("boom")
    assert err_ctx["status"] == "error"
    assert err_ctx["error"] == "ValueError"
    assert err_ctx["latency_ms"] >= 0.0
