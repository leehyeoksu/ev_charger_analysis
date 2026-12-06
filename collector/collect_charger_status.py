"""Archive the recent status updates returned by getChargerStatus."""

import argparse
from datetime import datetime
import hashlib
import json
import logging
import math
import msvcrt
import os
from pathlib import Path
from time import sleep
from urllib.parse import quote
import xml.etree.ElementTree as ET

import requests

from collect_charger_info import KOREA_TIME, PAGE_SIZE, RESPONSE_LIMIT, load_key, now, page_file, save_new, valid_page, xml_metadata


ENDPOINT = "https://apis.data.go.kr/B552584/EvCharger/getChargerStatus"
DAILY_LIMIT = 120
ATTEMPTS_PER_PAGE = 2
STOP_CODES = {"20", "21", "22", "30", "31", "32"}


def write_manifest(path, value):
    save_new(path, (json.dumps(value, indent=2) + "\n").encode())


def append_event(path, value):
    with path.open("a", encoding="utf-8") as output:
        output.write(json.dumps(value) + "\n")
        output.flush()
        os.fsync(output.fileno())


def replay(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def has_key(payload, key):
    return key.encode() in payload or quote(key, safe="").encode() in payload


def inspect_page(payload, page, key):
    if has_key(payload, key):
        raise ValueError("Sensitive response")
    meta = xml_metadata(payload)
    if not valid_page(meta, page):
        raise ValueError("Unexpected XML result or pagination")
    return meta


def fetch_page(session, key, page, options, folder, budget, deadline, baseline_total):
    events = folder / "requests.jsonl"
    for attempt in range(1, ATTEMPTS_PER_PAGE + 1):
        day = datetime.now(KOREA_TIME).date()
        daily_path = budget / f"daily_{day:%Y%m%d}.jsonl"
        if len(replay(daily_path)) >= DAILY_LIMIT or datetime.now(KOREA_TIME).timestamp() >= deadline:
            return None
        request_event = {"kind": "request", "at": now(), "run": folder.name, "page": page, "attempt": attempt}
        append_event(daily_path, request_event)
        append_event(events, request_event)
        result = {"kind": "result", "at": now(), "page": page, "attempt": attempt}
        retry = False
        try:
            params = {"ServiceKey": key, "pageNo": page, "numOfRows": PAGE_SIZE, "period": options["period"]}
            if options["zcode"]:
                params["zcode"] = options["zcode"]
            with session.get(ENDPOINT, params=params, timeout=(5, 15), allow_redirects=False, stream=True) as response:
                result["http"] = response.status_code
                if response.status_code != 200:
                    retry = response.status_code in {408, 500, 502, 503, 504}
                    result["status"] = "http_error"
                else:
                    payload = bytearray()
                    for chunk in response.iter_content(65536):
                        payload.extend(chunk)
                        if len(payload) > RESPONSE_LIMIT:
                            raise ValueError("Response limit exceeded")
                    if has_key(payload, key):
                        result["status"] = "credential_in_response"
                    else:
                        meta = xml_metadata(payload)
                        result.update(meta)
                        if not valid_page(meta, page):
                            result["status"] = "api_or_pagination_error"
                            retry = meta.get("api_code") not in STOP_CODES
                        elif baseline_total is not None and meta["totalCount"] != baseline_total:
                            result["status"] = "rolling_total_changed"
                        else:
                            save_new(page_file(folder, page), payload)
                            result.update(status="saved", sha256=hashlib.sha256(payload).hexdigest())
        except (requests.RequestException, ET.ParseError) as error:
            result["status"] = type(error).__name__
            retry = True
        except (ValueError, OSError) as error:
            result["status"] = type(error).__name__
        append_event(events, result)
        print(f"page={page} status={result['status']} http={result.get('http')} api={result.get('api_code')}", flush=True)
        if result["status"] == "saved":
            return result
        if not retry:
            break
        if attempt < ATTEMPTS_PER_PAGE:
            sleep(1)
    return None


def collect(folder, budget, key, options, session):
    plan_path = folder / "plan.json"
    if not plan_path.exists():
        write_manifest(plan_path, {**options, "started_at": now()})
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    if any(plan.get(field) != value for field, value in options.items()):
        raise ValueError("Run settings differ")
    deadline = datetime.fromisoformat(plan["started_at"]).timestamp() + options["period"] * 60

    pages = {}
    for path in sorted(folder.glob("page_*.xml")):
        number = int(path.stem.removeprefix("page_"))
        payload = path.read_bytes()
        pages[number] = {**inspect_page(payload, number, key), "sha256": hashlib.sha256(payload).hexdigest()}

    if pages and 1 not in pages:
        raise ValueError("First saved page missing")
    if 1 not in pages:
        first = fetch_page(session, key, 1, options, folder, budget, deadline, None)
        if first is None:
            return 2
        pages[1] = first
    total = pages[1]["totalCount"]
    expected = max(1, math.ceil(total / PAGE_SIZE))
    if expected > options["page_limit"] or any(number < 1 or number > expected or page["totalCount"] != total
                                              for number, page in pages.items()):
        raise ValueError("Run exceeds page limit or saved totals disagree")
    for page in range(1, expected + 1):
        if page not in pages:
            result = fetch_page(session, key, page, options, folder, budget, deadline, total)
            if result is None:
                return 2
            pages[page] = result

    manifest_path = folder / "manifest.json"
    summary = {"endpoint": ENDPOINT, "started_at": plan["started_at"], "period_minutes": options["period"],
               "zcode": options["zcode"], "pages": expected, "rows": total,
               "files": [{"file": page_file(folder, page).name, "rows": pages[page]["rows"],
                          "sha256": pages[page]["sha256"]} for page in range(1, expected + 1)]}
    if manifest_path.exists():
        if json.loads(manifest_path.read_text(encoding="utf-8")) != summary:
            raise ValueError("Manifest differs from preserved files")
        print(f"reused pages={expected} rows={total}", flush=True)
    else:
        write_manifest(manifest_path, summary)
        print(f"saved pages={expected} rows={total}", flush=True)
    return 0


def main():
    logging.disable(logging.CRITICAL)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", default=datetime.now(KOREA_TIME).strftime("%Y%m%d_%H%M%S"))
    parser.add_argument("--period", type=int, choices=range(1, 11), default=5, metavar="1-10")
    parser.add_argument("--zcode", help="Optional two-digit province code")
    parser.add_argument("--page-limit", type=int, choices=range(1, 11), default=10, metavar="1-10")
    args = parser.parse_args()
    try:
        if datetime.strptime(args.run, "%Y%m%d_%H%M%S").strftime("%Y%m%d_%H%M%S") != args.run:
            raise ValueError
    except ValueError:
        parser.error("--run must be YYYYMMDD_HHMMSS")
    if args.zcode and (len(args.zcode) != 2 or not args.zcode.isascii() or not args.zcode.isdecimal()):
        parser.error("--zcode must contain two ASCII digits")

    project = Path(__file__).resolve().parent.parent
    budget = project / "data" / "raw" / "charger_status"
    folder = budget / f"status_{args.run}"
    budget.mkdir(parents=True, exist_ok=True)
    options = {"endpoint": ENDPOINT, "period": args.period, "zcode": args.zcode, "page_limit": args.page_limit}
    with (budget / ".collection.lock").open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        folder.mkdir(exist_ok=True)
        print(f"run={args.run}", flush=True)
        with requests.Session() as session:
            return collect(folder, budget, load_key(project), options, session)


if __name__ == "__main__":
    try:
        code = main()
        if code:
            print("Collection incomplete. Review the request log. Use a fresh run after the status window expires.")
        raise SystemExit(code)
    except (OSError, ValueError, ET.ParseError) as error:
        print(f"Collection stopped ({type(error).__name__}). Review settings and the status request log.")
        raise SystemExit(1) from None
