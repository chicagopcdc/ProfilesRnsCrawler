import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rdf_validation import iri_problem, rdf_problem

TEMPLATE = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:foaf="http://xmlns.com/foaf/0.1/" xmlns:xsd="http://www.w3.org/2001/XMLSchema#">
  <rdf:Description rdf:about="{about}">
    <foaf:homepage rdf:resource="{resource}"/>
    <foaf:name rdf:datatype="{datatype}">Jane</foaf:name>
  </rdf:Description>
</rdf:RDF>
"""


def rdf(about="https://example.org/p/1", resource="https://example.org/h", datatype="http://www.w3.org/2001/XMLSchema#string"):
    return TEMPLATE.format(about=about, resource=resource, datatype=datatype).encode()


class RdfProblemTests(unittest.TestCase):
    def test_a_good_profile_has_no_problem(self):
        self.assertIsNone(rdf_problem(rdf()))

    def test_it_reads_files_too(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "1.rdf"
            path.write_bytes(rdf())
            self.assertIsNone(rdf_problem(path))
            with self.assertRaises(FileNotFoundError):
                rdf_problem(Path(tmp) / "missing.rdf")

    def test_read_errors_propagate(self):
        path = Path("unreadable.rdf")
        with patch.object(Path, "read_bytes", side_effect=PermissionError("denied")):
            with self.assertRaisesRegex(PermissionError, "denied"):
                rdf_problem(path)

    def test_malformed_and_non_rdf_xml_are_rejected(self):
        self.assertIn("not valid RDF/XML", rdf_problem(b"<broken"))
        self.assertIn("not valid RDF/XML", rdf_problem(b""))

    def test_a_graph_with_no_triples_is_rejected(self):
        empty = b'<?xml version="1.0"?><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"/>'
        self.assertEqual(rdf_problem(empty), "no triples")

    def test_bad_iris_are_found_wherever_they_are(self):
        for field, value in (("about", "https://example.org/a b"),
                             ("resource", "https://example.org/{x}"),
                             ("datatype", "http://example.org/bad type")):
            with self.subTest(field):
                self.assertIn("invalid IRI", rdf_problem(rdf(**{field: value})))

    def test_relative_iris_are_rejected(self):
        self.assertIn("no scheme", rdf_problem(rdf(resource="relative/path")))

    def test_iri_problem_cases(self):
        self.assertIsNone(iri_problem("https://profiles.rush.edu/profile/1"))
        self.assertEqual(iri_problem("https://example.org/a|b"), "illegal character")
        self.assertEqual(iri_problem("https://example.org/100%"), "bad %-escape")
        self.assertIsNone(iri_problem("https://example.org/100%25"))
        self.assertEqual(iri_problem("https:///x"), "empty host")
        self.assertEqual(iri_problem("https://:443/x"), "empty host")
        self.assertEqual(iri_problem("https://user@/x"), "empty host")
        self.assertEqual(iri_problem("https://[broken"), "malformed authority")
        self.assertEqual(iri_problem("https://example.org:not-a-port"), "malformed authority")

    def test_malformed_iri_does_not_crash_rdf_validation(self):
        self.assertIn(
            "malformed authority",
            rdf_problem(rdf(resource="https://[broken")),
        )


if __name__ == "__main__":
    unittest.main()
