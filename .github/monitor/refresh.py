"""Read Google Alerts feeds, keep only leads with a reason, publish links, titles and reasons.

Each lead records why it was kept. Leads without a brand name, a buying question, a
complaint or a competitor are dropped and only counted. Team block rules come from the
state API and apply before anything is stored.
"""
import html
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree as ET

HERE = Path(__file__).parent
FEED_PLAN = json.loads((HERE / 'feeds.json').read_text(encoding='utf-8'))
SOURCES = ('DELLA', 'BELLEZE', 'DELLA_MARKET', 'BELLEZE_MARKET', *FEED_PLAN)
LIMIT = 2 * 1024 * 1024
MARKET_DAYS = 120
STATE_API = os.environ.get('STATE_API', '').rstrip('/')

PRODUCT = {
    'DELLA': r'\b(mini ?splits?|ductless|heat pumps?)\b',
    'BELLEZE': (r'\b(tv (?:stand|console|cabinet|wall)s?|media (?:console|cabinet|wall)s?|'
                r'entertainment (?:center|centre|unit|wall)s?|sideboards?|credenzas?|buffet(?: cabinet)?s?|'
                r'bookcases?|book ?shel(?:f|ves)|bar cabinets?|display cabinets?|curio(?: cabinet)?s?|'
                r'storage cabinets?|wall units?|fireplace (?:tv|console|stand|cabinet)s?|built ?ins?|'
                r'modular (?:furniture|storage|cabinets?|sideboards?))\b'),
}
RIVALS = {
    'DELLA': r'\b(mr ?cool|senville|daikin|mitsubishi|costway|pioneer|tosot|gree|midea|rovsun|cooper (?:and|&) hunter)\b',
    'BELLEZE': r'\b(walker edison|sauder|ameriwood|vasagle|nathan james|povison|mopio|ikea|besta|hemnes|billy)\b',
}
INTENT = (r'\b(which|recommend\w*|looking for|should i|vs|versus|worth it|ideas?|opinions?|help|need|budget|'
          r'best|suggestions?|alternatives?|where to buy|thoughts|choose|deciding)\b')
PAIN = (r'\b(broke|broken|leak\w*|not cooling|stopped working|error code|warranty|refund|returns?|'
        r'missing (?:parts?|pieces?)|damaged|wobbl\w*|customer service|never shuts off|cutting out|'
        r'issues?|problems?|cracked|sagging)\b')
NOISE = r'speaker|say about me|judge me|verdict|shelfie|rate my|gleanable|what does (?:my|this)'
DELLA_CONTEXT = (r'\bdella ?home\b|mini ?split|heat pump|air condition|'
                 r'\b(ac|btu|hvac|ductless|optima|serena|vario|econo|motto|\d{1,2}k)\b')
HVAC_SUBS = r'/r/(hvac(advice|people)?|diyheatpumps|heatpumps|minisplits|airconditioners)/'
OFF_TOPIC = (r'/r/(pauper|magictcg|mtg\w*|modernmagic|yugioh|spikes|edh|sims\d*|thesimscc|victoria3|ubcsauder)/',
             r'\b(deck tech|mana curve|sideboarding|mtg|main ?deck|magic the gathering|pool heat pump|'
             r'heat pump (?:dryer|water heater)|table ?top tv (?:stand|mount))\b')


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def download(source):
    url = os.environ[source + '_ALERT_FEED'].strip()
    if not re.fullmatch(r'https://www\.google\.com/alerts/feeds/[0-9]+/[0-9]+', url):
        raise ValueError('Invalid feed configuration')
    with build_opener(NoRedirects).open(url, timeout=25) as response:
        return response.read(LIMIT + 1)


def canonical(value):
    """Return a stable reddit.com permalink, or None for anything else."""
    target = urlsplit(value)
    if target.hostname == 'www.google.com' and target.path == '/url':
        params = parse_qs(target.query)
        target = urlsplit((params.get('url') or params.get('q') or [''])[0])
    if target.scheme not in ('http', 'https') or target.netloc not in {
            'reddit.com', 'www.reddit.com', 'old.reddit.com', 'm.reddit.com', 'new.reddit.com'}:
        return None
    if re.fullmatch(r'/comments/[a-z0-9]+/', target.path, re.ASCII):
        return 'https://www.reddit.com' + target.path
    match = re.fullmatch(r'/r/(\w{2,32})/comments/([a-z0-9]+)(?:/[^/]*(?:/([a-z0-9]+))?)?/?',
                         target.path, re.ASCII | re.I)
    if not match:
        return None
    sub, post, comment = match.groups()
    return f'https://www.reddit.com/r/{sub}/comments/{post}/' + (f'comment/{comment}/' if comment else '')


def lead_id(url):
    match = re.search(r'/comments/([a-z0-9]+)/(?:comment/([a-z0-9]+)/)?', url)
    return ('comment:' + match[2]) if match[2] else ('post:' + match[1])


def subreddit(url):
    match = re.search(r'/r/(\w+)/', url)
    return match[1].lower() if match else ''


def classify(brand, url, text, rules):
    """Return (lane, kind, reasons) for a kept lead, or (None, drop_reason, [])."""
    if brand == 'BELLEZE':
        hit = re.search(r'\bbelleze\b', text) and not (
            re.search(r'/r/(belize|bangalorerealestates)/', url, re.I) and not re.search(r'belleze\.com|belleze furniture', text))
    else:
        hit = re.search(r'\bdella(?:home)?\b', text) and (re.search(DELLA_CONTEXT, text) or re.search(HVAC_SUBS, url, re.I))
    if hit:
        return 'respond', '品牌提及', [f'提到 {brand}']
    if subreddit(url) in rules['subreddits']:
        return None, 'rule', []
    if any(phrase in text for phrase in rules['phrases']):
        return None, 'rule', []
    if re.search(OFF_TOPIC[0], url, re.I) or re.search(OFF_TOPIC[1], text) or re.search(NOISE, text):
        return None, 'noise', []
    product = re.search(PRODUCT[brand], text)
    if not product:
        return None, 'no_product', []
    rival, pain, intent = re.search(RIVALS[brand], text), re.search(PAIN, text), re.search(INTENT, text)
    reasons = [f'产品词 {product[0]}']
    if pain:
        reasons.append(f'问题词 {pain[0]}')
    if intent:
        reasons.append(f'意图词 {intent[0]}')
    if rival and (pain or intent):
        return 'opportunity', '竞品', [f'提到 {rival[0]}', *reasons]
    if pain:
        return 'opportunity', '痛点', reasons
    if intent or '?' in text:
        return 'opportunity', '求推荐', reasons if intent else [*reasons, '标题是问句']
    return None, 'no_intent', []


def read_feed(xml, source, now, rules):
    """Yield kept leads and fill per-source counts."""
    brand = source.split('_')[0]
    stats = dict(raw=0, kept=0, dropped=0, rule=0)
    if len(xml) > LIMIT or b'<!DOCTYPE' in xml.upper():
        raise ValueError('Invalid XML')
    root = ET.fromstring(xml.decode('utf-8-sig'))
    if root.tag != '{http://www.w3.org/2005/Atom}feed':
        raise ValueError('Invalid feed')
    if source in FEED_PLAN and not root.findtext('{*}title', '').strip().endswith(FEED_PLAN[source]['query']):
        raise ValueError('Feed query mismatch')
    leads = []
    for entry in root.findall('{*}entry'):
        stats['raw'] += 1
        link = entry.find('{*}link')
        url = canonical(link.get('href', '')) if link is not None else None
        published = entry.findtext('{*}published') or entry.findtext('{*}updated') or ''
        try:
            seen = datetime.fromisoformat(published.replace('Z', '+00:00'))
        except ValueError:
            seen = now
        if not url or seen < now - timedelta(days=30):
            stats['dropped'] += 1
            continue
        text = ' '.join(entry.findtext('{*}' + key, '') for key in ('title', 'content', 'summary'))
        text = ' '.join(re.sub('<[^>]*>', ' ', html.unescape(text)).lower().replace('-', ' ').split())
        lane, kind, reasons = classify(brand, url, text, rules)
        if not lane:
            stats['rule' if kind == 'rule' else 'dropped'] += 1
            continue
        stats['kept'] += 1
        leads.append(dict(id=lead_id(url), url=url, brand=brand, lane=lane, kind=kind, why=reasons,
                          source=source, first_seen=now.isoformat(timespec='seconds')))
    return leads, stats


def fetch_rules(get=None):
    """Team block rules. Failure means no rules, never a failed run."""
    try:
        if get:
            data = get()
        elif not STATE_API:
            raise ValueError('No state API')
        else:
            with build_opener(NoRedirects).open(STATE_API + '/api/rules', timeout=10) as response:
                data = json.load(response)
        return dict(subreddits={r['value'].lower() for r in data if r['kind'] == 'subreddit'},
                    phrases={r['value'].lower() for r in data if r['kind'] == 'phrase'})
    except Exception:
        return dict(subreddits=set(), phrases=set())


def blocked(lead, rules):
    title = (lead.get('title') or '').lower()
    return lead['lane'] != 'respond' and (
        subreddit(lead['url']) in rules['subreddits'] or any(p in title for p in rules['phrases']))


def build(now, history, previous, fetch, rules, reviewed=()):
    stamp = now.isoformat(timespec='seconds')
    known = {lead_id(row['url']) for row in history}
    cutoff = (now - timedelta(days=MARKET_DAYS)).isoformat()
    leads = {row['id']: row for row in previous.get('leads', [])
             if (row['lane'] == 'respond' or row['first_seen'] >= cutoff) and not blocked(row, rules)}
    for entry in reviewed:
        url = canonical(entry['url'])
        if url and lead_id(url) not in leads and entry['date'] >= cutoff[:10]:
            leads[lead_id(url)] = dict(id=lead_id(url), url=url, brand=entry.get('brand', 'BELLEZE'), lane='opportunity',
                                       kind='竞品' if entry['kind'] == '竞品讨论' else '求推荐', why=['人工核实'],
                                       source='reviewed', first_seen=entry['date'] + 'T00:00:00+00:00',
                                       title=entry['title'], tags=entry.get('tags', []))
    health = {}
    for source in SOURCES:
        old = previous.get('health', {}).get(source, {})
        record = dict(checked=stamp, ok=False, success=old.get('success'), fails=old.get('fails', 0) + 1,
                      last_raw=old.get('last_raw'), since=old.get('since', stamp), raw=0, kept=0, dropped=0, rule=0)
        if source in FEED_PLAN:
            record['label'] = FEED_PLAN[source]['label']
        health[source] = record
        try:
            found, stats = read_feed(fetch(source), source, now, rules)
        except Exception:
            # Never publish feed addresses or exception text.
            continue
        record.update(stats, ok=True, success=stamp, fails=0)
        if stats['raw']:
            record['last_raw'] = stamp
        for lead in found:
            if lead['id'] in known:
                continue
            saved = leads.setdefault(lead['id'], lead)
            if lead['lane'] == 'respond' and saved['lane'] != 'respond':
                leads[lead['id']] = dict(lead, title=saved.get('title'))
    ordered = sorted(leads.values(), key=lambda row: row['first_seen'])
    return dict(version=2, checked=stamp, leads=ordered[-3000:], health=health)


def resolve_titles(snapshot, lookup=None, budget=12):
    """Titles come from Reddit's official oEmbed endpoint, once per thread."""
    def fetch_title(link):
        request = Request('https://www.reddit.com/oembed?' + urlencode({'url': link}),
                          headers={'User-Agent': 'BellezeLandingPages/2.0 (Reddit Embed Preview; '
                                                 'https://cleopatrahines.github.io/belleze-landing-pages/)'})
        with build_opener(NoRedirects).open(request, timeout=10) as response:
            return html.unescape(json.load(response)['title']).strip()[:350]
    def parent(row):
        return row['url'].split('/comment/')[0]
    known = {parent(row): row['title'] for row in snapshot['leads'] if row.get('title')}
    for row in reversed(snapshot['leads']):
        link = parent(row)
        if link not in known and budget > 0:
            budget -= 1
            try:
                known[link] = (lookup or fetch_title)(link)
            except Exception as error:
                known[link] = ''
                if getattr(error, 'code', None) in (401, 403, 429):
                    budget = 0
            if not lookup:
                time.sleep(1)
        if known.get(link):
            row['title'] = known[link]


def migrate(old, rules):
    """One-off: carry version 1 leads over only if they pass today's rules on their title."""
    leads = []
    for row in old.get('rows', []) + old.get('market', []):
        url = canonical(row.get('url', ''))
        if not url or row.get('source') == 'reviewed':
            continue
        lane, kind, why = classify(row['brand'], url, (row.get('title') or '').lower(), rules)
        if lane:
            leads.append(dict(id=lead_id(url), url=url, brand=row['brand'], lane=lane, kind=kind, why=why,
                              source=row.get('source', 'v1'), first_seen=row.get('date') or row.get('discovered'),
                              title=row.get('title')))
    return dict(version=2, leads=leads)


if __name__ == '__main__':
    prior = Path('previous.json')
    previous = json.loads(prior.read_text(encoding='utf-8')) if prior.exists() else {}
    if previous.get('version') != 2:
        previous = migrate(previous, fetch_rules())
    history = json.loads(Path('monitor/history.json').read_text(encoding='utf-8'))
    reviewed = json.loads((HERE / 'reviewed.json').read_text(encoding='utf-8'))
    rules = fetch_rules()
    snapshot = build(datetime.now(timezone.utc), history, previous, download, rules, reviewed)
    resolve_titles(snapshot)
    snapshot['leads'] = [row for row in snapshot['leads'] if not blocked(row, rules)]
    Path('feed.json').write_text(json.dumps(snapshot, ensure_ascii=False) + '\n', encoding='utf-8')
    print('Sources:', {k: (v['ok'], v['raw'], v['kept']) for k, v in snapshot['health'].items()})
