"""Only publish canonical discussion links, derived topic labels and discovery times."""
import html
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, urlencode
from urllib.request import HTTPRedirectHandler, build_opener, Request
from xml.etree import ElementTree as ET
from cabinets import cabinet_tags

BRANDS = ('DELLA', 'BELLEZE')
LIMIT = 2 * 1024 * 1024
TOPICS = {
    '保修与售后': r'warrant|customer service|support|refund|return policy|replacement',
    '安装与工具': r'install|assembly|assemble|mounting|tool kit|rental|vacuum pump',
    '价格与选型': r'budget|cost|price|quote|recommend|worth',
    '机型对比': r'\bvs\b|versus|compar',
    '使用体验': r'review|experience|owner|using',
}


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def download(brand):
    url = os.environ[brand + '_ALERT_FEED'].strip()
    if not re.fullmatch(r'https://www\.google\.com/alerts/feeds/[0-9]+/[0-9]+', url):
        raise ValueError('Invalid feed configuration')
    with build_opener(NoRedirects).open(url, timeout=25) as response:
        return response.read(LIMIT + 1)


def canonical(value):
    target = urlsplit(value)
    if target.hostname == 'www.google.com' and target.path == '/url':
        params = parse_qs(target.query)
        target = urlsplit((params.get('url') or params.get('q') or [''])[0])
    if target.scheme not in ('http', 'https') or target.netloc not in {
            'reddit.com', 'www.reddit.com', 'old.reddit.com', 'm.reddit.com', 'new.reddit.com'}:
        return None
    match = re.fullmatch(r'/r/(\w{2,32})/comments/([a-z0-9]+)(?:/[^/]*(?:/([a-z0-9]+))?)?/?',
                         target.path, re.ASCII | re.I)
    if not match:
        return None
    sub, post, comment = match.groups()
    return f'https://www.reddit.com/r/{sub}/comments/{post}/' + (f'comment/{comment}/' if comment else '')


def read_feed(xml, brand, now, links=None):
    if len(xml) > LIMIT or b'<!DOCTYPE' in xml.upper():
        raise ValueError('Invalid XML')
    root = ET.fromstring(xml.decode('utf-8-sig'))
    if root.tag != '{http://www.w3.org/2005/Atom}feed':
        raise ValueError('Invalid feed')
    for entry in root.findall('{*}entry'):
        published = entry.findtext('{*}published') or entry.findtext('{*}updated')
        if published:
            event = datetime.fromisoformat(published.replace('Z', '+00:00'))
            if event < now - timedelta(days=30) or event > now + timedelta(minutes=5):
                continue
        link = entry.find('{*}link')
        if link is None:
            continue
        url = canonical(link.get('href', ''))
        if not url:
            continue
        if links is not None and '/comment/' in url:
            links.add(url)
        text = ' '.join(entry.findtext('{*}' + key, '') for key in ('title', 'content', 'summary'))
        text = re.sub('<[^>]*>', ' ', html.unescape(text)).lower()
        if brand == 'DELLA':
            if not re.search(r'\bdella(?:home)?\b', text):
                continue
            if not re.search(r'\bdella\s*home\b|mini[ -]?split|heat pump|air condition|\b(ac|btu|hvac)\b|ductless', text) and not re.search(
                    r'/r/(hvac(advice|people)?|diyheatpumps|heatpumps|minisplits)/', url, re.I):
                continue
        elif not re.search(r'\bbelleze\b', text):
            continue
        topic = next((label for label, expr in TOPICS.items() if re.search(expr, text)), '品牌讨论')
        # Google timestamps are not guaranteed to be the original Reddit posting dates.
        row = dict(brand=brand, url=url, topic=topic, discovered=now.isoformat(timespec='seconds'))
        if brand == 'BELLEZE':
            tags = cabinet_tags(text)
            if tags:
                row['tags'] = tags
        yield row


def key(row):
    parts = row['url'].rstrip('/').split('/')
    return (row['brand'], parts[-2], parts[-1].lower())


def resolve_titles(snapshot, history, lookup=None):
    """Use Reddit's official embed title, once per thread. Do not publish feed excerpts."""
    def fetch_title(link):
        request = Request('https://www.reddit.com/oembed?' + urlencode({'url': link}),
                          headers={'User-Agent': 'BellezeLandingPages/1.0 (Reddit Embed Preview; https://cleopatrahines.github.io/belleze-landing-pages/)'})
        with build_opener(NoRedirects).open(request, timeout=10) as response:
            return html.unescape(json.load(response)['title']).strip()[:350]

    def parent(row):
        return row['url'].split('/comment/')[0].rstrip('/')+'/'

    known = {parent(row):row['title'] for row in snapshot['rows'] + history if row.get('title')}
    attempts = 0
    for row in reversed(snapshot['rows']):
        link = parent(row)
        if link not in known and attempts < 12 and canonical(link) == link:
            if attempts and not lookup:
                time.sleep(1)
            attempts += 1
            try:
                known[link] = (lookup or fetch_title)(link)
            except Exception as error:
                known[link] = ''
                if getattr(error, 'code', None) in (401, 403, 429):
                    attempts = 12
        if known.get(link):
            row['title'] = known[link]


def build(now, history, previous, fetch):
    cutoff = (now - timedelta(days=365)).isoformat()
    reviewed = {key(item) for item in history}
    current = {key(item): item for item in previous.get('rows', [])
               if item['discovered'] >= cutoff and key(item) not in reviewed}
    links = set()
    for brand in BRANDS:
        try:
            matches = list(read_feed(fetch(brand), brand, now, links))
        except Exception as error:
            # Never propagate a private feed address to public logs.
            sys.exit(f'{brand} feed failed ({type(error).__name__}). Keeping the prior snapshot.')
        for item in matches:
            if key(item) not in reviewed:
                saved = current.setdefault(key(item), item)
                if item.get('tags'):
                    saved['tags'] = list(dict.fromkeys(saved.get('tags', []) + item['tags']))
    # Extra permalinks from an existing discussion provide context only.
    # A reply is not a brand mention merely because it belongs to the same thread.
    rows = list(current.values())[-2500:]
    context = {r['url']:r['seen'] for r in previous.get('context', [])
               if r['seen'] >= cutoff and canonical(r['url']) == r['url']}
    for link in sorted(links):
        context.setdefault(link, now.isoformat(timespec='seconds'))
    parents = {item['url'].split('/comment/')[0].lower().rstrip('/') for item in history + rows}
    indexed = {item['url'].lower() for item in history + rows}
    extra = [dict(url=url, seen=seen) for url, seen in context.items()
             if '/comment/' in url and url.split('/comment/')[0].lower() in parents and url.lower() not in indexed]
    return dict(checked=now.isoformat(timespec='seconds'), rows=rows, context=extra[-5000:])


if __name__ == '__main__':
    prior = Path('previous.json')
    history = json.loads(Path('monitor/history.json').read_text(encoding='utf-8'))
    snapshot = build(datetime.now(timezone.utc), history,
                     json.loads(prior.read_text(encoding='utf-8')) if prior.exists() else {}, download)
    resolve_titles(snapshot, history)
    Path('feed.json').write_text(json.dumps(snapshot, ensure_ascii=False) + '\n', encoding='utf-8')
    print('Both feeds checked. Active discovery links:', len(snapshot['rows']))
