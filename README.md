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

## Check RDF files for invalid IRIs

`find_invalid_rdf_iris.py` parses RDF/XML files and scans their
`rdf:about`/`rdf:resource` attributes for suspicious IRI characters. It defaults
to scanning the `rdf` directory and does not delete files unless `--delete` is
specified:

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
the dry-run output before enabling deletion. Results are written to
`logs/invalid_rdf_cleanup.log` and printed to the console.

## Project files

- `GetProfiles.py` — crawl profiles and download RDF exports.
- `crawl_profiles.sh` — archive prior RDF output and run a fresh crawl for
  Rush, UChicago, or a custom ProfilesRNS source.
- `ProfilesRnsCrawler.py` — pagination, profile extraction, CSV writing, and
  RDF download helpers.
- `LoadToFuseki.py` — upload RDF to Fuseki using the Graph Store Protocol.
- `LoadToGraphDB.py` — upload RDF to GraphDB using `curl`.
- `find_invalid_rdf_iris.py` and `find_invalid_rdf_iris.sh` — validate RDF files
  and optionally remove invalid ones.
- `links/` — CSV files containing profile names and URLs.
- `rdf/` — downloaded RDF exports, organized by source.
