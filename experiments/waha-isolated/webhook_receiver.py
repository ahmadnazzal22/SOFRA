import hashlib
import hmac
import http.server
import os

PORT = 3101

HMAC_KEY_ENV = "WAHA_HOOK_HMAC_KEY"
SIGNATURE_HEADER = "X-Webhook-Hmac"
ALGORITHM_HEADER = "X-Webhook-Hmac-Algorithm"
EXPECTED_ALGORITHM = "sha512"


def _get_hmac_key() -> str | None:
    """Read the WAHA webhook HMAC key from the environment."""
    return os.getenv(HMAC_KEY_ENV)


def _verify_signature(
    raw_body: bytes,
    signature_header: str | None,
    algorithm_header: str | None,
) -> bool:
    """Verify WAHA webhook HMAC-SHA512 signature over the raw body; fail closed.

    WAHA signs the exact raw request body with HMAC-SHA512 and sends the
    hex digest in the X-Webhook-Hmac header, with X-Webhook-Hmac-Algorithm
    set to sha512. The timestamp is sent but is not part of the signed
    material.
    """
    hmac_key = _get_hmac_key()
    if not hmac_key:
        return False
    if not signature_header:
        return False
    if not algorithm_header or algorithm_header.lower() != EXPECTED_ALGORITHM:
        return False

    expected = hmac.new(
        hmac_key.encode("utf-8"), raw_body, hashlib.sha512
    ).hexdigest()
    if not hmac.compare_digest(expected, signature_header.lower()):
        return False

    return True


class Handler(http.server.BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(length)

        signature_header = self.headers.get(SIGNATURE_HEADER)
        algorithm_header = self.headers.get(ALGORITHM_HEADER)

        if not _verify_signature(raw_body, signature_header, algorithm_header):
            self.send_response(403)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error":"invalid signature"}')
            return

        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok":true}')

    def log_message(self, *args):
        return


if __name__ == "__main__":
    http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
