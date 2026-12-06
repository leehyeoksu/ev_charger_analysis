"""Collect published monthly EV new-registration aggregates as original XML."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import hashlib
import json
import logging
import msvcrt
import os
from pathlib import Path
import re
from threading import Event, Lock, local
import time
import xml.etree.ElementTree as ET

import requests

from collect_charger_info import KOREA_TIME, load_key, now, save_new


ENDPOINT = 'https://apis.data.go.kr/B553881/newRegistlnfoService_02/getnewRegistlnfoService02'
FUEL_CODE = '5'
FIRST_MONTH, LAST_MONTH = '2025-01', '2026-11'
REGIONS = dict(enumerate(('서울', '부산', '대구', '인천', '광주', '대전', '울산', '세종', '경기',
                          '강원', '충북', '충남', '전북', '전남', '경북', '경남', '제주'), 1))
DAILY_RUN_LIMIT = 850
PILOT = ('2026-11', 1)


def all_months():
    return [f'{year:04d}-{month:02d}' for year in range(2025, 2027) for month in range(1, 13)
            if FIRST_MONTH <= f'{year:04d}-{month:02d}' <= LAST_MONTH]


def xml_file(folder, request):
    month, region = request
    return folder / month / ('national.xml' if region is None else f'region_{region:02d}.xml')


def parse_response(payload):
    document = ET.fromstring(payload)
    for element in document.iter():
        element.tag = element.tag.rsplit('}', 1)[-1]
    code = (document.findtext('./header/resultCode') or document.findtext('.//returnReasonCode') or '').strip()
    counts = document.findall('./body/dtaCo')
    count = (counts[0].text or '').strip() if len(counts) == 1 else ''
    return (code if re.fullmatch(r'[0-9]{1,4}', code) else None,
            int(count) if re.fullmatch(r'[0-9]{1,12}', count) else None)


def collect(folder, key, pilot_path, pilot_time, retry_only):
    ledger = folder / 'requests.jsonl'
    plan_file = folder / 'plan.json'
    month_list = all_months()
    wanted = [(month, region) for month in month_list for region in (None, *REGIONS)]
    if len(wanted) * 2 > DAILY_RUN_LIMIT:
        raise ValueError('Collection plan exceeds budget')
    if not plan_file.exists():
        if pilot_path is None or pilot_time is None:
            raise ValueError('Checked pilot XML and request timestamp required for a new run')
        payload = pilot_path.read_bytes()
        code, count = parse_response(payload)
        if code != '00' or count is None or key.encode() in payload:
            raise ValueError('Invalid pilot XML')
        pilot = xml_file(folder, PILOT)
        pilot.parent.mkdir(exist_ok=True)
        if not pilot.exists():
            save_new(pilot, payload)
        if pilot.read_bytes() != payload:
            raise ValueError('Preserved pilot differs from the supplied XML')
        plan = {'endpoint': ENDPOINT, 'first_month': FIRST_MONTH, 'last_month': LAST_MONTH,
                'fuel_code': FUEL_CODE, 'region_codes': REGIONS, 'normal_requests': len(wanted),
                'daily_run_limit': DAILY_RUN_LIMIT, 'pilot': {'month': PILOT[0], 'region_code': PILOT[1],
                'at': datetime.fromtimestamp(pilot_time, KOREA_TIME).isoformat(timespec='seconds'),
                'http': 200, 'api_code': '00', 'count': count, 'sha256': hashlib.sha256(payload).hexdigest()}}
        save_new(plan_file, (json.dumps(plan, ensure_ascii=False, indent=2) + '\n').encode())
    plan = json.loads(plan_file.read_text(encoding='utf-8'))
    if (plan['endpoint'], plan['first_month'], plan['last_month'], plan['fuel_code'], plan['normal_requests']) != (
            ENDPOINT, FIRST_MONTH, LAST_MONTH, FUEL_CODE, len(wanted)):
        raise ValueError('Existing run has different collection parameters')
    if {int(code): name for code, name in plan['region_codes'].items()} != REGIONS:
        raise ValueError('Existing plan has a different region code table')

    events = [json.loads(line) for line in ledger.read_text(encoding='utf-8').splitlines() if line] if ledger.exists() else []
    # A published month's documented NODATA response is terminal for this run.
    unavailable = {(e['month'], e['region_code']) for e in events
                   if e['kind'] == 'result' and e.get('http') == 200 and e.get('api_code') in {'03', '3'}}
    today = now()[:10]
    used = int(plan['pilot']['at'].startswith(today)) + sum(e['kind'] == 'request' and e['at'].startswith(today) for e in events)
    saved = set()
    for request in wanted:
        target = xml_file(folder, request)
        if target.is_file():
            content = target.read_bytes()
            code, count = parse_response(content)
            if code != '00' or count is None or key.encode() in content:
                raise ValueError('Invalid previously saved response; file preserved')
            saved.add(request)
    print(f'PLAN months={len(month_list)} regional_codes={len(REGIONS)} expected={len(wanted)} existing={len(saved)} daily_limit={DAILY_RUN_LIMIT}', flush=True)

    ledger_lock = Lock()
    stop = Event()
    clients = local()
    last_started = 0.0

    def record(event):
        with ledger.open('a', encoding='utf-8') as output:
            output.write(json.dumps(event) + '\n')
            output.flush()
            os.fsync(output.fileno())

    def fetch(request):
        nonlocal used, last_started
        month, region = request
        with ledger_lock:
            if stop.is_set() or used >= DAILY_RUN_LIMIT:
                return request, None
            delay = 0.20 - (time.monotonic() - last_started)
            if delay > 0:
                time.sleep(delay)
            last_started = time.monotonic()
            used += 1
            record({'kind': 'request', 'month': month, 'region_code': region, 'at': now()})
        event = {'kind': 'result', 'month': month, 'region_code': region, 'at': now()}
        year, number = month.split('-')
        params = {'serviceKey': key, 'registYy': year, 'registMt': number, 'useFuelCode': FUEL_CODE}
        if region is not None:
            params['registGrcCode'] = str(region)
        try:
            if not hasattr(clients, 'session'):
                clients.session = requests.Session()
            with clients.session.get(ENDPOINT, params=params, timeout=(8, 18), allow_redirects=False, stream=True) as response:
                event['http'] = response.status_code
                if response.status_code in {401, 403, 429}:
                    stop.set()
                content = bytearray()
                for chunk in response.iter_content(8192):
                    content.extend(chunk)
                    if len(content) > 128 * 1024:
                        raise ValueError('Response size limit exceeded')
            code, count = parse_response(content)
            event.update(api_code=code, count=count)
            if code in {'20', '21', '22', '30', '31', '32'}:
                stop.set()
            if event['http'] == 200 and code in {'03', '3'}:
                event['status'] = 'data_unavailable'
            elif event['http'] != 200 or code != '00' or count is None:
                event['status'] = 'response_not_valid'
            elif key.encode() in content:
                event['status'] = 'credential_in_response'
                stop.set()
            else:
                target = xml_file(folder, request)
                target.parent.mkdir(exist_ok=True)
                save_new(target, content)
                event.update(status='saved', sha256=hashlib.sha256(content).hexdigest())
        except (requests.RequestException, ET.ParseError, ValueError, OSError) as error:
            event['status'] = type(error).__name__
            if isinstance(error, OSError) and not isinstance(error, requests.RequestException):
                stop.set()
        with ledger_lock:
            record(event)
        return request, event

    for _ in range(1 if retry_only else 2):
        missing = [request for request in wanted if request not in saved and request not in unavailable]
        if not missing or stop.is_set():
            break
        outcome = Counter()
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [pool.submit(fetch, request) for request in missing]
            for completed, future in enumerate(as_completed(futures), 1):
                request, event = future.result()
                if event is not None:
                    outcome[event['status']] += 1
                    if event['status'] == 'saved':
                        saved.add(request)
                    elif event['status'] == 'data_unavailable':
                        unavailable.add(request)
                    else:
                        print(f"ERROR {request[0]} region={request[1]} {event['status']} http={event.get('http')} code={event.get('api_code')}", flush=True)
                if completed % 36 == 0 or completed == len(missing):
                    print(f'PROGRESS saved={len(saved)}/{len(wanted)} responses={dict(outcome)}', flush=True)
    pending = [request for request in wanted if request not in saved and request not in unavailable]
    confirmed_unavailable = [request for request in wanted if request in unavailable and request not in saved]
    print(json.dumps({'saved': len(saved), 'expected': len(wanted), 'pending': pending, 'unavailable': confirmed_unavailable,
                      'used_today': used, 'auth_or_quota_stop': stop.is_set()}), flush=True)
    return 2 if pending else 0


def main():
    logging.disable(logging.CRITICAL)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pilot', type=Path)
    parser.add_argument('--pilot-time', type=float)
    parser.add_argument('--retry-only', action='store_true', help='One pass over remaining files only')
    args = parser.parse_args()
    project = Path(__file__).resolve().parent.parent
    folder = project / 'data' / 'raw' / 'vehicle_registration' / 'ev_monthly_202501_202611'
    folder.mkdir(exist_ok=True)
    with (folder / '.collection.lock').open('a+b') as lock_file:
        lock_file.seek(0)
        msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
        return collect(folder, load_key(project), args.pilot, args.pilot_time, args.retry_only)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f'Collection stopped ({type(error).__name__}). Review the plan and request ledger.', flush=True)
        raise SystemExit(1) from None
