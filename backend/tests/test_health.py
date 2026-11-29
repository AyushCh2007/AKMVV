from unittest import TestCase
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.core.health import WHISPER_MEDIUM, WHISPER_SMALL, speech_available
from app.main import app


class HealthRoutesTest(TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_liveness_does_not_probe_dependencies(self) -> None:
        with (
            patch("app.api.health.database_available") as database,
            patch("app.api.health.speech_available") as speech,
        ):
            response = self.client.get("/api/v1/health/live")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})
        database.assert_not_called()
        speech.assert_not_called()

    def test_database_readiness_is_independent_of_speech(self) -> None:
        with (
            patch("app.api.health.database_available", return_value=True),
            patch("app.api.health.speech_available") as speech,
        ):
            response = self.client.get("/api/v1/health/ready")
        self.assertEqual(response.status_code, 200)
        speech.assert_not_called()

    def test_unavailable_probes_return_structured_errors(self) -> None:
        with (
            patch("app.api.health.database_available", return_value=False),
            patch("app.api.health.speech_available", return_value=False),
        ):
            for endpoint, expected_code in (
                ("ready", "database_unavailable"),
                ("speech", "speech_unavailable"),
            ):
                with self.subTest(endpoint=endpoint):
                    response = self.client.get(f"/api/v1/health/{endpoint}")
                    self.assertEqual(response.status_code, 503)
                    error = response.json()["error"]
                    self.assertEqual(error["code"], expected_code)
                    self.assertTrue(error["request_id"])


class SpeechProbeTest(TestCase):
    def test_requires_the_configured_model(self) -> None:
        for payload, expected in (
            ({"data": [{"id": WHISPER_SMALL}]}, True),
            ({"data": [{"id": "other-model"}]}, False),
            ({"data": []}, False),
            ({"data": ["invalid"]}, False),
        ):
            with self.subTest(payload=payload):
                response = httpx.Response(
                    200, json=payload, request=httpx.Request("GET", "http://speaches:8000/v1/models")
                )
                with (patch.dict("os.environ", {"SPEACHES_MODEL": WHISPER_SMALL}),
                      patch("app.core.health.httpx.get", return_value=response) as get):
                    self.assertEqual(speech_available(), expected)
                    self.assertTrue(get.call_args.args[0].endswith("/v1/models"))

    def test_medium_is_default_and_other_models_are_rejected(self) -> None:
        response = httpx.Response(200, json={"data": [{"id": WHISPER_MEDIUM}]},
                                  request=httpx.Request("GET", "http://speaches:8000/v1/models"))
        with (patch.dict("os.environ", clear=True), patch("app.core.health.httpx.get", return_value=response)):
            self.assertTrue(speech_available())
        with (patch.dict("os.environ", {"SPEACHES_MODEL": "other-model"}), patch("app.core.health.httpx.get") as get):
            self.assertFalse(speech_available())
            get.assert_not_called()

    def test_connection_failure_is_unavailable(self) -> None:
        with patch("app.core.health.httpx.get", side_effect=httpx.ConnectError("unreachable")):
            self.assertFalse(speech_available())
