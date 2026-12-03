import argparse
import csv
import json
import os
import tempfile
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import ProfilesRnsCrawler as prc
from rdf_validation import rdf_problem


def write_progress(progress_file: Path, **event: object) -> None:
    event["updated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    with progress_file.open("a", encoding="utf-8") as output_file:
        output_file.write(json.dumps(event, ensure_ascii=False) + "\n")


def log_invalid_rdf(error_log: Path, file_name: str, reason: str, action: str) -> None:
    """One line in the invalid-RDF error log: when, which file, what is wrong, what was done."""
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    reason = " ".join(reason.split())  # one line per entry
    with error_log.open("a", encoding="utf-8") as output_file:
        output_file.write(f"{stamp} | {file_name} | {reason} | {action}\n")


def load_saved_profiles(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as input_file:
        reader = csv.DictReader(input_file)
        if not reader.fieldnames or not {"name", "link", "rdf_link"} <= set(reader.fieldnames):
            raise ValueError(f"Profile CSV is missing required columns: {path}")
        profiles = list(reader)
    if not profiles:
        raise ValueError(f"Profile CSV is empty: {path}")
    filenames = set()
    for profile in profiles:
        if not all(profile.get(key) for key in ("name", "link", "rdf_link")):
            raise ValueError(f"Profile CSV contains an incomplete row: {path}")
        filename = rdf_filename(profile["rdf_link"])
        if filename in filenames:
            raise ValueError(f"Profile CSV contains duplicate RDF filenames: {filename}")
        filenames.add(filename)
    return profiles


def rdf_filename(url: str) -> str:
    filename = urlsplit(url).path.rsplit("/", 1)[-1]
    if not filename or filename in (".", "..") or not filename.endswith(".rdf"):
        raise ValueError(f"Invalid RDF URL: {url}")
    return filename


def save_rdf(path: Path, data: bytes) -> None:
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output_file:
            temp_path = Path(output_file.name)
            output_file.write(data)
        os.replace(temp_path, path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description="A script to download profile RDF data from a ProfilesRNS website.")
    parser.add_argument("-u", "--url", type=str, help="The URL of the ProfilesRNS website to crawl.")
    parser.add_argument("-o", "--outfile", type=str, help="The output file to write.")
    parser.add_argument("-f", "--rdf_folder", type=str, help="The folder to save RDF data.")
    parser.add_argument(
        "--resume", action="store_true",
        help="Use the saved profile CSV and skip existing RDF files that are valid.",
    )
    parser.add_argument(
        "--progress-file",
        type=str,
        default="logs/crawl_progress.log",
        help="File for JSON Lines progress events (default: logs/crawl_progress.log).",
    )
    parser.add_argument(
        "--error-log",
        type=str,
        default="logs/invalid_rdf.log",
        help="File that gets one line per invalid RDF file removed, with the file name and the "
             "error (default: logs/invalid_rdf.log; appended to, never cleared).",
    )
    
    args = parser.parse_args()

    if (not args.url and not args.resume) or not args.outfile or not args.rdf_folder:
        parser.print_help()
        exit(1)

    # Example url = "https://profiles.rush.edu/search/default.aspx?searchtype=people&classuri=http://xmlns.com/foaf/0.1/Person&searchfor=&perpage=100&offset=0&page="
    url = args.url

    script_location = Path(__file__).resolve().parent
    progress_file = script_location / args.progress_file
    progress_file.parent.mkdir(parents=True, exist_ok=True)
    error_log = script_location / args.error_log
    error_log.parent.mkdir(parents=True, exist_ok=True)
    crawler = prc.ProfilesRnsCrawler(url)
    if args.resume:
        profiles = load_saved_profiles(script_location / args.outfile)
        write_progress(progress_file, status="resuming", total_profiles=len(profiles))
    else:
        progress_file.write_text("", encoding="utf-8")
        write_progress(progress_file, status="crawling_profiles")
        profiles = crawler.crawl()
        write_progress(
            progress_file,
            status="profiles_found",
            total_profiles=len(profiles),
        )
        crawler.save_profiles_to_csv(args.outfile)

    total_profiles = len(profiles)
    downloaded_count = 0
    failed_count = 0
    invalid_count = 0
    removed_count = 0
    skipped_count = 0
    for index, profile in enumerate(profiles, start=1):
        file_location = script_location / args.rdf_folder / rdf_filename(profile["rdf_link"])
        if file_location.is_file():
            existing_problem = rdf_problem(file_location)
            if existing_problem is None:
                if args.resume:
                    skipped_count += 1
                    continue
            else:
                # An invalid file is removed, never left to be loaded; it is fetched again below.
                file_location.unlink()
                removed_count += 1
                print(f"Removed invalid RDF {file_location.name}: {existing_problem}")
                log_invalid_rdf(error_log, file_location.name, existing_problem, "removed existing file")
        print(
            f"[{index}/{total_profiles}] Downloading RDF for "
            f"{profile['name']} from {profile['rdf_link']}"
        )
        write_progress(
            progress_file,
            status="downloading",
            index=index,
            total_profiles=total_profiles,
            name=profile["name"],
        )
        rdf_data = crawler.download_profile_rdf(profile['rdf_link'])
        problem = None
        if rdf_data:
            # Only RDF the triple store can load is kept (see rdf_validation.py).
            problem = rdf_problem(rdf_data)
        if rdf_data and problem is None:
            print(f"Successfully downloaded RDF for {profile['name']}")

            save_rdf(file_location, rdf_data)
            status = "downloaded"
            downloaded_count += 1
        elif rdf_data:
            print(f"Discarded invalid RDF for {profile['name']}: {problem}")
            log_invalid_rdf(error_log, file_location.name, problem, "download discarded")
            status = "invalid"
            invalid_count += 1
        else:
            status = "failed"
            failed_count += 1
        write_progress(
            progress_file,
            status=status,
            index=index,
            total_profiles=total_profiles,
            name=profile["name"],
            rdf_file=file_location.name,
            **({"reason": problem} if problem else {}),
        )
        time.sleep(5)  # Sleep for 5 seconds between requests to avoid overwhelming the server

    write_progress(
        progress_file,
        status="completed" if failed_count == 0 and invalid_count == 0 else "completed_with_failures",
        total_profiles=total_profiles,
        downloaded=downloaded_count,
        failed=failed_count,
        invalid=invalid_count,
        removed=removed_count,
        skipped=skipped_count,
    )


if __name__ == "__main__":
    main()