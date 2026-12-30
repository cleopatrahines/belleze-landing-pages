"""Collect bounded excerpts for known public permalinks. The public snapshot never carries plain text."""
import os
import html
import json
import re
import subprocess
from datetime import timedelta
from pathlib import Path

HERE = Path(__file__).parent
BOX = re.compile(r'[a-zA-Z0-9+/]{552,10000}={0,2}')
STAMP = re.compile(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+]00:00')


def excerpt(entry):
    pieces = []
    for field in ('content', 'summary'):
        element = entry.find('{*}' + field)
        if element is None:
            continue
        value = html.unescape(''.join(element.itertext()))
        value = re.sub(r'<[^>]*>', ' ', value)
        value = ' '.join(value.split())
        if re.search(r'alerts/feeds|google(?:\.\w+)+/url|site:reddit|(?:token|secret|password)\s*[:=]', value, re.I):
            continue
        value = re.sub(r'(?:https?://|www\.)\S+|\S+@\S+|\bu/[\w-]+|(?<!\w)@[\w-]+', '[redacted]', value, flags=re.I)
        value = re.sub(r'(?:\+?1[\s.-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}\b|\d{12,}', '[redacted]', value)
        if value and value not in pieces and value != '[redacted]':
            pieces.append(value)
    return ' … '.join(pieces)[:1200]


def identity(brand, url):
    return brand + '|' + url


def seal(entries, receiver):
    result = subprocess.run(['node', str(HERE / 'seal.mjs')],
                            input=json.dumps(dict(entries=entries, receiver=receiver)).encode(),
                            env={k:os.environ[k] for k in ('PATH','SYSTEMROOT') if k in os.environ},
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=30)
    boxes = json.loads(result.stdout)
    if set(boxes) != set(entries):
        raise ValueError('Missing boxes')
    for key, row in boxes.items():
        if set(row) != {'at','box'} or row['at'] != entries[key]['at'] or not BOX.fullmatch(row['box']):
            raise ValueError('Invalid box')
    return boxes


def collect(now, batches, records, matches, previous, receiver):
    """Match the exact brand and canonical post/comment URL, including prior history hits."""
    allowed = {identity(r['brand'],r['url']) for r in records}
    packets, fresh, revisions = {}, {}, {}
    stamp = now.isoformat(timespec='seconds')
    cutoff = (now - timedelta(days=120)).isoformat(timespec='seconds')
    old = previous.get('packets', {}) if previous.get('receiver') == receiver else {}
    for key, row in old.items():
        if key in allowed and STAMP.fullmatch(row.get('at','')) and cutoff <= row['at'] <= stamp and BOX.fullmatch(row.get('box','')):
            packets[key] = dict(at=row['at'],box=row['box'])
            if STAMP.fullmatch(row.get('revision','')):
                packets[key]['revision'] = row['revision']
    for source,batch in batches.items():
        if not batch:
            continue
        for frag in batch[-1]:
            key = identity(source.split('_')[0],frag['url'])
            value = frag.get('display')
            if key in allowed and value:
                revisions[key] = max(revisions.get(key,''), frag.get('revision',''))
                texts = fresh.setdefault(key,[])
                if value not in texts and len(texts)<3:
                    texts.append(value)
    # Reuse unchanged feed revisions within a day. Refresh undated entries every day.
    pending = {}
    for key, texts in fresh.items():
        if key not in packets or packets[key]['at'][:10] != stamp[:10] or packets[key].get('revision','') != revisions[key]:
            pending[key] = dict(text=' … '.join(texts)[:1500],at=stamp)
    state = 'ok'
    if pending:
        try:
            packets.update(seal(pending, receiver))
            for key in pending:
                if revisions[key]:
                    packets[key]['revision'] = revisions[key]
        except (OSError,ValueError,TypeError,subprocess.SubprocessError):
            state = 'seal_failed'
    return dict(receiver=receiver, packets=packets, state=state,
                matched={k:v for k,v in matches.items() if k in allowed and v in ('body','excerpt')})
