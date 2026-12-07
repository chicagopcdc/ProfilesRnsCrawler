"""Tests for the batching in LoadToFuseki.py. Run: python -m unittest discover tests"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import LoadToFuseki as lf  # noqa: E402

RDF = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:ex="http://example.org/">
  <rdf:Description rdf:about="http://example.org/{name}">
    <ex:knows><rdf:Description><ex:label>{name}</ex:label></rdf:Description></ex:knows>
  </rdf:Description>
</rdf:RDF>
"""


class FakeSession:
    auth = None

    def __init__(self, codes):
        self.codes = list(codes)
        self.posts = []

    def post(self, url, data, headers, timeout):
        self.posts.append((url, data, headers["Content-Type"]))
        resp = mock.Mock()
        resp.status_code = self.codes.pop(0) if self.codes else 204
        resp.text = "error text"
        return resp


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def make(self, name, text=None):
        path = self.dir / f"{name}.rdf"
        path.write_text(RDF.format(name=name) if text is None else text)
        return path

    def test_blank_nodes_stay_distinct_between_files(self):
        a, b = self.make("a"), self.make("b")
        body, good, bad = lf.build_batch([a, b])
        self.assertEqual(good, [a, b])
        self.assertEqual(bad, [])
        # 2 files x (1 knows triple + 1 label triple) = 4 triples, 2 distinct blank nodes
        lines = [ln for ln in body.decode().splitlines() if ln.strip()]
        self.assertEqual(len(lines), 4)
        self.assertEqual(len({ln.split()[2] for ln in lines if "knows" in ln}), 2)

    def test_unparsable_file_is_skipped_not_fatal(self):
        a = self.make("a")
        broken = self.make("broken", "<not-rdf")
        body, good, bad = lf.build_batch([a, broken])
        self.assertEqual(good, [a])
        self.assertEqual(bad, [broken])
        self.assertIn(b"example.org/a", body)

    def test_one_post_per_batch(self):
        files = [self.make(n) for n in "abc"]
        session = FakeSession([204])
        ok, failures = lf.load_batch(session, files, "http://f/JULIAN/data", False)
        self.assertEqual((ok, failures), (3, []))
        self.assertEqual(len(session.posts), 1)
        self.assertEqual(session.posts[0][2], lf.NT_CONTENT_TYPE)

    def test_rejected_batch_falls_back_to_single_files(self):
        files = [self.make(n) for n in "ab"]
        session = FakeSession([400, 204, 400])  # batch, then a ok, b rejected
        ok, failures = lf.load_batch(session, files, "http://f/JULIAN/data", False)
        self.assertEqual(ok, 1)
        self.assertEqual([(p.name, r) for p, r in failures], [("b.rdf", "HTTP 400")])
        self.assertEqual(len(session.posts), 3)
        self.assertEqual(session.posts[1][2], lf.RDF_CONTENT_TYPE)

    def test_server_error_fails_whole_batch_after_retries(self):
        files = [self.make(n) for n in "ab"]
        session = FakeSession([500, 500])
        with mock.patch.object(lf.time, "sleep"):
            ok, failures = lf.load_batch(
                session, files, "http://f/JULIAN/data", False, retries=1
            )
        self.assertEqual(ok, 0)
        self.assertEqual({p.name for p, _ in failures}, {"a.rdf", "b.rdf"})
        self.assertTrue(all(r == "batch failed: HTTP 500" for _, r in failures))
        # the retry must resend the same body, not an error message
        self.assertEqual(session.posts[0][1], session.posts[1][1])

    def test_dry_run_sends_nothing(self):
        files = [self.make(n) for n in "ab"]
        session = FakeSession([])
        self.assertEqual(lf.load_batch(session, files, "u", True), (2, []))
        self.assertEqual(session.posts, [])

    def test_unparsable_file_is_reported_as_failure(self):
        a = self.make("a")
        broken = self.make("broken", "<not-rdf")
        session = FakeSession([204])
        ok, failures = lf.load_batch(session, [a, broken], "u", False)
        self.assertEqual(ok, 1)
        self.assertEqual(failures, [(broken, "does not parse as RDF/XML")])


class FailedListTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def run_main(self, argv, codes):
        session = FakeSession(codes)
        with mock.patch.object(lf, "make_session", return_value=mock.MagicMock(
                __enter__=lambda s: session, __exit__=lambda *a: False)), \
             mock.patch.object(lf.time, "sleep"), \
             mock.patch.object(lf, "load_env_file"), \
             mock.patch.dict(lf.os.environ, {}, clear=False), \
             mock.patch.object(sys, "argv", ["LoadToFuseki.py", *argv]):
            for key in ("FUSEKI_USERNAME", "FUSEKI_PASSWORD"):
                lf.os.environ.pop(key, None)
            try:
                lf.main()
                code = 0
            except SystemExit as exc:
                code = exc.code
        return code, session

    def test_failures_are_listed_and_resubmittable(self):
        good = self.dir / "good.rdf"
        good.write_text(RDF.format(name="good"))
        broken = self.dir / "broken.rdf"
        broken.write_text("<not-rdf")
        failed_list = self.dir / "failed.txt"
        args = ["-d", "JULIAN", "-b", "http://f", "--retries", "0",
                "--failed-file", str(failed_list)]

        code, _ = self.run_main(args + ["-B", "10", str(self.dir)], [204])
        self.assertEqual(code, 1)
        self.assertEqual(failed_list.read_text().splitlines(), [str(broken)])

        # the written list can be fed straight back in with @file
        good_again = self.dir / "fixed.rdf"
        good_again.write_text(RDF.format(name="fixed"))
        failed_list.write_text(f"{good_again}\n")
        code, session = self.run_main(args + [f"@{failed_list}"], [204])
        self.assertEqual(code, 0)
        self.assertEqual(len(session.posts), 1)

    def test_single_file_mode_lists_failed_files(self):
        a = self.dir / "a.rdf"
        a.write_text(RDF.format(name="a"))
        failed_list = self.dir / "failed.txt"
        code, _ = self.run_main(
            ["-d", "JULIAN", "-b", "http://f", "--retries", "0",
             "--failed-file", str(failed_list), str(a)], [500])
        self.assertEqual(code, 1)
        self.assertEqual(failed_list.read_text().splitlines(), [str(a)])


if __name__ == "__main__":
    unittest.main()
