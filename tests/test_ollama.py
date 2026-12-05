import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cogs.ollama import OllamaResponseError, parse_ollama_response, request_auth
from core.schema import BY_KEY
from core import config as cfg


class OllamaResponseTests(unittest.TestCase):
    def test_extracts_and_trims_chat_response(self):
        self.assertEqual(
            parse_ollama_response({"message": {"content": "  Hello there.  "}}),
            "Hello there.",
        )

    def test_rejects_missing_or_empty_chat_text(self):
        for payload in ({}, {"message": {}}, {"message": {"content": "  "}}, []):
            with self.subTest(payload=payload):
                with self.assertRaises(OllamaResponseError):
                    parse_ollama_response(payload)

    def test_ai_replies_are_disabled_by_default(self):
        self.assertFalse(BY_KEY["module_ai"].default)

    def test_request_auth_supports_basic_or_bearer_but_not_both(self):
        original = (
            cfg.OLLAMA_BASIC_AUTH_USERNAME,
            cfg.OLLAMA_BASIC_AUTH_PASSWORD,
            cfg.OLLAMA_API_KEY,
        )
        try:
            cfg.OLLAMA_BASIC_AUTH_USERNAME = "castro"
            cfg.OLLAMA_BASIC_AUTH_PASSWORD = "private-pass"
            cfg.OLLAMA_API_KEY = ""
            headers, auth = request_auth()
            self.assertEqual(headers, {})
            self.assertEqual(auth.login, "castro")

            cfg.OLLAMA_BASIC_AUTH_PASSWORD = ""
            with self.assertRaises(OllamaResponseError):
                request_auth()

            cfg.OLLAMA_BASIC_AUTH_USERNAME = ""
            cfg.OLLAMA_API_KEY = "token"
            headers, auth = request_auth()
            self.assertEqual(headers, {"Authorization": "Bearer token"})
            self.assertIsNone(auth)

            cfg.OLLAMA_BASIC_AUTH_USERNAME = "castro"
            cfg.OLLAMA_BASIC_AUTH_PASSWORD = "private-pass"
            with self.assertRaises(OllamaResponseError):
                request_auth()
        finally:
            (
                cfg.OLLAMA_BASIC_AUTH_USERNAME,
                cfg.OLLAMA_BASIC_AUTH_PASSWORD,
                cfg.OLLAMA_API_KEY,
            ) = original


if __name__ == "__main__":
    unittest.main()
