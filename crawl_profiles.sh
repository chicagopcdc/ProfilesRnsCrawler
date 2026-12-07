#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

usage() {
    echo "Usage: $0 [--resume] {rush|uchicago}" >&2
    echo "       $0 <source-name> <search-url>" >&2
    echo "       $0 --resume <source-name>" >&2
}

resume=0
if [[ "${1:-}" == "--resume" ]]; then
    resume=1
    shift
fi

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
            if [[ "$resume" -eq 1 && "$1" =~ ^[[:alnum:]_-]+$ ]]; then
                source_name="$1"
                url=""
            else
                usage
                exit 2
            fi
            ;;
    esac
elif [[ $# -eq 2 ]]; then
    if [[ "$resume" -eq 1 ]]; then
        usage
        exit 2
    fi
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
csv_file="${SCRIPT_DIR}/links/${source_name}_people_links.csv"
progress_file="${SCRIPT_DIR}/logs/${source_name}_crawl_progress.log"
if [[ "$resume" -eq 1 ]]; then
    if [[ ! -f "$csv_file" || ! -d "$rdf_dir" ]]; then
        echo "Error: resume requires an existing profile CSV and RDF directory for ${source_name}." >&2
        exit 1
    fi
    mkdir -p "${SCRIPT_DIR}/rdf_archive"
    archive_dir="$(mktemp -d "${SCRIPT_DIR}/rdf_archive/$(date +%Y%m%d_%H%M%S).XXXXXX")"
    echo "Backing up existing crawl to ${archive_dir}"
    cp -Rp "$rdf_dir" "${archive_dir}/${source_name}"
    cp -p "$csv_file" "${archive_dir}/${source_name}_people_links.csv"
    if [[ -f "$progress_file" ]]; then
        cp -p "$progress_file" "${archive_dir}/${source_name}_crawl_progress.log"
    fi
elif [[ -d "$rdf_dir" || -f "$csv_file" || -f "$progress_file" ]]; then
    mkdir -p "${SCRIPT_DIR}/rdf_archive"
    archive_dir="$(mktemp -d "${SCRIPT_DIR}/rdf_archive/$(date +%Y%m%d_%H%M%S).XXXXXX")"
    echo "Archiving previous crawl state to ${archive_dir}"
    if [[ -d "$rdf_dir" ]]; then
        mv "$rdf_dir" "${archive_dir}/${source_name}"
    fi
    if [[ -f "$csv_file" ]]; then
        mv "$csv_file" "${archive_dir}/${source_name}_people_links.csv"
    fi
    if [[ -f "$progress_file" ]]; then
        mv "$progress_file" "${archive_dir}/${source_name}_crawl_progress.log"
    fi
fi

mkdir -p "$rdf_dir" "${SCRIPT_DIR}/links" "${SCRIPT_DIR}/logs"

if [[ -x "${SCRIPT_DIR}/.venv/bin/python" ]]; then
    python="${SCRIPT_DIR}/.venv/bin/python"
elif [[ -x "${SCRIPT_DIR}/venv/bin/python" ]]; then
    python="${SCRIPT_DIR}/venv/bin/python"
else
    python="python3"
fi

set -- \
    --url "$url" \
    --outfile "links/${source_name}_people_links.csv" \
    --rdf_folder "rdf/${source_name}" \
    --progress-file "logs/${source_name}_crawl_progress.log" \
    --error-log "logs/${source_name}_invalid_rdf.log"
if [[ "$resume" -eq 1 ]]; then
    set -- "$@" --resume
fi
exec "$python" "${SCRIPT_DIR}/GetProfiles.py" "$@"
