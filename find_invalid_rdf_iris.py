"""
Detect and remove RDF files containing invalid IRIs.

This script scans a directory of RDF files (e.g., rdf/rush, rdf/uchicago),
attempts to parse each one using rdflib, and detects invalid IRIs (e.g.,
malformed URIs, IRIs with spaces or illegal characters). Files that fail
to parse or contain invalid IRIs are logged and optionally removed.
"""

import argparse
import logging
import os
import re
import sys
from pathlib import Path

try:
    from rdflib import Graph
    from rdflib.exceptions import ParserError
except ImportError:
    print("rdflib is required. Install it with: pip install rdflib")
    sys.exit(1)


LOG_DIR = Path(__file__).resolve().parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "invalid_rdf_cleanup.log"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)

# Basic pattern to catch obviously invalid IRIs (spaces, unescaped braces, etc.)
INVALID_IRI_PATTERN = re.compile(r"[<>\"{}|\\^`\s]")


def find_rdf_files(root_dir: Path, pattern: str = "*.rdf") -> list[Path]:
    """Recursively find all RDF files under root_dir."""
    return list(root_dir.rglob(pattern))


def contains_invalid_iri(file_path: Path) -> bool:
    """
    Check whether an RDF file contains invalid IRIs.

    Returns True if the file fails to parse due to bad IRIs,
    or if raw text scanning detects suspicious IRI patterns.
    """
    # First attempt: try parsing with rdflib, which will raise on malformed IRIs.
    graph = Graph()
    try:
        graph.parse(str(file_path), format="xml")
    except ParserError as e:
        logger.warning(f"ParserError in {file_path}: {e}")
        return True
    except Exception as e:
        # Catches SAXParseException, ValueError from bad URIs, etc.
        logger.warning(f"Failed to parse {file_path}: {e}")
        return True

    # Second attempt: scan raw content for suspicious IRI patterns
    # within rdf:about / rdf:resource attributes.
    try:
        text = file_path.read_text(encoding="utf-8", errors="ignore")
    except Exception as e:
        logger.warning(f"Could not read {file_path} for IRI scan: {e}")
        return True

    iri_attr_pattern = re.compile(
        r'(?:rdf:about|rdf:resource)\s*=\s*"([^"]*)"'
    )
    for match in iri_attr_pattern.finditer(text):
        iri = match.group(1)
        if INVALID_IRI_PATTERN.search(iri):
            logger.warning(f"Invalid IRI found in {file_path}: {iri}")
            return True

    return False


def process_files(root_dir: Path, dry_run: bool = True) -> None:
    """Scan and optionally remove RDF files with invalid IRIs."""
    rdf_files = find_rdf_files(root_dir)
    logger.info(f"Found {len(rdf_files)} RDF files under {root_dir}")

    invalid_count = 0
    for file_path in rdf_files:
        if contains_invalid_iri(file_path):
            invalid_count += 1
            if dry_run:
                logger.info(f"[DRY RUN] Would remove invalid file: {file_path}")
            else:
                try:
                    os.remove(file_path)
                    logger.info(f"Removed invalid file: {file_path}")
                except OSError as e:
                    logger.error(f"Failed to remove {file_path}: {e}")

    logger.info(
        f"Done. {invalid_count} invalid file(s) detected "
        f"out of {len(rdf_files)} total."
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Detect and remove RDF files containing invalid IRIs."
    )
    parser.add_argument(
        "--dir",
        type=str,
        default="rdf",
        help="Root directory containing RDF files (default: rdf)",
    )
    parser.add_argument(
        "--delete",
        action="store_true",
        help="Actually delete invalid files. Without this flag, runs in dry-run mode.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    root_dir = Path(args.dir).resolve()

    if not root_dir.exists():
        logger.error(f"Directory does not exist: {root_dir}")
        sys.exit(1)

    process_files(root_dir, dry_run=not args.delete)


if __name__ == "__main__":
    main()