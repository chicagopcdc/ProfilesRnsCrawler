# ProfilesRnsCrawler

Loaders and snapshots of researcher profile data from [ProfilesRNS](https://profiles.catalyst.harvard.edu/) sites (RDF/XML), for the Julian platform that is deployed from [julian-openshift](https://github.com/chicagopcdc/julian-openshift). **The crawl itself now lives in julian-openshift** (see [Producing the data](#producing-the-data-crawl)); this repository holds the triple-store loaders and the committed snapshots.

| Path | What it is |
|---|---|
| `LoadToFuseki.py` | Loads RDF files into Apache Jena Fuseki (what Julian uses) |
| `LoadToGraphDB.py` | Loads RDF files into GraphDB (alternative store; not used by the deployed stack) |
| `links/` | Profile lists from the earlier crawl (`name,link,rdf_link`), one CSV per institution |
| `rdf/uchicago.zip`, `rdf/rush.zip` | Committed snapshots of the downloaded RDF, one file per researcher (about 4,970 files in total) |
| `fuseki.env.example`, `graphdb.env.example` | Templates for the loaders' settings |

## Setup

Python 3.9 or newer.

```bash
python3 -m venv env && source env/bin/activate
pip install -r requirements.txt        # or: uv sync (includes rdflib, needed for --batch-size)
```

## Producing the data (crawl)

The crawl runs as a scheduled job in the Julian OpenShift namespace (monthly by default, configurable), and is documented in the
[julian-openshift README](https://github.com/chicagopcdc/julian-openshift#profiles-crawler-scheduled-rdf-pull). It writes each run to a volume; copy a run out with
`profiles-crawler/export-rdf.sh` in that repository. The result is `uchicago/` and `rush/` folders that load with `LoadToFuseki.py` as described below.

The earlier `GetProfiles.py` and `ProfilesRnsCrawler.py` were removed from this repository when the job was added. They are in the git history (before the commit that removed them) if you need them. The committed snapshots in `rdf/` were produced with them.

### Where the updated data goes

Updated RDF snapshots are shared in this Box folder: <https://uchicago.app.box.com/folder/412587895085>. Download the files from there before running `LoadToFuseki.py` for a refresh. The zips committed in `rdf/` are only the snapshot as of the last commit and can be out of date.

To use a snapshot instead of re-crawling:

```bash
unzip -q rdf/uchicago.zip -d rdf/ && unzip -q rdf/rush.zip -d rdf/
```

This gives `rdf/uchicago/` and `rdf/rush/`. (The unzipped files are about 450 MB and are gitignored.)

## Loading into Fuseki

```bash
python3 LoadToFuseki.py \
  --base-url http://localhost:3030 \
  --dataset JULIAN \
  --username pipeline \
  rdf/uchicago/ rdf/rush/
```

| Option | Meaning |
|---|---|
| `paths` | RDF files or directories (searched recursively for `*.rdf`) |
| `-b`, `--base-url` | Fuseki URL (`$FUSEKI_BASE_URL`, default `http://localhost:3030`) |
| `-d`, `--dataset` | Dataset name (`$FUSEKI_DATASET`, required). Julian uses `JULIAN` |
| `-g`, `--graph` | Named graph URI. Omit to load into the default graph, which is what Julian expects |
| `-u`, `--username` / `-p`, `--password` | Credentials (`$FUSEKI_USERNAME` / `$FUSEKI_PASSWORD`). The password is prompted for if a username is given without one |
| `-r`, `--retries` | Retries on HTTP 5xx (default 3) |
| `-n`, `--dry-run` | Print what would be posted, send nothing |
| `-B`, `--batch-size` | Files per request (`$FUSEKI_BATCH_SIZE`, default 1). Above 1, files are merged into one N-Triples POST with rdflib, so Fuseki commits once per batch |
| `--failed-file` | Where to list skipped or failed files (default `failed-files-<timestamp>.txt`, written only if something failed) |

Settings can also live in `fuseki.env` (copy `fuseki.env.example`; it is gitignored), which the script reads on start. Command-line options override it.

**Batching.** Every POST is one Fuseki (TDB2) transaction, and TDB2 does not reclaim space until the database is compacted. Loading thousands of files one by one can therefore leave many times the real data size on disk (23 GB for this snapshot in one run). `--batch-size 50` avoids most of that. Keep a batch short enough to finish within any proxy timeout (OpenShift routes cut requests at 30 seconds), and time one batch first. After a very large load, compact the dataset (`POST /$/compact/<dataset>?deleteOld=true`). julian-openshift has a script and runbook for this.

**Failures.** Files that don't parse, or whose upload fails, are listed at the end and written to `failed-files-<timestamp>.txt`. Re-submit only those with `python3 LoadToFuseki.py @failed-files-<timestamp>.txt <same options>`.

Loading is additive: it POSTs triples through the Graph Store Protocol and never deletes any, so re-running it is safe. Use the `pipeline` user (or `admin`) on the deployed Fuseki. `readonly` cannot write.

The full snapshot is about 2.9 million triples and takes about 5 minutes against a local Fuseki. Against the deployed Fuseki, use the stage/swap/compact runbook in julian-openshift to replace existing data rather than loading straight over it.

## Loading into GraphDB

```bash
cp graphdb.env.example graphdb.env     # set the repository id and credentials
python3 LoadToGraphDB.py rdf/uchicago/
```

Options mirror the Fuseki loader (`-b`, `-r` for the repository id, `-u`, `-p`, `-n`), and settings come from `graphdb.env`. This loader is not part of the deployed stack.

## How this fits into Julian

[julian-openshift](https://github.com/chicagopcdc/julian-openshift) deploys Fuseki, and its README (Fuseki section: "Load RDF data" and "Refreshing the data") describes loading and refreshing the data in the cluster with `LoadToFuseki.py`. Its `local-dev.sh` downloads this repository at a pinned commit (`CRAWLER_REF`) to load Fuseki locally. If you change `LoadToFuseki.py` or the snapshots here, update `CRAWLER_REF` there when you want the change picked up.
