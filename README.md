# ProfilesRNS Crawler

Scripts for collecting researcher profile links and RDF exports from a
ProfilesRNS site, then loading RDF files into Apache Jena Fuseki or GraphDB.

## Requirements

- Python 3.9 or later
- `curl` for loading data into GraphDB
- Access to a ProfilesRNS site to crawl, and a running RDF database for imports

## Setup

From this directory, create and activate a virtual environment and install the
Python dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

The RDF validation script uses `rdflib`, which is not included in
`requirements.txt`. Install it separately if you plan to use that script:

```bash
python -m pip install rdflib
```

## Crawl profiles and download RDF

`crawl_profiles.sh` runs `GetProfiles.py` for Rush, UChicago, or another
compatible ProfilesRNS site. It moves an existing RDF folder for the selected
source into a uniquely named folder under `rdf_archive/`, creates a fresh
empty RDF folder, and then starts the crawl. Keeping archives outside `rdf/`
means recursive loader commands won't include old RDF files.

```bash
./crawl_profiles.sh rush
./crawl_profiles.sh uchicago
./crawl_profiles.sh my_institution \
  'https://profiles.example.edu/search/default.aspx?searchtype=people&classuri=http://xmlns.com/foaf/0.1/Person&searchfor=&perpage=100&offset=0&page='
```

For a custom site, provide a source name (letters, numbers, `_`, or `-`) and
its paginated people-search URL, ending with the `page=` parameter. Quote the
URL so the shell does not interpret its `&` characters. The site must use a
ProfilesRNS-compatible search-results page.

For example, to crawl a UChicago staging site using the `uchicago` output name:

```bash
./crawl_profiles.sh uchicago 'https://<staging-host>/<search-path>?...&page='
```

Replace the placeholder with the complete staging people-search URL. The
explicit URL selects staging; `./crawl_profiles.sh uchicago` without a URL
uses the production site. Using the same `uchicago` name archives the existing
`rdf/uchicago/` folder and overwrites `links/uchicago_people_links.csv` when
the crawler writes the new CSV. Use a distinct name such as
`uchicago_staging` to keep staging and production outputs separate.

To resume an interrupted download, **stop any crawler for that source first**,
then run:

```bash
./crawl_profiles.sh --resume rush
```

Resume copies the current RDF directory, profile CSV, and progress log (if
present) into a new `rdf_archive/` folder before making changes. It uses the
existing CSV rather than fetching search pages again, keeps well-formed XML
files in `rdf/rush/`, and retries missing or malformed XML files, including
previously failed downloads. This checks XML syntax, not whether the RDF is
semantically valid or up to date. A saved CSV and RDF directory are required.
Use `--resume <source-name>` for another source, including custom sources;
the CSV determines the URLs, so no search URL is needed. The progress log is
appended to on resume. Do not run two crawlers for the same source at once.

The wrapper uses `.venv` or `venv` Python if available, otherwise `python3`.
The output CSV is saved under `links/`, and RDF documents are saved under
`rdf/<source>/`. The crawler waits five seconds between RDF downloads to avoid
sending requests too quickly. Progress events are written to
`logs/<source>_crawl_progress.log` as JSON Lines; watch them while a crawl is
running with, for example:

```bash
tail -f logs/uchicago_crawl_progress.log
```

The log is replaced when a new crawl for the same source starts. Each event
includes a status and timestamp; download events also include the profile
index and total, so the latest `downloading` event identifies work in progress.

## Load RDF into a database

Both loaders accept one or more `.rdf` files or directories. When given a
directory, they find RDF files recursively.

### Apache Jena Fuseki

Copy the example configuration, then set the dataset, URL, and (if needed)
credentials for your Fuseki instance:

```bash
cp fuseki.env.example fuseki.env
# Edit fuseki.env
python LoadToFuseki.py rdf/rush
```

Alternatively, pass settings using `--base-url`, `--dataset`, `--graph`,
`--username`, and `--password`. The named graph is optional; without it, data
is loaded into the dataset's default graph. If a username is configured without
a password, the script prompts for one. Use `--dry-run` to print the planned
requests without uploading files.

For a fresh load, the wrapper can clear data before importing. Run it from any
directory; relative RDF paths are resolved from this project directory:

```bash
# Preview without clearing or uploading:
./load_fuseki.sh --clear-all --dry-run rdf/uchicago

# Clear every graph in the dataset, then load:
./load_fuseki.sh --clear-all rdf/uchicago

# Or clear only the graph being loaded (default graph unless --graph is set):
./load_fuseki.sh --clear-target rdf/uchicago

# Load without clearing anything:
./load_fuseki.sh rdf/uchicago
```

Clearing is irreversible: back up data first. The script displays the server,
dataset, and scope and requires typing `CLEAR` before it sends the clear
request. `--clear-all` uses the dataset's SPARQL Update endpoint; the account
must have permission to clear and write. A clear followed by an import is not
atomic: an interruption or failed upload can leave the dataset empty or
partially loaded. If clearing fails, loading does not start. All other loader
options, including `--graph`, are accepted by the wrapper.

### GraphDB

Copy the example configuration, then set the repository, URL, and (if
security is enabled) credentials:

```bash
cp graphdb.env.example graphdb.env
# Edit graphdb.env
python LoadToGraphDB.py rdf/uchicago
```

The example GraphDB credentials are placeholders; replace them with your
instance's credentials. Alternatively, pass settings using `--base-url`,
`--repo`, `--username`, and `--password`. If a username is configured without
a password, the script prompts for one. Use `--dry-run` to print the planned
`curl` commands without uploading files.

The local `fuseki.env` and `graphdb.env` files are ignored by Git.

## RDF validation

The crawler checks every RDF file before keeping it (`rdf_validation.py`). A file is rejected
when it is not valid RDF/XML, has no triples, contains an invalid IRI (illegal characters, bad
`%` escapes, no scheme, empty host; in subjects, objects, predicates and datatypes), or makes
rdflib warn. rdflib only warns about many bad IRIs and Fuseki is stricter than rdflib, so the
IRIs are checked directly.

- An invalid file is always removed, and each removal is logged with the file name and the error
  in `logs/<source>_invalid_rdf.log` (override with `--error-log`; appended to, never cleared):

  ```
  2026-12-03T15:02:11-06:00 | 14507330.rdf | invalid IRI (illegal character): 'https://…/a b' | download discarded
  2026-12-03T15:02:40-06:00 | 29668.rdf | not valid RDF/XML: SAXParseException: … | removed existing file
  ```

- A downloaded file that fails is **not saved** (`download discarded`). It is also recorded as
  `invalid` in the progress log (`logs/<source>_crawl_progress.log`), counted in the final
  `invalid` total, and the run ends as `completed_with_failures`.
- With `--resume`, existing files are validated too: an invalid one is **removed**
  (`removed existing file`, counted as `removed`) and downloaded again, and valid ones are
  skipped. Resuming checks every file on disk, so it takes a minute or two for a few thousand
  files. A file whose re-download then fails on the network stays removed and is retried on the
  next `--resume`.

To clean files already on disk (for example from an older crawl), use the standalone checker,
which runs the same checks. It defaults to scanning `rdf` and does not delete anything unless
`--delete` is given:

```bash
python find_invalid_rdf_iris.py --dir rdf
python find_invalid_rdf_iris.py --dir rdf/rush --delete
```

The wrapper can scan every subdirectory under `rdf`, or just one:

```bash
./find_invalid_rdf_iris.sh
./find_invalid_rdf_iris.sh rush
```

Add `--delete` to either command to remove files identified as invalid. Review
the dry-run output before enabling deletion; deleted files are gone, so re-crawl with
`--resume` to fetch them again. Results are written to `logs/invalid_rdf_cleanup.log` and
printed to the console.

## Project files

- `GetProfiles.py` — crawl profiles and download RDF exports.
- `crawl_profiles.sh` — archive prior RDF output and run a fresh crawl for
  Rush, UChicago, or a custom ProfilesRNS source.
- `ProfilesRnsCrawler.py` — pagination, profile extraction, CSV writing, and
  RDF download helpers.
- `LoadToFuseki.py` — upload RDF to Fuseki using the Graph Store Protocol.
- `load_fuseki.sh` — optionally clear Fuseki data and run the RDF loader.
- `LoadToGraphDB.py` — upload RDF to GraphDB using `curl`.
- `rdf_validation.py` — the RDF checks the crawler runs on every download.
- `find_invalid_rdf_iris.py` and `find_invalid_rdf_iris.sh` — run the same checks on
  files already on disk and optionally remove invalid ones.
- `links/` — CSV files containing profile names and URLs.
- `rdf/` — downloaded RDF exports, organized by source.
