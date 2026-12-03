"""Gates for redirects on requests that carry credentials (TOK-86).

Every request the app makes goes through the opener ``_install_https_opener`` installs.
urllib's own redirect handling sends the request headers again to wherever the server
points, so a request that carries a sign-in token or an API key would hand it to another
address.

* A request with a credential header follows a redirect only to the same origin (scheme,
  host and port).  Anything else ends as the HTTP error of the redirect, and the other
  address never hears from us.
* A request without credentials follows redirects as before — release downloads depend on it.
* The guard is installed even when no TLS context could be built.
* ``_same_origin`` is the rule itself, checked on addresses that cannot be served locally.

Two throwaway servers on 127.0.0.1 play the two addresses.  No request leaves this machine and
the tokens are made-up strings.  Runs on macOS and on Windows (the workflow has a step for it).

Run from the repository root:

    python3 -m unittest discover -s tests -v -p "test_auth_redirect.py"
"""

import http.server
import os
import ssl
import sys
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    import claude_pet  # noqa: E402
except ImportError:                                   # Windows: fcntl / CDLL(None)
    from windows.win_core import import_core  # noqa: E402
    claude_pet = import_core()

REDIRECT_CODES = (301, 302, 303, 307, 308)
CREDENTIALS = (("Authorization", "Bearer made-up-token"), ("x-api-key", "made-up-key"))


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.seen.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
        url = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(url.query)
        if url.path == "/redirect":
            self.send_response(int(query["code"][0]))
            self.send_header("Location", query["to"][0])
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = b"landed"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class _Server:
    def __init__(self, case):
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.httpd.seen = []
        self.url = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        thread.start()
        case.addCleanup(self._stop, thread)

    def _stop(self, thread):
        self.httpd.shutdown()
        self.httpd.server_close()
        thread.join(5)

    @property
    def seen(self):
        return self.httpd.seen

    def redirect(self, code, to):
        return "%s/redirect?%s" % (self.url, urllib.parse.urlencode({"code": code, "to": to}))


class _OpenerCase(unittest.TestCase):
    def setUp(self):
        saved = urllib.request._opener
        self.addCleanup(setattr, urllib.request, "_opener", saved)
        env = mock.patch.dict(os.environ, {"no_proxy": "*", "NO_PROXY": "*"})
        env.start()
        self.addCleanup(env.stop)
        claude_pet._install_https_opener()
        self.here = _Server(self)
        self.elsewhere = _Server(self)

    def _get(self, url, headers=()):
        req = urllib.request.Request(url, headers=dict(headers))
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()


class CredentialsStayOnTheirOriginTests(_OpenerCase):
    def test_a_credential_is_not_sent_to_another_origin(self):
        for code in REDIRECT_CODES:
            for header in CREDENTIALS:
                with self.subTest(code=code, header=header[0]):
                    del self.elsewhere.seen[:]
                    url = self.here.redirect(code, self.elsewhere.url + "/landing")
                    with self.assertRaises(urllib.error.HTTPError) as caught:
                        self._get(url, [header])
                    self.assertEqual(caught.exception.code, code)
                    caught.exception.close()
                    self.assertEqual(self.elsewhere.seen, [], "the other address was contacted")

    def test_a_redirect_on_the_same_origin_keeps_the_credential(self):
        for code in REDIRECT_CODES:
            with self.subTest(code=code):
                del self.here.seen[:]
                status, body = self._get(self.here.redirect(code, self.here.url + "/landing"), [CREDENTIALS[0]])
                self.assertEqual((status, body), (200, b"landed"))
                self.assertEqual([path.split("?")[0] for path, _ in self.here.seen], ["/redirect", "/landing"])
                self.assertEqual(self.here.seen[1][1].get("authorization"), CREDENTIALS[0][1])

    def test_without_credentials_a_redirect_to_another_origin_is_followed(self):
        status, body = self._get(self.here.redirect(302, self.elsewhere.url + "/landing"))
        self.assertEqual((status, body), (200, b"landed"))
        self.assertEqual([path for path, _ in self.elsewhere.seen], ["/landing"])

    def test_the_guard_is_installed_even_without_a_tls_context(self):
        with mock.patch.object(ssl, "create_default_context", side_effect=ssl.SSLError("no context here")):
            claude_pet._install_https_opener()
        with self.assertRaises(urllib.error.HTTPError):
            self._get(self.here.redirect(302, self.elsewhere.url + "/landing"), [CREDENTIALS[0]])
        self.assertEqual(self.elsewhere.seen, [])


class SameOriginRuleTests(unittest.TestCase):
    SAME = (
        ("https://api.example.com/v1/usage", "https://api.example.com/v2/usage"),
        ("https://api.example.com/v1", "https://api.example.com:443/v1"),
        ("https://API.Example.com/v1", "https://api.example.com/v1"),
        ("http://127.0.0.1:8080/a", "http://127.0.0.1:8080/b?x=1"),
    )
    DIFFERENT = (
        ("https://api.example.com/v1", "http://api.example.com/v1"),
        ("https://api.example.com/v1", "https://api.example.com:8443/v1"),
        ("https://api.example.com/v1", "https://api.example.com.other.example/v1"),
        ("https://api.example.com/v1", "https://other.example/api.example.com"),
        ("https://api.example.com/v1", "https://user@other.example/v1"),
        ("https://api.example.com/v1", "ftp://api.example.com/v1"),
        ("https://api.example.com/v1", "https:///v1"),
        ("http://127.0.0.1:8080/a", "http://127.0.0.1:8081/a"),
    )

    def test_same_origin(self):
        for a, b in self.SAME:
            with self.subTest(a=a, b=b):
                self.assertTrue(claude_pet._same_origin(a, b))

    def test_another_origin(self):
        for a, b in self.DIFFERENT:
            with self.subTest(a=a, b=b):
                self.assertFalse(claude_pet._same_origin(a, b))


if __name__ == "__main__":
    unittest.main()
