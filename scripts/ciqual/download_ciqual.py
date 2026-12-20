#!/usr/bin/env python3
"""Download the public Anses-Ciqual 2025 XML files from Recherche Data Gouv.

The Dataverse API is queried by persistent DOI, so file IDs and versioned
download URLs are not hard-coded. Raw files are stored under source/ciqual
(which is gitignored).
"""

from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path

import requests

PERSISTENT_ID = "doi:10.57745/RDMHWY"
API = "https://entrepot.recherche.data.gouv.fr/api"

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=Path("source"))
    args = parser.parse_args()
    target = args.output / "ciqual"
    target.mkdir(parents=True, exist_ok=True)

    try:
        response = requests.get(
            f"{API}/datasets/:persistentId/versions/:latest",
            params={"persistentId": PERSISTENT_ID}, timeout=60)
        response.raise_for_status()
        payload = response.json()
        if payload.get("status") != "OK":
            raise RuntimeError(f"Dataverse API status: {payload.get('status')}")
        files = payload["data"]["files"]
        xml_files = [f for f in files
                     if str(f.get("dataFile", {}).get("filename", "")).lower().endswith(".xml")]
        zip_files = [f for f in files
                     if str(f.get("dataFile", {}).get("filename", "")).lower().endswith(".zip")]
        selected = xml_files or zip_files
        if not selected:
            raise RuntimeError("The latest dataset version exposes no XML or ZIP files")

        for entry in selected:
            data_file = entry["dataFile"]
            file_id = data_file["id"]
            filename = Path(data_file["filename"]).name
            destination = target / filename
            if destination.exists() and destination.stat().st_size:
                print(f"  cached {filename}")
                continue
            url = f"{API}/access/datafile/{file_id}"
            print(f"  downloading {filename} ...")
            with requests.get(url, stream=True, timeout=(30, 180)) as download:
                download.raise_for_status()
                with destination.open("wb") as fh:
                    for chunk in download.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            fh.write(chunk)
            if filename.lower().endswith(".zip"):
                with zipfile.ZipFile(destination) as archive:
                    archive.extractall(target)
                destination.unlink()
        required = ("alim_", "alim_grp_", "compo_", "const_", "sources_")
        missing = [prefix for prefix in required
                   if not list(target.rglob(prefix + "*.xml"))]
        if missing:
            raise RuntimeError("Downloaded files do not include required XML sets: "
                               + ", ".join(missing))
        print(f"Ciqual 2025 source ready: {target}")
    except (requests.RequestException, KeyError, ValueError, RuntimeError,
            zipfile.BadZipFile) as exc:
        sys.exit(f"error downloading Ciqual 2025: {exc}")

if __name__ == "__main__":
    main()
