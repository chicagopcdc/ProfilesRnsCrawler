#!/usr/bin/env python3
"""Load RDF files into Apache Jena Fuseki via the SPARQL Graph Store Protocol.

Fuseki GSP write endpoint:
  POST {base_url}/{dataset}/data          — add triples to the default graph
  POST {base_url}/{dataset}/data?graph=.. — add triples to a named graph

Docs:
  https://jena.apache.org/documentation/fuseki2/fuseki-server-protocol.html
  https://www.w3.org/TR/sparql11-http-rdf-update/

A single requests.Session is reused for all POSTs so that the TCP (and TLS)
connection is kept alive across files, eliminating per-file handshake overhead.

Batching (--batch-size N, default 1): every POST is one Fuseki (TDB2)
transaction, and TDB2 never reclaims the index blocks a commit rewrites until
the database is compacted. Loading thousands of files one by one therefore
leaves many times the real data size on disk. With N > 1 the script parses N
RDF/XML files into one graph (rdflib), sends them as a single N-Triples POST,
and so commits once per batch instead of once per file. Keep a batch small
enough to finish before any proxy timeout (OpenShift routes cut requests at
30 s by default); run `POST /$/compact/<dataset>?deleteOld=true` after a very
large load to reclaim what is left.

Failures: every file that is skipped (does not parse) or fails to upload is
printed with its reason at the end and written, one path per line, to
failed-files-<timestamp>.txt (change with --failed-file). Re-submit just those
with:  python3 LoadToFuseki.py @failed-files-<timestamp>.txt  [same options]
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

import requests
from requests.adapters import HTTPAdapter

from rdf_validation import rdf_problem

RDF_CONTENT_TYPE = "application/rdf+xml"
NT_CONTENT_TYPE = "application/n-triples"
DEFAULT_BATCH_SIZE = 1
SCRIPT_DIR = Path(__file__).resolve().parent

DEFAULT_RETRIES = 3
RETRY_BACKOFF = [2, 5, 10]   # seconds to wait before attempt 2, 3, 4


def load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip("'\"")
        os.environ.setdefault(key, value)


def collect_files(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for path in paths:
        if path.is_file():
            if path.suffix.lower() == ".rdf":
                files.append(path)
            else:
                print(f"Warning: skipping non-.rdf file: {path}", file=sys.stderr)
        elif path.is_dir():
            files.extend(sorted(path.rglob("*.rdf")))
        else:
            print(f"Warning: path not found, skipping: {path}", file=sys.stderr)
    return files


def data_url(base_url: str, dataset: str, graph: str | None = None) -> str:
    url = f"{base_url.rstrip('/')}/{dataset.strip('/')}/data"
    if graph:
        url += "?" + urlencode({"graph": graph})
    return url


def clear_target(
    session: requests.Session, base_url: str, dataset: str, graph: str | None,
    clear_all: bool, dry_run: bool,
) -> None:
    if clear_all:
        url = f"{base_url.rstrip('/')}/{dataset.strip('/')}/update"
        operation = "CLEAR ALL"
        print(f"  POST {url}  update={operation}")
    else:
        url = data_url(base_url, dataset, graph)
        if not graph:
            url += "?default"
        print(f"  DELETE {url}")

    if dry_run:
        return

    try:
        if clear_all:
            response = session.post(
                url, data={"update": operation}, timeout=60, allow_redirects=False
            )
        else:
            response = session.delete(url, timeout=60, allow_redirects=False)
    except requests.RequestException as exc:
        raise SystemExit(f"Failed to clear Fuseki data: {exc}") from exc

    if not 200 <= response.status_code < 300:
        raise SystemExit(
            f"Failed to clear Fuseki data: HTTP {response.status_code}: "
            f"{response.text[:200]}"
        )


def resolve_credentials(
    username: str | None, password: str | None
) -> tuple[str | None, str | None]:
    if not username:
        if password:
            raise SystemExit(
                "FUSEKI_PASSWORD / --password set without a username "
                "(use --username or FUSEKI_USERNAME)"
            )
        return None, None
    if not password:
        password = getpass.getpass(f"Password for Fuseki user {username!r}: ")
    return username, password


def make_session(username: str | None, password: str | None) -> requests.Session:
    session = requests.Session()
    if username:
        session.auth = (username, password)
    # One connection pool per host; allow up to 4 connections (future parallelism)
    adapter = HTTPAdapter(pool_connections=1, pool_maxsize=4)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def post_with_retries(
    session: requests.Session,
    url: str,
    body: bytes,
    content_type: str,
    retries: int = DEFAULT_RETRIES,
) -> int:
    """POST ``body`` and retry on HTTP 5xx / connection errors. Returns the status code
    (0 for a connection error that outlasted the retries)."""
    for attempt in range(1, retries + 2):
        try:
            resp = session.post(
                url,
                data=body,
                headers={"Content-Type": content_type},
                timeout=60,
            )
            code = resp.status_code
        except requests.RequestException as exc:
            code = 0
            detail = str(exc)
        else:
            detail = resp.text

        if str(code).startswith("2"):
            if attempt > 1:
                print(f"  OK after {attempt} attempts")
            return code

        is_last = attempt == retries + 1
        is_retryable = str(code).startswith("5") or code == 0
        if is_last or not is_retryable:
            print(f"  FAILED HTTP {code}: {detail[:200]}", file=sys.stderr)
            return code

        wait = RETRY_BACKOFF[min(attempt - 1, len(RETRY_BACKOFF) - 1)]
        print(
            f"  HTTP {code} — retrying in {wait}s (attempt {attempt}/{retries + 1})",
            file=sys.stderr,
        )
        time.sleep(wait)

    return code  # unreachable


def load_file(
    session: requests.Session,
    path: Path,
    url: str,
    dry_run: bool,
    retries: int = DEFAULT_RETRIES,
) -> int:
    """Upload one RDF/XML file as its own request (one Fuseki transaction)."""
    if dry_run:
        auth_hint = f" (auth: {session.auth[0]})" if session.auth else ""
        print(f"  POST {url}{auth_hint}  < {path}")
        return 204
    return post_with_retries(
        session, url, path.read_bytes(), RDF_CONTENT_TYPE, retries
    )


def build_batch(paths: list[Path]) -> tuple[bytes, list[Path], list[Path]]:
    """Parse RDF/XML files into one graph and serialize it as N-Triples.

    Each file is parsed on its own, so blank nodes stay distinct between files
    (concatenating separately converted N-Triples files could make labels
    collide) and a file that fails to parse adds nothing to the batch.
    Returns (n-triples bytes, files parsed, files that failed to parse).
    """
    from rdflib import Graph  # only needed when batching

    batch = Graph()
    good: list[Path] = []
    bad: list[Path] = []
    for path in paths:
        part = Graph()
        try:
            part.parse(str(path), format="xml")
        except Exception as exc:  # rdflib raises several parser-specific errors
            print(f"  PARSE ERROR {path.name}: {str(exc)[:200]}", file=sys.stderr)
            bad.append(path)
            continue
        batch += part
        good.append(path)
    return batch.serialize(format="nt").encode("utf-8"), good, bad


def _reason(code: int) -> str:
    return "connection error" if code == 0 else f"HTTP {code}"


def load_batch(
    session: requests.Session,
    paths: list[Path],
    url: str,
    dry_run: bool,
    retries: int = DEFAULT_RETRIES,
) -> tuple[int, list[tuple[Path, str]]]:
    """Upload ``paths`` as a single request.

    Returns (files loaded, [(file, reason), ...] for every file that was skipped
    or failed), so the caller can report them for re-submission.

    If the server rejects the batch with a 4xx (for example one file produced
    invalid data), the files are retried one by one so only the bad one fails.
    A 5xx or connection failure that outlasts the retries marks the whole batch
    failed; re-run those files afterwards (re-uploading is harmless).
    """
    if dry_run:
        auth_hint = f" (auth: {session.auth[0]})" if session.auth else ""
        print(f"  POST {url}{auth_hint}  < {len(paths)} files as one batch")
        return len(paths), []

    body, good, bad = build_batch(paths)
    failures: list[tuple[Path, str]] = [(p, "does not parse as RDF/XML") for p in bad]
    if not good:
        return 0, failures

    code = post_with_retries(session, url, body, NT_CONTENT_TYPE, retries)
    if str(code).startswith("2"):
        return len(good), failures
    if str(code).startswith("4") and len(good) > 1:
        print("  Batch rejected; retrying its files one by one", file=sys.stderr)
        ok = 0
        for path in good:
            single = load_file(session, path, url, False, retries)
            if str(single).startswith("2"):
                ok += 1
            else:
                failures.append((path, _reason(single)))
        return ok, failures
    failures.extend((p, f"batch failed: {_reason(code)}") for p in good)
    return 0, failures


def write_failed_list(path: Path, failures: list[tuple[Path, str]]) -> None:
    """One path per line, so it can be passed back as ``@<file>``."""
    path.write_text("".join(f"{p}\n" for p, _ in failures))


def _fmt_duration(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    return f"{m}m{s:02d}s" if m else f"{s}s"


def main() -> None:
    load_env_file(SCRIPT_DIR / "fuseki.env")

    parser = argparse.ArgumentParser(
        description="Load RDF into Apache Jena Fuseki via the Graph Store Protocol.",
        # `LoadToFuseki.py @failed-files-....txt` loads the files a previous run listed
        fromfile_prefix_chars="@",
    )
    parser.add_argument(
        "paths",
        nargs="+",
        type=Path,
        help="RDF file(s) or directory(ies) to load",
    )
    parser.add_argument(
        "-b", "--base-url",
        default=os.environ.get("FUSEKI_BASE_URL", "http://localhost:3030"),
        help="Fuseki base URL (default: $FUSEKI_BASE_URL or http://localhost:3030)",
    )
    parser.add_argument(
        "-d", "--dataset",
        default=os.environ.get("FUSEKI_DATASET"),
        help="Dataset name (default: $FUSEKI_DATASET)",
    )
    parser.add_argument(
        "-g", "--graph",
        default=os.environ.get("FUSEKI_GRAPH"),
        help="Named graph URI to load into (default: default graph)",
    )
    parser.add_argument(
        "-u", "--username",
        default=os.environ.get("FUSEKI_USERNAME"),
        help="Fuseki username (default: $FUSEKI_USERNAME)",
    )
    parser.add_argument(
        "-p", "--password",
        default=os.environ.get("FUSEKI_PASSWORD"),
        help="Fuseki password (default: $FUSEKI_PASSWORD; prompted if username set)",
    )
    parser.add_argument(
        "-r", "--retries",
        type=int,
        default=DEFAULT_RETRIES,
        help=f"Max retries on HTTP 5xx (default: {DEFAULT_RETRIES})",
    )
    parser.add_argument(
        "-n", "--dry-run",
        action="store_true",
        help="Print what would be posted without sending",
    )
    clear_options = parser.add_mutually_exclusive_group()
    clear_options.add_argument(
        "--clear-target", action="store_true",
        help="Clear the graph being loaded before importing",
    )
    clear_options.add_argument(
        "--clear-all", action="store_true",
        help="Clear all graphs in the dataset before importing",
    )
    parser.add_argument(
        "-B", "--batch-size",
        type=int,
        default=int(os.environ.get("FUSEKI_BATCH_SIZE", DEFAULT_BATCH_SIZE)),
        help=(
            "Files per request (default: $FUSEKI_BATCH_SIZE or "
            f"{DEFAULT_BATCH_SIZE}). Above 1 the files are merged into one "
            "N-Triples POST (needs rdflib), which commits one Fuseki transaction "
            "per batch instead of per file and avoids most on-disk waste. "
            "Keep each batch under ~30 s if you go through an OpenShift route."
        ),
    )
    parser.add_argument(
        "--failed-file",
        type=Path,
        default=None,
        help=(
            "Where to list files that were skipped or failed (default: "
            "failed-files-<timestamp>.txt in the current directory, written only "
            "when something failed). Re-submit them with @<that file>."
        ),
    )
    args = parser.parse_args()

    if not args.dataset:
        parser.error("dataset name is required (-d / --dataset or FUSEKI_DATASET)")
    if args.batch_size < 1:
        parser.error("--batch-size must be at least 1")

    clearing = args.clear_target or args.clear_all
    if clearing:
        missing_paths = [path for path in args.paths if not path.exists()]
        if missing_paths:
            raise SystemExit(
                "Cannot clear: input paths not found: "
                + ", ".join(str(path) for path in missing_paths)
            )
        invalid_paths = [
            path for path in args.paths
            if not path.is_dir() and not (path.is_file() and path.suffix.lower() == ".rdf")
        ]
        if invalid_paths:
            raise SystemExit(
                "Cannot clear: inputs must be directories or RDF files: "
                + ", ".join(str(path) for path in invalid_paths)
            )
        empty_dirs = [
            path for path in args.paths
            if path.is_dir() and not any(path.rglob("*.rdf"))
        ]
        if empty_dirs:
            raise SystemExit(
                "Cannot clear: no RDF files found in: "
                + ", ".join(str(path) for path in empty_dirs)
            )
    files = collect_files(args.paths)
    if not files:
        raise SystemExit("No RDF files found.")
    if clearing:
        for path in files:
            try:
                problem = rdf_problem(path)
            except OSError as exc:
                raise SystemExit(f"Cannot clear: cannot read {path}: {exc}") from exc
            if problem is not None:
                raise SystemExit(f"Cannot clear with invalid RDF/XML {path}: {problem}")

    username, password = resolve_credentials(args.username, args.password)

    url = data_url(args.base_url, args.dataset, args.graph)
    total = len(files)

    print(f"Fuseki:  {args.base_url.rstrip('/')}")
    print(f"Dataset: {args.dataset}")
    print(f"Graph:   {args.graph or '(default graph)'}")
    print(f"Auth:    {username if username else '(none)'}")
    print(f"Files:   {total}")
    print(f"Retries: {args.retries} on HTTP 5xx")
    print(f"Batch:   {args.batch_size} file(s) per request")
    print()

    if clearing:
        scope = "ALL graphs in the dataset" if args.clear_all else (
            f"named graph {args.graph}" if args.graph else "the default graph"
        )
        print(f"WARNING: This will clear {scope} before loading.")
        if not args.dry_run:
            try:
                confirmation = input("Type CLEAR to continue: ")
            except EOFError:
                raise SystemExit("Clear cancelled: confirmation was not provided.")
            if confirmation != "CLEAR":
                raise SystemExit("Clear cancelled; no data was changed.")

    ok = 0
    failures: list[tuple[Path, str]] = []
    start = time.monotonic()

    with make_session(username, password) as session:
        if clearing:
            clear_target(
                session, args.base_url, args.dataset, args.graph,
                args.clear_all, args.dry_run,
            )
        for first in range(0, total, args.batch_size):
            chunk = files[first:first + args.batch_size]
            done = first + len(chunk)
            pct = done * 100 // total
            elapsed = time.monotonic() - start
            eta = ""
            if first > 0:
                rate = first / elapsed
                remaining = (total - done) / rate
                eta = f"  eta {_fmt_duration(remaining)}"
            if args.batch_size == 1:
                print(f"[{done}/{total}] ({pct}%){eta}  {chunk[0].name}")
                code = load_file(session, chunk[0], url, args.dry_run, args.retries)
                if str(code).startswith("2"):
                    ok += 1
                else:
                    failures.append((chunk[0], _reason(code)))
            else:
                print(
                    f"[{done}/{total}] ({pct}%){eta}  "
                    f"batch of {len(chunk)}: {chunk[0].name} .. {chunk[-1].name}"
                )
                n_ok, n_failed = load_batch(
                    session, chunk, url, args.dry_run, args.retries
                )
                ok += n_ok
                failures.extend(n_failed)

    elapsed = time.monotonic() - start
    print()
    print(
        f"Done in {_fmt_duration(elapsed)}. "
        f"succeeded={ok} failed={len(failures)} total={total}"
    )
    if failures:
        failed_file = args.failed_file or Path(
            f"failed-files-{datetime.now():%Y%m%d-%H%M%S}.txt"
        )
        write_failed_list(failed_file, failures)
        print()
        print(f"{len(failures)} file(s) were skipped or failed:", file=sys.stderr)
        for path, reason in failures:
            print(f"  {path}  ({reason})", file=sys.stderr)
        print(f"\nList written to {failed_file}. Re-submit them with:", file=sys.stderr)
        print(f"  python3 LoadToFuseki.py @{failed_file} [same options]", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
