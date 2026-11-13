import argparse
import json
import time
from datetime import datetime
from pathlib import Path

import ProfilesRnsCrawler as prc


def write_progress(progress_file: Path, **event: object) -> None:
    event["updated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    with progress_file.open("a", encoding="utf-8") as output_file:
        output_file.write(json.dumps(event, ensure_ascii=False) + "\n")


def main():
    parser = argparse.ArgumentParser(description="A script to download profile RDF data from a ProfilesRNS website.")
    parser.add_argument("-u", "--url", type=str, help="The URL of the ProfilesRNS website to crawl.")
    parser.add_argument("-o", "--outfile", type=str, help="The output file to write.")
    parser.add_argument("-f", "--rdf_folder", type=str, help="The folder to save RDF data.")
    parser.add_argument(
        "--progress-file",
        type=str,
        default="logs/crawl_progress.log",
        help="File for JSON Lines progress events (default: logs/crawl_progress.log).",
    )
    
    args = parser.parse_args()

    if not args.url or not args.outfile or not args.rdf_folder:
        parser.print_help()
        exit(1)

    # Example url = "https://profiles.rush.edu/search/default.aspx?searchtype=people&classuri=http://xmlns.com/foaf/0.1/Person&searchfor=&perpage=100&offset=0&page="
    url = args.url

    script_location = Path(__file__).resolve().parent
    progress_file = script_location / args.progress_file
    progress_file.parent.mkdir(parents=True, exist_ok=True)
    progress_file.write_text("", encoding="utf-8")
    write_progress(progress_file, status="crawling_profiles")

    crawler = prc.ProfilesRnsCrawler(url)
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
    for index, profile in enumerate(profiles, start=1):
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
        if rdf_data:
            print(f"Successfully downloaded RDF for {profile['name']}")

            file_location = script_location / f"{args.rdf_folder}/{profile['rdf_link'].split('/')[-1]}".strip()

            with open(file_location, "wb") as f:
                f.write(rdf_data)
            status = "downloaded"
            downloaded_count += 1
        else:
            status = "failed"
            failed_count += 1
        write_progress(
            progress_file,
            status=status,
            index=index,
            total_profiles=total_profiles,
            name=profile["name"],
            rdf_file=profile["rdf_link"].split("/")[-1],
        )
        time.sleep(5)  # Sleep for 5 seconds between requests to avoid overwhelming the server

    write_progress(
        progress_file,
        status="completed" if failed_count == 0 else "completed_with_failures",
        total_profiles=total_profiles,
        downloaded=downloaded_count,
        failed=failed_count,
    )


if __name__ == "__main__":
    main()