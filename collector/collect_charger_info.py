"""Download and resume an unfiltered getChargerInfo XML snapshot on Windows."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import contextlib
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import logging
import math
import msvcrt
import os
from pathlib import Path
import re
import tempfile
from threading import Event, Lock
import xml.etree.ElementTree as ET

import requests
from dotenv import dotenv_values


ENDPOINT = 'https://apis.data.go.kr/B552584/EvCharger/getChargerInfo'
PAGE_SIZE = 9999
DAILY_RUN_LIMIT = 120
RESPONSE_LIMIT = 32 * 1024 * 1024
KOREA_TIME = timezone(timedelta(hours=9))
PAGE_NAME = re.compile(r'page_(\d{5})\.xml')


def now():
    return datetime.now(KOREA_TIME).isoformat(timespec='seconds')


def page_file(folder, page):
    return folder / f'page_{page:05d}.xml'


def save_new(path, content):
    # On Windows rename fails if the final path already exists.
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.stem + '.', suffix='.part', delete=False) as temp:
        staged = Path(temp.name)
        try:
            temp.write(content)
            temp.flush()
            os.fsync(temp.fileno())
        except BaseException:
            temp.close()
            staged.unlink(missing_ok=True)
            raise
    try:
        staged.rename(path)
    finally:
        staged.unlink(missing_ok=True)


def xml_metadata(content):
    root = ET.fromstring(content)
    for element in root.iter():
        element.tag = element.tag.rsplit('}', 1)[-1]
    code = (root.findtext('.//resultCode') or root.findtext('.//returnReasonCode') or '').strip()
    fields = {'api_code': code if re.fullmatch(r'[0-9]{1,4}', code) else None}
    if code == '00':
        for field in ('totalCount', 'pageNo', 'numOfRows'):
            value = (root.findtext('.//' + field) or '').strip()
            if not re.fullmatch(r'[0-9]{1,9}', value):
                raise ValueError('Missing or invalid XML pagination field')
            fields[field] = int(value)
        fields['rows'] = len(root.findall('.//item'))
    return fields


def valid_page(meta, page):
    if meta.get('api_code') != '00' or meta['pageNo'] != page:
        return False
    expected = min(PAGE_SIZE, max(0, meta['totalCount'] - (page - 1) * PAGE_SIZE))
    # The API reports the actual row count in numOfRows on the short last page.
    return meta['rows'] == expected and meta['numOfRows'] in {PAGE_SIZE, expected}


def load_key(project):
    with contextlib.redirect_stderr(io.StringIO()):
        values = dotenv_values(project / '.env', encoding='utf-8-sig', interpolate=False)
    key = (values.get('DATA_GO_KR_API_KEY') or '').strip()
    if not key:
        raise ValueError('API key missing')
    return key


def collect(args, project, folder):
    key = load_key(project)
    ledger = folder / 'requests.jsonl'
    plan_file = folder / 'plan.json'
    ledger_lock = Lock()
    stop = Event()

    def record(event):
        with ledger_lock, ledger.open('a', encoding='utf-8') as output:
            output.write(json.dumps(event) + '\n')
            output.flush()
            os.fsync(output.fileno())

    if not plan_file.exists():
        if args.seed_page is None:
            raise ValueError('Provide the checked nationwide first page for a new run')
        seed = args.seed_page.read_bytes()
        first = xml_metadata(seed)
        if not valid_page(first, 1) or first['totalCount'] <= 0 or key.encode() in seed:
            raise ValueError('Invalid first page')
        pages = math.ceil(first['totalCount'] / PAGE_SIZE)
        if 2 * pages > DAILY_RUN_LIMIT:
            raise ValueError('Estimated requests exceed daily collection budget')
        if args.seed_time is None:
            raise ValueError('Provide the first request timestamp for a new run')
        seed_at = datetime.fromtimestamp(args.seed_time, KOREA_TIME).isoformat(timespec='seconds')
        plan = {'endpoint': ENDPOINT, 'scope': 'nationwide', 'page_size': PAGE_SIZE,
                'baseline_total': first['totalCount'], 'baseline_pages': pages, 'first_requested_at': seed_at,
                'daily_run_limit': DAILY_RUN_LIMIT}
        existing = page_file(folder, 1)
        if existing.exists() and existing.read_bytes() != seed:
            raise ValueError('Existing first page differs from supplied first page')
        if not existing.exists():
            save_new(existing, seed)
        save_new(plan_file, (json.dumps(plan, indent=2) + '\n').encode())

    plan = json.loads(plan_file.read_text(encoding='utf-8'))
    if (plan['endpoint'], plan['scope'], plan['page_size']) != (ENDPOINT, 'nationwide', PAGE_SIZE):
        raise ValueError('Saved run settings differ')
    # The initial probe counts as an API request even if setup was interrupted.
    events = [json.loads(line) for line in ledger.read_text(encoding='utf-8').splitlines() if line] if ledger.exists() else []
    day = now()[:10]
    used_today = int(plan['first_requested_at'].startswith(day)) + sum(
        e['kind'] == 'request' and e['at'].startswith(day) for e in events
    )
    successful = {}
    for path in sorted(folder.glob('page_*.xml')):
        match = PAGE_NAME.fullmatch(path.name)
        if not match:
            raise ValueError('Unrecognized saved page name')
        page = int(match[1])
        content = path.read_bytes()
        meta = xml_metadata(content)
        if key.encode() in content or not valid_page(meta, page):
            raise ValueError('Invalid saved page; preserved for review')
        successful[page] = meta
    if 1 not in successful:
        raise ValueError('Initial raw XML is missing')
    expected_pages = max(plan['baseline_pages'], *(math.ceil(m['totalCount'] / PAGE_SIZE) for m in successful.values()))
    print(f"PLAN total={plan['baseline_total']} pages={expected_pages} saved={len(successful)} used_today={used_today} cap={DAILY_RUN_LIMIT}", flush=True)

    def request_page(page):
        nonlocal used_today
        event = {'kind': 'result', 'page': page, 'at': now()}
        with ledger_lock:
            if stop.is_set() or used_today >= DAILY_RUN_LIMIT:
                return None
            used_today += 1
            with ledger.open('a', encoding='utf-8') as output:
                output.write(json.dumps({'kind': 'request', 'page': page, 'at': now()}) + '\n')
                output.flush()
                os.fsync(output.fileno())
        try:
            with requests.get(ENDPOINT, params={'ServiceKey': key, 'pageNo': page, 'numOfRows': PAGE_SIZE},
                              timeout=(10, 45), allow_redirects=False, stream=True) as response:
                event['http'] = response.status_code
                if response.status_code == 429:
                    stop.set()
                payload = bytearray()
                for chunk in response.iter_content(65536):
                    payload.extend(chunk)
                    if len(payload) > RESPONSE_LIMIT:
                        raise ValueError('Response size limit exceeded')
            meta = xml_metadata(payload)
            event.update(meta)
            if event['http'] == 429 or event['api_code'] in {'20', '21', '22', '30', '31', '32'}:
                stop.set()
            if event['http'] != 200 or not valid_page(meta, page):
                event['status'] = 'http_xml_or_pagination_error'
            elif key.encode() in payload:
                event['status'] = 'credential_in_response'
                stop.set()
            else:
                save_new(page_file(folder, page), payload)
                event.update(status='saved', sha256=hashlib.sha256(payload).hexdigest(), raw_bytes=len(payload))
        except (requests.RequestException, ET.ParseError, ValueError, OSError) as error:
            event['status'] = type(error).__name__
            if isinstance(error, OSError) and not isinstance(error, requests.RequestException):
                stop.set()
        record(event)
        print(f"PAGE {page:05d} {event['status']} http={event.get('http')} code={event.get('api_code')} rows={event.get('rows')} total={event.get('totalCount')}", flush=True)
        return event

    # Run one pass, then try remaining pages once. Newly reported tail pages
    # are included within the same budget. Completed pages never get rewritten.
    with ThreadPoolExecutor(max_workers=3) as pool:
        for _ in range(2):
            seen = set()
            while not stop.is_set() and used_today < DAILY_RUN_LIMIT:
                pending = [p for p in range(1, expected_pages + 1) if p not in successful and p not in seen]
                if not pending:
                    break
                batch = pending[:3]
                seen.update(batch)
                for event in pool.map(request_page, batch):
                    if event and event['status'] == 'saved':
                        successful[event['page']] = event
                        expected_pages = max(expected_pages, math.ceil(event['totalCount'] / PAGE_SIZE))
    missing = sorted(set(range(1, expected_pages + 1)) - successful.keys())
    print(json.dumps({'saved_pages': len(successful), 'expected_pages': expected_pages,
                      'missing_pages': missing, 'requests_used_today': used_today}), flush=True)
    return 2 if missing else 0


def main():
    logging.disable(logging.CRITICAL)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True, help='Nationwide dataset directory suffix (YYYYMMDD)')
    parser.add_argument('--seed-page', type=Path, help='Path to first nationwide XML page for a new run')
    parser.add_argument('--seed-time', type=float, help='Unix timestamp when the first request started')
    args = parser.parse_args()
    if not re.fullmatch(r'\d{8}', args.run):
        parser.error('--run must be eight digits')
    project = Path(__file__).resolve().parent.parent
    folder = project / 'data' / 'raw' / 'charger_info' / f'nationwide_{args.run}'
    folder.mkdir(exist_ok=True)
    with (folder / '.collection.lock').open('a+b') as lock_file:
        lock_file.seek(0)
        msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
        return collect(args, project, folder)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except ValueError as error:
        # Messages raised by parsing external content are suppressed.
        print(f'Collection stopped ({type(error).__name__}). Check plan, key, and saved pages.', flush=True)
        raise SystemExit(1) from None
    except Exception as error:
        print(f'Collection stopped ({type(error).__name__}). Check the request ledger.', flush=True)
        raise SystemExit(1) from None
