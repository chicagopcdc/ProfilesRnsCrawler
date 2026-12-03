"""
Detect and remove RDF files that are not fit to load (parse errors, invalid IRIs, no triples).

The crawler (GetProfiles.py) already runs the same checks on every download; this script is for
files already on disk (older crawls). It scans a directory of RDF files (e.g., rdf/rush,
rdf/uchicago) with rdf_validation.rdf_problem, logs each bad file and why, and removes it only
with --delete.
"""

import argparse
import logging
import os
import sys
from pathlib import Path

try:
    from rdf_validation import rdf_problem
except ImportError:
    print("rdflib is required. Install it with: pip install -r requirements.txt")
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

def find_rdf_files(root_dir: Path, pattern: str = "*.rdf") -> list[Path]:
    """Recursively find all RDF files under root_dir."""
    return list(root_dir.rglob(pattern))


def contains_invalid_iri(file_path: Path) -> bool:
    """Whether the file is not loadable RDF/XML (see rdf_validation.rdf_problem); logs why."""
    problem = rdf_problem(file_path)
    if problem:
        logger.warning(f"{file_path}: {problem}")
    return problem is not None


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