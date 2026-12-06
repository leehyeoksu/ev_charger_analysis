"""Check acquisition manifests without making API calls or rewriting originals."""
import hashlib
import json
from pathlib import Path
from xml.etree import ElementTree as ET


REF_FILES = ("legal_dong_codes_20261206.txt", "csv_region_name_review_20261206.json", "ev_region_code_mapping_20261206.csv")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def request_rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def validate_inputs(project):
    raw = project / "data/raw"
    reference = project / "data/reference"
    charger = raw / "charger_info/nationwide_20261206"
    registrations = raw / "vehicle_registration/ev_monthly_202501_202611"
    pages = sorted(charger.glob("page_*.xml"))
    stock_files = list(project.glob("*20250407.csv"))
    if len(stock_files) != 1:
        raise ValueError("Exactly one 20250407 vehicle stock CSV is required")
    stock = stock_files[0]
    charger_plan = load_json(charger / "plan.json")
    charger_log = request_rows(charger / "requests.jsonl")
    registration_plan = load_json(registrations / "plan.json")
    registration_log = request_rows(registrations / "requests.jsonl")
    saved = {row["page"]: row for row in charger_log if row.get("status") == "saved"}
    names = [f"page_{idx:05}.xml" for idx in range(1, charger_plan["baseline_pages"] + 1)]
    if [path.name for path in pages] != names or len(pages) != 54:
        raise ValueError("Charger XML page sequence differs from collection plan")
    for number, file in enumerate(pages, 1):
        root = ET.parse(file)
        header = root.find("header")
        expected = min(charger_plan["page_size"], charger_plan["baseline_total"] - (number - 1) * charger_plan["page_size"])
        if (header.findtext("resultCode") != "00" or int(header.findtext("totalCount")) != charger_plan["baseline_total"]
                or int(header.findtext("pageNo")) != number or len(root.findall("body/items/item")) != expected
                or int(header.findtext("numOfRows")) not in {expected, charger_plan["page_size"]}):
            raise ValueError(f"Charger XML disagrees with manifest on page {number}")
        if number in saved and digest(file) != saved[number]["sha256"]:
            raise ValueError(f"Charger XML checksum mismatch on page {number}")
    end_time = max(row["at"] for row in saved.values())

    pilot = registration_plan["pilot"]
    saved_regs = {(row["month"], row["region_code"]): row["sha256"]
                  for row in registration_log if row.get("status") == "saved"}
    saved_regs[(pilot["month"], pilot["region_code"])] = pilot["sha256"]
    registrations_files = sorted(registrations.glob("*/*.xml"))
    actual_keys = {(file.parent.name, None if file.stem == "national" else int(file.stem.removeprefix("region_"))): file
                   for file in registrations_files}
    if saved_regs.keys() != actual_keys.keys() or len(actual_keys) != 409 or len(actual_keys) != len(registrations_files):
        raise ValueError("Registration files differ from their request ledger")
    for key, file in actual_keys.items():
        if digest(file) != saved_regs[key]:
            raise ValueError(f"Registration XML checksum mismatch for {key}")
    review = load_json(reference / "csv_region_name_review_20261206.json")
    if digest(stock) != review["provenance"]["csv_sha256"]:
        raise ValueError("Vehicle stock CSV checksum differs from the region review")
    sources = [*pages, *registrations_files, stock, charger / "plan.json", charger / "requests.jsonl",
               registrations / "plan.json", registrations / "requests.jsonl", *(reference / name for name in REF_FILES)]
    return pages, stock, registrations, end_time, sources


def evidence(project, paths):
    return {path.relative_to(project).as_posix(): digest(path) for path in paths}
