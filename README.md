# ProfilesRNS Crawler

Tools for collecting researcher profiles from ProfilesRNS sites as RDF/XML and
loading them into Apache Jena Fuseki or GraphDB.

## Requirements

- Python 3.9 or later
- `curl` for loading data into GraphDB
- Access to a ProfilesRNS site and a running RDF database

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Crawl profiles and download RDF

`crawl_profiles.sh` runs `GetProfiles.py` for Rush, UChicago, or another
compatible ProfilesRNS site. Before a fresh crawl, it moves existing RDF and
profile/progress metadata for the selected source into a unique folder under
`rdf_archive/`, then creates a fresh output directory.

```bash
./crawl_profiles.sh rush
./crawl_profiles.sh uchicago
./crawl_profiles.sh my_institution \
  'https://profiles.example.edu/search/default.aspx?searchtype=people&classuri=http://xmlns.com/foaf/0.1/Person&searchfor=&perpage=100&offset=0&page='
```

For a custom site, provide a source name containing only letters, numbers,
underscores, and hyphens, plus a paginated people-search URL ending in `page=`.
Quote the URL so the shell does not interpret its `&` characters.

To resume an interrupted download, stop any crawler for that source first:

```bash
./crawl_profiles.sh --resume rush
./crawl_profiles.sh --resume custom_source
```

Resume snapshots the current RDF directory, profile CSV, and progress log (if
present), then uses the existing CSV without fetching search pages again. Valid
RDF files are retained; missing or invalid files are retried. The progress log
is appended to during resume. Do not run concurrent crawlers for one source.

The wrapper uses `.venv` or `venv` Python if available, otherwise `python3`.
The crawler waits five seconds between RDF downloads. Progress events are
written as JSON Lines to `logs/<source>_crawl_progress.log`.

Updated RDF snapshots are also shared in the
[Box data folder](https://uchicago.app.box.com/folder/412587895085).

## Load RDF into Fuseki

Copy the example configuration and set the dataset, URL, and optional
credentials:

```bash
cp fuseki.env.example fuseki.env
python LoadToFuseki.py rdf/rush
```

Options include:

| Option | Meaning |
|---|---|
| `paths` | RDF files or directories, searched recursively |
| `-b`, `--base-url` | Fuseki URL |
| `-d`, `--dataset` | Dataset name, required |
| `-g`, `--graph` | Named graph URI; omitted means the default graph |
| `-u`, `--username` / `-p`, `--password` | Credentials; prompts for a password if needed |
| `-r`, `--retries` | HTTP 5xx retry count |
| `-n`, `--dry-run` | Validate and print requests without sending |
| `-B`, `--batch-size` | Files per request; values above 1 create one N-Triples batch |
| `--failed-file` | Output for files that were skipped or failed |
| `--clear-target` | Clear only the graph receiving the load |
| `--clear-all` | Clear every graph in the dataset |

The loader validates every selected RDF/XML file before confirmation, clearing,
or uploading. When clearing is requested, it displays the scope and requires
the user to type `CLEAR`. A clear followed by an import is not atomic; a failed
or interrupted import can leave a partially loaded dataset.

```bash
./load_fuseki.sh --clear-all --dry-run rdf/uchicago
./load_fuseki.sh --clear-all rdf/uchicago
./load_fuseki.sh --clear-target rdf/uchicago
./load_fuseki.sh --batch-size 50 rdf/uchicago
```

Every POST is one Fuseki transaction. Batching multiple files reduces transaction
overhead and on-disk growth, but keep each batch within proxy timeouts. After a
large load, compact the dataset according to the deployment runbook.

Files that do not parse or fail to upload are recorded in a failed-files list.
Re-submit them with:

```bash
python LoadToFuseki.py @failed-files-20260101-120000.txt [same options]
```

## Load RDF into GraphDB

```bash
cp graphdb.env.example graphdb.env
python LoadToGraphDB.py rdf/uchicago
```

Options mirror the Fuseki loader (`-b`, `-r`, `-u`, `-p`, `-n`), and settings
come from `graphdb.env`.

The local `fuseki.env` and `graphdb.env` files are ignored by Git.

## RDF validation

`rdf_validation.py` is shared by the crawler and loader. It rejects malformed
RDF/XML, graphs with no triples, invalid IRIs, and RDF for which `rdflib` emits
warnings. This catches malformed subjects, objects, predicates, and datatypes
before Fuseki receives them.

Invalid crawler downloads are not saved. Invalid existing files are removed and
logged to `logs/<source>_invalid_rdf.log` before a replacement download is
attempted. Read failures propagate so an unchecked file is never deleted.

To inspect or clean files already on disk:

```bash
python find_invalid_rdf_iris.py --dir rdf
python find_invalid_rdf_iris.py --dir rdf/rush --delete
./find_invalid_rdf_iris.sh
./find_invalid_rdf_iris.sh rush
```

Deletion is disabled by default. Review dry-run output before adding `--delete`.
Cleanup results are written to `logs/invalid_rdf_cleanup.log`.

## Project files

- `GetProfiles.py` — crawl profiles and download RDF.
- `crawl_profiles.sh` — archive prior state and run fresh or resumed crawls.
- `ProfilesRnsCrawler.py` — pagination, extraction, CSV, and download helpers.
- `LoadToFuseki.py` — batch-aware upload, validation, and guarded clearing.
- `load_fuseki.sh` — run the Fuseki loader from any directory.
- `LoadToGraphDB.py` — upload RDF to GraphDB.
- `rdf_validation.py` — shared RDF/XML and IRI validation.
- `find_invalid_rdf_iris.py` / `.sh` — inspect or delete invalid RDF.
- `links/` — profile names and URLs.
- `rdf/` — downloaded RDF exports organized by source.
