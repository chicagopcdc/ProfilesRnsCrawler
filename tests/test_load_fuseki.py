import os
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "load_fuseki.sh"


class FusekiHandler(BaseHTTPRequestHandler):
    requests_seen = []
    clear_status = 204

    def handle_request(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self.requests_seen.append((self.command, self.path, body))
        is_clear = self.command == "DELETE" or self.path.endswith("/update")
        self.send_response(self.clear_status if is_clear else 204)
        self.end_headers()

    do_POST = handle_request
    do_DELETE = handle_request

    def log_message(self, format, *args):
        pass


class FusekiWrapperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FusekiHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        FusekiHandler.requests_seen = []
        FusekiHandler.clear_status = 204
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.rdf = Path(self.temp.name) / "one.rdf"
        self.rdf.write_text(
            '<?xml version="1.0"?>\n'
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description rdf:about="https://example.org/profile/1">'
            '<rdf:type rdf:resource="https://example.org/Profile"/>'
            '</rdf:Description></rdf:RDF>\n',
            encoding="utf-8",
        )
        self.env = os.environ.copy()
        self.env.update({
            "FUSEKI_BASE_URL": f"http://127.0.0.1:{self.server.server_port}",
            "FUSEKI_DATASET": "test",
            "FUSEKI_GRAPH": "",
            "FUSEKI_USERNAME": "",
            "FUSEKI_PASSWORD": "",
            "NO_PROXY": "127.0.0.1,localhost",
        })

    def run_wrapper(self, *args, confirmation=""):
        return subprocess.run(
            [str(WRAPPER), *args, str(self.rdf)],
            cwd=self.temp.name, env=self.env, input=confirmation,
            text=True, capture_output=True, timeout=15,
        )

    def test_load_without_clear(self):
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            [(method, path) for method, path, _ in FusekiHandler.requests_seen],
            [("POST", "/test/data")],
        )

    def test_clear_all_then_load(self):
        result = self.run_wrapper("--clear-all", confirmation="CLEAR\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        requests_seen = FusekiHandler.requests_seen
        self.assertEqual(
            [(method, path) for method, path, _ in requests_seen],
            [("POST", "/test/update"), ("POST", "/test/data")],
        )
        self.assertEqual(parse_qs(requests_seen[0][2].decode()), {"update": ["CLEAR ALL"]})

    def test_clear_default_then_load(self):
        result = self.run_wrapper("--clear-target", confirmation="CLEAR\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            [(method, path) for method, path, _ in FusekiHandler.requests_seen],
            [("DELETE", "/test/data?default"), ("POST", "/test/data")],
        )

    def test_clear_named_graph_then_load_same_graph(self):
        graph = "https://example.org/graph?name=one"
        result = self.run_wrapper("--clear-target", "--graph", graph, confirmation="CLEAR\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        requests_seen = FusekiHandler.requests_seen
        self.assertEqual([item[0] for item in requests_seen], ["DELETE", "POST"])
        for _, path, _ in requests_seen:
            self.assertEqual(parse_qs(urlsplit(path).query), {"graph": [graph]})

    def test_dry_run_and_cancel_do_not_send_requests(self):
        for args, confirmation in [
            (("--clear-all", "--dry-run"), ""),
            (("--clear-target",), "no\n"),
            (("--clear-all",), ""),
        ]:
            with self.subTest(args=args):
                result = self.run_wrapper(*args, confirmation=confirmation)
                self.assertEqual(result.returncode == 0, "--dry-run" in args)
                self.assertEqual(FusekiHandler.requests_seen, [])

    def test_failed_clear_stops_load(self):
        FusekiHandler.clear_status = 403
        result = self.run_wrapper("--clear-all", confirmation="CLEAR\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("HTTP 403", result.stderr)
        self.assertEqual(len(FusekiHandler.requests_seen), 1)

    def test_missing_input_prevents_clear(self):
        result = self.run_wrapper(
            "--clear-all", str(Path(self.temp.name) / "missing.rdf"),
            confirmation="CLEAR\n",
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("input paths not found", result.stderr)
        self.assertEqual(FusekiHandler.requests_seen, [])

    def test_empty_directory_and_invalid_file_prevent_clear(self):
        invalid_file = Path(self.temp.name) / "not-rdf.txt"
        invalid_file.write_text("not RDF", encoding="utf-8")
        empty_dir = Path(self.temp.name) / "empty"
        empty_dir.mkdir()
        for path in (invalid_file, empty_dir):
            with self.subTest(path=path):
                result = self.run_wrapper("--clear-all", str(path), confirmation="CLEAR\n")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Cannot clear", result.stderr)
                self.assertEqual(FusekiHandler.requests_seen, [])

    def test_malformed_rdf_prevents_clear_or_upload(self):
        self.rdf.write_text("<broken", encoding="utf-8")

        result = self.run_wrapper("--clear-all", confirmation="CLEAR\n")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Cannot clear with invalid RDF/XML", result.stderr)
        self.assertEqual(FusekiHandler.requests_seen, [])


if __name__ == "__main__":
    unittest.main()
