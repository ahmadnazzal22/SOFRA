"""Unit tests for webhook_receiver.py HMAC verification logic."""

import hashlib
import hmac
import os
import unittest
from unittest.mock import patch

from webhook_receiver import _verify_signature

TEST_HMAC_KEY = "test-hmac-key-12345"


def _make_signature(raw_body: bytes, key: str = TEST_HMAC_KEY) -> str:
    """Compute the WAHA-style HMAC-SHA512 hex digest over raw_body."""
    return hmac.new(key.encode("utf-8"), raw_body, hashlib.sha512).hexdigest()


class TestVerifySignature(unittest.TestCase):
    """Tests for _verify_signature against the documented WAHA protocol."""

    def setUp(self) -> None:
        self._env_patch = patch.dict(os.environ, {"WAHA_HOOK_HMAC_KEY": TEST_HMAC_KEY})
        self._env_patch.start()
        self.raw_body = b'{"event":"message","session":"sofra-test","engine":"GOWS"}'
        self.valid_sig = _make_signature(self.raw_body)
        self.correct_algorithm = "sha512"

    def tearDown(self) -> None:
        self._env_patch.stop()

    def test_valid_signature_passes(self) -> None:
        """توقيع صحيح مع الخوارزمية والرأس المتوافقين يجب أن ينجح."""
        result = _verify_signature(
            self.raw_body,
            self.valid_sig,
            self.correct_algorithm,
        )
        self.assertTrue(result)

    def test_wrong_signature_fails(self) -> None:
        """توقيع خاطئ يجب أن يُرفض."""
        result = _verify_signature(
            self.raw_body,
            "deadbeef" * 16,
            self.correct_algorithm,
        )
        self.assertFalse(result)

    def test_missing_signature_header_fails(self) -> None:
        """غياب رأس التوقيع يجب أن يُرفض."""
        result = _verify_signature(self.raw_body, None, self.correct_algorithm)
        self.assertFalse(result)

    def test_tampered_body_fails(self) -> None:
        """تعديل محتوى الطلب بعد التوقيع يجب أن يُرفض التوقيع الأصلي."""
        tampered_body = b'{"event":"message","session":"hacked","engine":"GOWS"}'
        result = _verify_signature(
            tampered_body,
            self.valid_sig,
            self.correct_algorithm,
        )
        self.assertFalse(result)

    def test_unsupported_algorithm_fails(self) -> None:
        """خوارزمية غير sha512 يجب أن تُرفض حتى لو كان التوقيع صالحًا."""
        result = _verify_signature(
            self.raw_body,
            self.valid_sig,
            "sha256",
        )
        self.assertFalse(result)

    def test_algorithm_header_missing_fails(self) -> None:
        """غياب رأس الخوارزمية يجب أن يُرفض التوقيع."""
        result = _verify_signature(
            self.raw_body,
            self.valid_sig,
            None,
        )
        self.assertFalse(result)

    def test_empty_body_valid_signature_passes(self) -> None:
        """جسم فارغ مع توقيع صحيح على الفراغ يجب أن ينجح."""
        empty_body = b""
        empty_sig = _make_signature(empty_body)
        result = _verify_signature(empty_body, empty_sig, self.correct_algorithm)
        self.assertTrue(result)

    def test_uppercase_signature_accepted(self) -> None:
        """التوقيع بالأحرف الكبيرة يجب أن يقبل (مقارنة غير حساسة لحالة الأحرف)."""
        uppercase_sig = self.valid_sig.upper()
        result = _verify_signature(
            self.raw_body,
            uppercase_sig,
            self.correct_algorithm,
        )
        self.assertTrue(result)

    def test_different_key_fails(self) -> None:
        """مفتاح مختلف عن المفتاح المتConfigured يجب أن يُرفض."""
        wrong_key_sig = _make_signature(self.raw_body, key="wrong-key")
        result = _verify_signature(
            self.raw_body,
            wrong_key_sig,
            self.correct_algorithm,
        )
        self.assertFalse(result)


if __name__ == "__main__":
    unittest.main()
