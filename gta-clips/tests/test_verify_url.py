"""URL verification: Buffer must get exactly our MP4, directly, from a stable URL."""
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from clipper.hosting import verify_url

BODY = b"\x00\x00\x00\x18ftypmp42" + b"x" * 5000


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _head(self, code, ctype="video/mp4", length=len(BODY), extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def do_HEAD(self):
        if self.path == "/redirect.mp4":
            return self._head(302, extra={"Location": "/ok.mp4"})
        if self.path == "/html.mp4":
            return self._head(200, "text/html")
        return self._head(200)

    def do_GET(self):
        if self.path == "/redirect.mp4":
            return self._head(302, extra={"Location": "/ok.mp4"})
        self._head(200)
        self.wfile.write(BODY)


class Verify(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def test_ok(self):
        self.assertEqual(verify_url(f"{self.base}/ok.mp4", len(BODY), allow_http=True), (True, "ok"))

    def test_rejects_plain_http_by_default(self):
        self.assertFalse(verify_url(f"{self.base}/ok.mp4", len(BODY))[0])

    def test_rejects_wrong_size_redirect_and_html(self):
        self.assertFalse(verify_url(f"{self.base}/ok.mp4", len(BODY) + 1, allow_http=True)[0])
        self.assertFalse(verify_url(f"{self.base}/redirect.mp4", len(BODY), allow_http=True)[0])
        self.assertFalse(verify_url(f"{self.base}/html.mp4", len(BODY), allow_http=True)[0])

    def test_full_hash_check(self):
        import hashlib
        good = hashlib.sha256(BODY).hexdigest()
        self.assertTrue(verify_url(f"{self.base}/ok.mp4", len(BODY), good, allow_http=True)[0])
        self.assertFalse(verify_url(f"{self.base}/ok.mp4", len(BODY), "0" * 64, allow_http=True)[0])


if __name__ == "__main__":
    unittest.main()
