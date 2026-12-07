import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import GetProfiles
import find_invalid_rdf_iris


ROOT = Path(__file__).resolve().parents[1]

RDF = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:foaf="http://xmlns.com/foaf/0.1/">
  <rdf:Description rdf:about="{iri}"><foaf:name>{name}</foaf:name></rdf:Description>
</rdf:RDF>
"""
VALID_RDF = RDF.format(iri="https://example.org/profile/1", name="old")
NEW_RDF = RDF.format(iri="https://example.org/profile/1", name="new").encode()
BAD_IRI_RDF = RDF.format(iri="https://example.org/profile/a b", name="x").encode()


class CrawlResumeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "links").mkdir()
        (self.root / "rdf" / "rush").mkdir(parents=True)
        (self.root / "logs").mkdir()
        self.csv = self.root / "links" / "rush_people_links.csv"
        with self.csv.open("w", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(output, fieldnames=["name", "link", "rdf_link"])
            writer.writeheader()
            for number in range(1, 4):
                writer.writerow({
                    "name": f"person {number}",
                    "link": f"https://example.org/{number}",
                    "rdf_link": f"https://example.org/{number}/{number}.rdf",
                })
        self.rdf = self.root / "rdf" / "rush"
        (self.rdf / "1.rdf").write_text(VALID_RDF, encoding="utf-8")
        (self.rdf / "2.rdf").write_text("<broken", encoding="utf-8")
        self.error_log = self.root / "logs" / "rush_invalid_rdf.log"
        self.log = self.root / "logs" / "rush_crawl_progress.log"
        self.log.write_text('{"status":"previous"}\n', encoding="utf-8")

    def test_resume_retries_missing_and_malformed_without_recrawling(self):
        args = [
            "GetProfiles.py", "--resume", "--outfile", str(self.csv),
            "--rdf_folder", str(self.rdf), "--progress-file", str(self.log),
            "--error-log", str(self.error_log),
        ]
        with patch.object(sys, "argv", args), \
             patch.object(GetProfiles.prc, "ProfilesRnsCrawler") as crawler_class, \
             patch.object(GetProfiles.time, "sleep"):
            crawler = crawler_class.return_value
            crawler.download_profile_rdf.return_value = NEW_RDF
            GetProfiles.main()
        crawler.crawl.assert_not_called()
        self.assertEqual(crawler.download_profile_rdf.call_count, 2)
        self.assertEqual((self.rdf / "1.rdf").read_text(), VALID_RDF)
        self.assertEqual((self.rdf / "2.rdf").read_bytes(), NEW_RDF)
        self.assertEqual((self.rdf / "3.rdf").read_bytes(), NEW_RDF)
        events = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertEqual(events[0]["status"], "previous")
        self.assertEqual(events[-1]["skipped"], 1)
        self.assertEqual(events[-1]["downloaded"], 2)
        self.assertEqual(events[-1]["removed"], 1)

    def _resume(self, *downloads):
        args = [
            "GetProfiles.py", "--resume", "--outfile", str(self.csv),
            "--rdf_folder", str(self.rdf), "--progress-file", str(self.log),
            "--error-log", str(self.error_log),
        ]
        with patch.object(sys, "argv", args), \
             patch.object(GetProfiles.prc, "ProfilesRnsCrawler") as crawler_class, \
             patch.object(GetProfiles.time, "sleep"):
            crawler_class.return_value.download_profile_rdf.side_effect = list(downloads)
            GetProfiles.main()
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_invalid_downloads_are_discarded_not_saved(self):
        events = self._resume(BAD_IRI_RDF, b"<broken")

        self.assertFalse((self.rdf / "3.rdf").exists())  # never saved
        self.assertFalse((self.rdf / "2.rdf").exists())  # the stale malformed copy is removed too
        self.assertEqual((self.rdf / "1.rdf").read_text(), VALID_RDF)
        invalid = [e for e in events if e["status"] == "invalid"]
        self.assertEqual(len(invalid), 2)
        self.assertIn("illegal character", invalid[0]["reason"])
        self.assertEqual(events[-1]["status"], "completed_with_failures")
        self.assertEqual((events[-1]["invalid"], events[-1]["downloaded"]), (2, 0))
        # Every removal names the file and the error: the old bad copy, then the two bad downloads.
        lines = [line.split(" | ")[1:] for line in self.error_log.read_text().splitlines()]
        self.assertEqual([(name, action) for name, _, action in lines], [
            ("2.rdf", "removed existing file"),
            ("2.rdf", "download discarded"),
            ("3.rdf", "download discarded"),
        ])
        self.assertIn("not valid RDF/XML", lines[0][1])
        self.assertIn("illegal character", lines[1][1])

    def test_an_invalid_download_keeps_a_valid_older_copy(self):
        (self.rdf / "2.rdf").write_text(VALID_RDF, encoding="utf-8")
        (self.rdf / "1.rdf").write_text("<broken", encoding="utf-8")  # forces a re-download of 1

        self._resume(BAD_IRI_RDF, NEW_RDF)

        self.assertFalse((self.rdf / "1.rdf").exists())  # invalid before, invalid again: removed
        self.assertEqual((self.rdf / "3.rdf").read_bytes(), NEW_RDF)
        self.assertEqual((self.rdf / "2.rdf").read_text(), VALID_RDF)

    def test_resume_redownloads_an_existing_file_with_a_bad_iri(self):
        (self.rdf / "1.rdf").write_bytes(BAD_IRI_RDF)  # well-formed XML, but not loadable

        self._resume(NEW_RDF, NEW_RDF, NEW_RDF)

        self.assertEqual((self.rdf / "1.rdf").read_bytes(), NEW_RDF)

    def test_duplicate_rdf_filename_rejected(self):
        with self.csv.open("a", encoding="utf-8") as output:
            output.write("duplicate,https://example.org/1,https://example.org/1/1.rdf\n")
        with self.assertRaisesRegex(ValueError, "duplicate RDF filenames"):
            GetProfiles.load_saved_profiles(self.csv)

    def test_failed_download_is_logged_for_later_retry(self):
        args = [
            "GetProfiles.py", "--resume", "--outfile", str(self.csv),
            "--rdf_folder", str(self.rdf), "--progress-file", str(self.log),
            "--error-log", str(self.error_log),
        ]
        with patch.object(sys, "argv", args), \
             patch.object(GetProfiles.prc, "ProfilesRnsCrawler") as crawler_class, \
             patch.object(GetProfiles.time, "sleep"):
            crawler_class.return_value.download_profile_rdf.side_effect = ["", NEW_RDF]
            GetProfiles.main()
        events = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertEqual(events[-1]["status"], "completed_with_failures")
        self.assertEqual(events[-1]["failed"], 1)
        # The malformed copy is removed even though its download failed; it is retried on resume.
        self.assertFalse((self.rdf / "2.rdf").exists())
        self.assertIn("| 2.rdf | not valid RDF/XML", self.error_log.read_text())

    def test_failed_atomic_write_preserves_previous_file(self):
        path = self.rdf / "2.rdf"
        with patch.object(GetProfiles.os, "replace", side_effect=OSError("disk error")):
            with self.assertRaisesRegex(OSError, "disk error"):
                GetProfiles.save_rdf(path, b"<rdf/>")
        self.assertEqual(path.read_text(), "<broken")
        self.assertEqual({item.name for item in self.rdf.iterdir()}, {"1.rdf", "2.rdf"})

    def test_read_error_during_resume_preserves_existing_file(self):
        path = self.rdf / "2.rdf"
        args = [
            "GetProfiles.py", "--resume", "--outfile", str(self.csv),
            "--rdf_folder", str(self.rdf), "--progress-file", str(self.log),
            "--error-log", str(self.error_log),
        ]
        with patch.object(sys, "argv", args), \
             patch.object(GetProfiles, "rdf_problem", side_effect=PermissionError("denied")), \
             self.assertRaisesRegex(PermissionError, "denied"):
            GetProfiles.main()
        self.assertEqual(path.read_text(), "<broken")

    def test_read_error_during_cleanup_preserves_existing_file(self):
        path = self.rdf / "2.rdf"
        with patch.object(
            find_invalid_rdf_iris,
            "rdf_problem",
            side_effect=PermissionError("denied"),
        ), self.assertRaisesRegex(PermissionError, "denied"):
            find_invalid_rdf_iris.process_files(self.rdf, dry_run=False)
        self.assertEqual(path.read_text(), "<broken")

    def test_wrapper_snapshots_before_resume(self):
        shutil.copy2(ROOT / "crawl_profiles.sh", self.root / "crawl_profiles.sh")
        bin_dir = self.root / ".venv" / "bin"
        bin_dir.mkdir(parents=True)
        python = bin_dir / "python"
        python.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$TEST_ARGS"\n')
        python.chmod(0o755)
        env = os.environ.copy()
        env["TEST_ARGS"] = str(self.root / "args")
        result = subprocess.run(
            [str(self.root / "crawl_profiles.sh"), "--resume", "rush"],
            env=env, text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        archive = next((self.root / "rdf_archive").iterdir())
        self.assertEqual((archive / "rush" / "1.rdf").read_text(), VALID_RDF)
        self.assertEqual((archive / "rush_people_links.csv").read_bytes(), self.csv.read_bytes())
        self.assertEqual((archive / "rush_crawl_progress.log").read_bytes(), self.log.read_bytes())
        self.assertTrue((self.rdf / "1.rdf").exists())
        self.assertIn("--resume", (self.root / "args").read_text().splitlines())

    def test_wrapper_fresh_crawl_archives_and_executes(self):
        shutil.copy2(ROOT / "crawl_profiles.sh", self.root / "crawl_profiles.sh")
        bin_dir = self.root / ".venv" / "bin"
        bin_dir.mkdir(parents=True)
        python = bin_dir / "python"
        python.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$TEST_ARGS"\n')
        python.chmod(0o755)
        env = os.environ.copy()
        env["TEST_ARGS"] = str(self.root / "args")
        original_csv = self.csv.read_bytes()
        result = subprocess.run(
            ["/bin/bash", str(self.root / "crawl_profiles.sh"), "rush"],
            env=env, text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        archive = next((self.root / "rdf_archive").iterdir())
        self.assertEqual((archive / "rush" / "1.rdf").read_text(), VALID_RDF)
        self.assertEqual((archive / "rush_people_links.csv").read_bytes(), original_csv)
        self.assertFalse((self.rdf / "1.rdf").exists())
        self.assertFalse(self.csv.exists())
        self.assertNotIn("--resume", (self.root / "args").read_text().splitlines())

    def test_validation_wrapper_prefers_dot_venv(self):
        shutil.copy2(ROOT / "find_invalid_rdf_iris.sh", self.root / "find_invalid_rdf_iris.sh")
        shutil.copy2(
            ROOT / "find_invalid_rdf_iris.py",
            self.root / "find_invalid_rdf_iris.py",
        )
        shutil.copy2(ROOT / "rdf_validation.py", self.root / "rdf_validation.py")
        bin_dir = self.root / ".venv" / "bin"
        bin_dir.mkdir(parents=True)
        python = bin_dir / "python"
        python.write_text(
            '#!/bin/sh\n'
            'printf "%s\\n" "$@" > "$TEST_ARGS"\n'
        )
        python.chmod(0o755)
        env = os.environ.copy()
        env["TEST_ARGS"] = str(self.root / "args")
        result = subprocess.run(
            ["/bin/bash", str(self.root / "find_invalid_rdf_iris.sh"), "rush"],
            env=env, text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            (self.root / "args").read_text().splitlines(),
            [
                str(self.root / "find_invalid_rdf_iris.py"),
                "--dir",
                str(self.rdf),
            ],
        )

    def test_fresh_wrapper_archives_stale_csv_without_rdf_directory(self):
        shutil.copy2(ROOT / "crawl_profiles.sh", self.root / "crawl_profiles.sh")
        shutil.rmtree(self.rdf)
        bin_dir = self.root / ".venv" / "bin"
        bin_dir.mkdir(parents=True)
        python = bin_dir / "python"
        python.write_text('#!/bin/sh\nexit 0\n')
        python.chmod(0o755)
        original_csv = self.csv.read_bytes()

        result = subprocess.run(
            ["/bin/bash", str(self.root / "crawl_profiles.sh"), "rush"],
            text=True, capture_output=True,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        archive = next((self.root / "rdf_archive").iterdir())
        self.assertEqual((archive / "rush_people_links.csv").read_bytes(), original_csv)
        self.assertFalse(self.csv.exists())
        self.assertTrue(self.rdf.is_dir())

    def test_wrapper_requires_existing_state(self):
        shutil.copy2(ROOT / "crawl_profiles.sh", self.root / "crawl_profiles.sh")
        result = subprocess.run(
            [str(self.root / "crawl_profiles.sh"), "--resume", "uchicago"],
            text=True, capture_output=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / "rdf_archive").exists())


if __name__ == "__main__":
    unittest.main()
