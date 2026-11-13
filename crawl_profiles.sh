#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

usage() {
    echo "Usage: $0 {rush|uchicago}" >&2
    echo "       $0 <source-name> <search-url>" >&2
}

if [[ $# -eq 1 ]]; then
    case "$1" in
        rush)
            source_name="rush"
            url='https://profiles.rush.edu/search/default.aspx?searchtype=people&classuri=http://xmlns.com/foaf/0.1/Person&searchfor=&perpage=100&offset=0&page='
            ;;
        uchicago)
            source_name="uchicago"
            url='https://profiles.uchicago.edu/profiles/search/default.aspx?searchtype=people&classuri=http://xmlns.com/foaf/0.1/Person&searchfor=&perpage=100&offset=0&page='
            ;;
        *)
            usage
            exit 2
            ;;
    esac
elif [[ $# -eq 2 ]]; then
    source_name="$1"
    url="$2"
    if [[ ! "$source_name" =~ ^[[:alnum:]_-]+$ ]]; then
        echo "Error: source-name may contain only letters, numbers, underscores, and hyphens." >&2
        exit 2
    fi
    if [[ ! "$url" =~ ^https?:// ]] || [[ "$url" != *page= ]]; then
        echo "Error: search-url must be an HTTP(S) search URL ending in 'page='." >&2
        exit 2
    fi
else
    usage
    exit 2
fi

rdf_dir="${SCRIPT_DIR}/rdf/${source_name}"
if [[ -d "$rdf_dir" ]]; then
    mkdir -p "${SCRIPT_DIR}/rdf_archive"
    archive_dir="$(mktemp -d "${SCRIPT_DIR}/rdf_archive/$(date +%Y%m%d_%H%M%S).XXXXXX")"
    echo "Archiving previous RDF files to ${archive_dir}/${source_name}"
    mv "$rdf_dir" "${archive_dir}/${source_name}"
fi

mkdir -p "$rdf_dir" "${SCRIPT_DIR}/links" "${SCRIPT_DIR}/logs"

if [[ -x "${SCRIPT_DIR}/.venv/bin/python" ]]; then
    python="${SCRIPT_DIR}/.venv/bin/python"
elif [[ -x "${SCRIPT_DIR}/venv/bin/python" ]]; then
    python="${SCRIPT_DIR}/venv/bin/python"
else
    python="python3"
fi

exec "$python" "${SCRIPT_DIR}/GetProfiles.py" \
    --url "$url" \
    --outfile "links/${source_name}_people_links.csv" \
    --rdf_folder "rdf/${source_name}" \
    --progress-file "logs/${source_name}_crawl_progress.log"
