"""Only publish canonical discussion links, derived topic labels and discovery times."""
import html
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, urlencode
from urllib.request import HTTPRedirectHandler, build_opener, Request
from xml.etree import ElementTree as ET
if __package__:
    from .cabinets import CATALOG, GROUPS, cabinet_tags, cabinet_opportunity, choice_signal
else:
    from cabinets import CATALOG, GROUPS, cabinet_tags, cabinet_opportunity, choice_signal

BRANDS = ('DELLA', 'BELLEZE')
FEED_PLAN = json.loads(Path(__file__).with_name('belleze_feeds.json').read_text(encoding='utf-8'))
SOURCES = (*BRANDS, 'DELLA_MARKET', 'BELLEZE_MARKET', *FEED_PLAN)
STANDARD = ['BELLEZE','belleze furniture','belleze.com',*CATALOG['series'],*CATALOG['competitors'],*GROUPS]
VARIANTS = [term for group in CATALOG['aliases'].values() for term in group]


def query_terms(title):
    # Count exact alternatives in the first OR group, not words used only as context.
    match = re.search(r'site:reddit\.com\s+\(([^()]+)\)', title, re.I)
    return {v.strip().strip('"').casefold() for v in match[1].split(' OR ')} if match else set()


def vocabulary_coverage(terms):
    def counts(words):
        return dict(covered=sum(w.casefold() in terms for w in words),total=len(words))
    return dict(standard=counts(STANDARD),aliases=counts(VARIANTS))


HVAC = json.loads(Path(__file__).with_name('della.json').read_text(encoding='utf-8'))


def hvac_tags(value, confirmed):
    text = re.sub(r'(\d),(\d{3})', r'\1\2', value.lower())
    text = re.sub(r'(\d)btus?\b',r'\1 btu', text)
    text = re.sub(r'[^a-z0-9]+',' ',text)
    text = re.sub(r'\bmini ?splits?\b','mini split',text)
    text = ' ' + re.sub(r'\b(part|zone)s\b',r'\1',text).strip() + ' '
    split = re.search(r' (mini split|optima|serena|vario|econo|motto) ',text)
    return [term for section in HVAC.values() for term, aliases in section.items()
            if (confirmed or not term.startswith('DELLA ')) and (split or term == 'DELLA rental kit')
            and any(' '+alias+' ' in text for alias in aliases.split('|'))]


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
    if re.fullmatch(r'/comments/[a-z0-9]+/',target.path,re.ASCII):
        return 'https://www.reddit.com' + target.path
    match = re.fullmatch(r'/r/(\w{2,32})/comments/([a-z0-9]+)(?:/[^/]*(?:/([a-z0-9]+))?)?/?',
                         target.path, re.ASCII | re.I)
    if not match:
        return None
    sub, post, comment = match.groups()
    return f'https://www.reddit.com/r/{sub}/comments/{post}/' + (f'comment/{comment}/' if comment else '')


DELLA_CONTEXT = r'\bdella\s*home\b|mini[ -]?split|heat pump|air condition|\b(ac|btu|hvac|ductless|optima|serena|vario|econo|motto|\d{1,2}k)\b'
DELLA_COMPETITORS = r'\b(mr ?cool|senville|daikin|mitsubishi|costway|pioneer|tosot|gree|midea)\b'
PRODUCT = {
    'DELLA': r'mini[ -]?split|ductless|heat pump',
}
SIGNALS = {
    'mini split': r'mini ?splits?',
    'heat pump': r'heat pumps?',
    'DIY': r'\bdiy\b',
    '安装': r'installation|installing',
    '车库': r'garage',
    '卧室': r'bedroom',
    '客厅': r'living room',
    '准备购买': r'about to (buy|order)|ready to buy',
    '工具租赁': r'vacuum pump|rental kit|install(?:ation)? kit|rent\w* .{0,20}tool|tool rental',
    '保修': r'\bwarrant(?:y|ies)\b',
    '配件': r'replacement parts|missing parts|wrong part|wrong piece|broken parts',
    '选型': r'what size|how many btu|sizing chart',
    '故障': r'not cooling|compressor failure|refrigerant leak|error code',
    '选购': r'looking for|recommend|which (?:one|model)|worth it|deciding between',
    '对比': r'\bvs\b|versus|compar',
}


def unrelated_market(brand, url, text):
    # "Sideboard" is also a deck-building term. A tabletop TV mount is not a cabinet.
    if brand == 'DELLA':
        return not re.search(r'mini[ -]?split|ductless',text,re.I) and bool(re.search(
            r'\b(pool heat pump|heat pump (?:dryer|water heater)|heat pump tumble dryer|heat pump pool)\b',text,re.I))
    return bool(re.search(r'/r/(pauper|magictcg|mtg\w*|modernmagic|yugioh|spikes|edh|sims\d*|thesimscc|victoria3|ubcsauder)/', url, re.I)
                or re.search(r'\b(deck tech|mana curve|sideboarding|mtg|main deck|maindeck|magic the gathering)\b', text, re.I)
                or re.search(r'\b(table ?top tv (stand|mount)|universal tv (stand|base)|tv stand legs)\b', text, re.I))


def read_feed(xml, brand, now, links=None, stats=None, opportunities=None, local=False, source=None, terms=None):
    stats = stats if stats is not None else {}
    stats.update(raw=0, invalid=0, stale=0, unrelated=0, matched=0, added=0, duplicate=0, market=0, newMarket=0)
    if len(xml) > LIMIT or b'<!DOCTYPE' in xml.upper():
        raise ValueError('Invalid XML')
    root = ET.fromstring(xml.decode('utf-8-sig'))
    if root.tag != '{http://www.w3.org/2005/Atom}feed':
        raise ValueError('Invalid feed')
    if brand == 'BELLEZE' and terms is not None:
        title = root.findtext('{*}title', '')
        if source in FEED_PLAN and not title.strip().endswith(FEED_PLAN[source]['query']):
            raise ValueError('Feed query mismatch')
        terms.update(query_terms(title))
    for entry in root.findall('{*}entry'):
        stats['raw'] += 1
        published = entry.findtext('{*}published') or entry.findtext('{*}updated')
        if published:
            try:
                event = datetime.fromisoformat(published.replace('Z', '+00:00'))
                if event.tzinfo is None:
                    raise ValueError()
            except ValueError:
                stats['invalid'] += 1
                continue
            if event < now - timedelta(days=30) or event > now + timedelta(minutes=5):
                stats['stale'] += 1
                continue
        link = entry.find('{*}link')
        try:
            url = canonical(link.get('href', '')) if link is not None else None
        except ValueError:
            url = None
        if not url:
            stats['invalid'] += 1
            continue
        if links is not None and '/comment/' in url:
            links.add(url)
        text = ' '.join(entry.findtext('{*}' + key, '') for key in ('title', 'content', 'summary'))
        text = re.sub('<[^>]*>', ' ', html.unescape(text)).lower()
        text = ' '.join(text.replace('-', ' ').split())
        if brand == 'BELLEZE':
            # Google snippets can include the community's navigation and description.
            text = re.sub(r'iconic mid century modern furniture pieces\.?\s*clear search\.?\s*search reddit', ' ', text)
            text = re.sub(r'\bbuilt in (?=(?:ambient |led )?(?:lights?|lighting|charger|speaker|planter)\b)', '', text)
        if brand == 'BELLEZE' and re.search(r'/r/(?:belize|bangalorerealestates)/', url, re.I) and not re.search(r'\bbelleze\.com\b|\bbelleze furniture\b',text):
            stats['unrelated'] += 1
            continue
        hit = (re.search(r'\bbelleze\b', text) if brand == 'BELLEZE' else
               re.search(r'\bdella(?:home)?\b', text) and (re.search(DELLA_CONTEXT, text) or re.search(
                   r'/r/(hvac(advice|people)?|diyheatpumps|heatpumps|minisplits)/', url, re.I)))
        labels = [label for label, rule in SIGNALS.items() if re.search(rule, text)]
        if brand == 'DELLA':
            labels += sorted({re.sub(' ', '', rival).upper() for rival in re.findall(DELLA_COMPETITORS, text)})
        tags = cabinet_tags(text, bool(hit)) if brand == 'BELLEZE' else hvac_tags(text, bool(hit))
        if brand == 'BELLEZE' and choice_signal(text) and '选购' not in labels:
            labels.append('选购')
        if not hit:
            rival = (any(t in CATALOG['competitors'] for t in tags) if brand == 'BELLEZE'
                     else re.search(DELLA_COMPETITORS, text))
            model = brand == 'BELLEZE' and any(t in CATALOG['productCodes'] for t in tags)
            relevant = (cabinet_opportunity(tags) or model or
                        (rival and re.search(r'\b(furniture|shelving|shelves|cabinet|cabinets|dresser|media storage)\b', text))
                        if brand == 'BELLEZE' else re.search(PRODUCT[brand], text))
            if brand == 'BELLEZE' and 'Built-ins' in tags and re.search(r'\b(house|atriums?|floor plans?)\b',text):
                relevant = bool(re.search(r'cabinet|shelv|bookcase|closet|storage|carpentr|media wall|tv stand|sideboard',text))
            if opportunities is not None and relevant and not unrelated_market(brand,url,text):
                category = '竞品讨论' if rival else '型号待核实' if model else '市场需求'
                lead = dict(brand=brand, kind=category,url=url, date=now.isoformat(timespec='seconds'), tags=list(dict.fromkeys(tags+labels)))
                if local:
                    lead['title'] = html.unescape(re.sub('<[^>]*>', '', entry.findtext('{*}title', '')))[:350]
                opportunities.append(lead)
                stats['market'] += 1
            else:
                stats['unrelated'] += 1
            continue
        stats['matched'] += 1
        topic = next((label for label, expr in TOPICS.items() if re.search(expr, text)), '品牌讨论')
        # Google timestamps are not guaranteed to be the original Reddit posting dates.
        row = dict(brand=brand, url=url, topic=topic, discovered=now.isoformat(timespec='seconds'))
        if local:
            row['title'] = html.unescape(re.sub('<[^>]*>', '', entry.findtext('{*}title', '')))[:350]
        if tags:
            row['tags'] = tags
        if labels:
            row['signals'] = labels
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

    targets = snapshot.get('market', []) + snapshot['rows']
    known = {parent(row):row['title'] for row in targets + history if row.get('title')}
    attempts = 0
    for row in reversed(targets):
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


def fetch_batches(sources, fetch):
    # Fetch independently, then merge in stable order. Original brand feeds win ties.
    def receive(source):
        try:
            return fetch(source)
        except Exception:
            return None
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(receive, sources))


def build(now, history, previous, fetch, sources=BRANDS, trigger='manual', *, backfill=()):
    cutoff = (now - timedelta(days=365)).isoformat()
    reviewed = {key(item) for item in history}
    current = {key(item): dict(item) for item in previous.get('rows', [])
               if (item['brand']=='BELLEZE' or item['discovered'] >= cutoff) and key(item) not in reviewed}
    links = set()
    stamp = now.isoformat(timespec='seconds')
    health = {}
    market = {(row['brand'], row['url']): dict(row) for row in previous.get('market', [])
              if row['date'] >= cutoff and canonical(row['url']) == row['url']
              and not unrelated_market(row['brand'],row['url'],row.get('title',''))}
    prior = previous.get('health', {})
    confirmed = {(item['brand'],item['url']) for item in history + list(current.values())}
    # Reviewed leads have a publication day only. Never pass them to the brand index.
    for entry in backfill:
        link = entry['url']
        if (entry['kind'] not in ('竞品讨论', '市场需求') or not link or canonical(link) != link or
                not cutoff[:10] < entry['date'] <= stamp[:10]):
            continue
        market.setdefault(('BELLEZE',link), dict(entry,brand='BELLEZE',source='reviewed'))
    terms = set()
    for source, xml in zip(sources, fetch_batches(sources,fetch)):
        brand = source.split('_')[0]
        last = prior.get(source, {})
        stats = dict(checked=stamp, success=last.get('success'), discovery=last.get('discovery'), ok=False)
        health[source] = stats
        if source in FEED_PLAN:
            stats['label'] = FEED_PLAN[source]['label']
        if xml is None:
            continue
        candidates, incoming = [], set()
        confirmed_terms = set()
        try:
            matches = list(read_feed(xml, brand, now, incoming, stats, candidates, trigger == 'local',source,confirmed_terms))
        except Exception:
            # Never include subscription addresses or exception text in public output.
            continue
        stats.update(ok=True, success=stamp)
        terms.update(confirmed_terms)
        links.update(incoming)
        for item in matches:
            confirmed.add((brand,item['url']))
            if key(item) in reviewed or key(item) in current:
                stats['duplicate'] += 1
            else:
                stats['added'] += 1
                stats['discovery'] = stamp
            if key(item) not in reviewed:
                saved = current.setdefault(key(item), item)
                saved['sources'] = sorted(set(saved.get('sources', [])) | {source})
                for field in ('tags','signals'):
                    if item.get(field):
                        saved[field] = list(dict.fromkeys(saved.get(field, []) + item[field]))
        for row in candidates:
            ident = (brand,row['url'])
            if ident in confirmed or ident in market:
                stats['duplicate'] += 1
                if ident in market:
                    market[ident]['tags'] = list(dict.fromkeys(market[ident].get('tags', []) + row['tags']))
                    if row['kind'] == '竞品讨论':
                        market[ident]['kind'] = row['kind']
                if ident in market and row.get('title'):
                    market[ident]['title'] = row['title']
                continue
            market[ident] = dict(row,source=source)
            stats['newMarket'] += 1
            stats['discovery'] = stamp
    # Extra permalinks from an existing discussion provide context only.
    # A reply is not a brand mention merely because it belongs to the same thread.
    # Keep BELLEZE's full brand history. Other feeds retain the existing rolling window.
    rows = [row for row in current.values() if row['brand']=='BELLEZE']
    rows.extend([row for row in current.values() if row['brand']!='BELLEZE'][-2500:])
    context = {r['url']:r['seen'] for r in previous.get('context', [])
               if r['seen'] >= cutoff and canonical(r['url']) == r['url']}
    for link in sorted(links):
        context.setdefault(link, now.isoformat(timespec='seconds'))
    parents = {item['url'].split('/comment/')[0].lower().rstrip('/') for item in history + rows}
    indexed = {item['url'].lower() for item in history + rows}
    extra = [dict(url=url, seen=seen) for url, seen in context.items()
             if '/comment/' in url and url.split('/comment/')[0].lower() in parents and url.lower() not in indexed]
    opportunity_rows = sorted((row for ident,row in market.items() if ident not in confirmed),
                              key=lambda row: row['date'])
    # Upgrade stored labels as well, retaining original links and discovery dates.
    for row in rows + opportunity_rows:
        if row['brand'] != 'BELLEZE':
            continue
        old = row.get('tags', [])
        source = ' | '.join([row.get('title', ''), *old])
        tags = cabinet_tags(source, 'kind' not in row)
        # The Google excerpt may be the only place the furniture context occurred.
        tags.extend(t for t in old if t in GROUPS and t not in tags)
        if 'kind' in row and any(t in CATALOG['competitors'] for t in tags):
            row['kind'] = '竞品讨论'
        signal = 'tags' if 'kind' in row else 'signals'
        labels = [t for t in old if t in SIGNALS]
        if choice_signal(source):
            labels.append('选购')
        row['tags'] = tags
        if labels:
            row[signal] = list(dict.fromkeys(row.get(signal, []) + labels))
    today = stamp[:10]
    days = {day: {source:dict(record) for source,record in counts.items()} for day, counts in previous.get('days', {}).items()
            if day >= (now - timedelta(days=27)).date().isoformat()}
    counts = days.setdefault(today, {})
    for source, stat in health.items():
        record = counts.setdefault(source, dict(runs=0, success=0, raw=0, added=0))
        record['runs'] += 1
        if stat['ok']:
            record['success'] += 1
            for field in ('raw','added'):
                record[field] += stat[field]
            record['newMarket'] = record.get('newMarket', 0) + stat['newMarket']
    scheduled = stamp if trigger == 'schedule' else previous.get('scheduled')
    return dict(checked=stamp, rows=rows, context=extra[-5000:], health=health, days=days,
                vocabulary=vocabulary_coverage(terms),
                trigger=trigger, scheduled=scheduled, market=opportunity_rows[-1500:])


def automatic_event(now, previous, env):
    """Return a verifiable automation record, None for manual, or False to skip."""
    trigger = env.get('GITHUB_EVENT_NAME')
    if trigger not in ('schedule', 'repository_dispatch'):
        return None
    run = env['GITHUB_RUN_ID']
    if not run.isdecimal():
        raise ValueError('Missing GitHub run ID')
    event = dict(run=run, event=trigger, checked=now.isoformat(timespec='seconds'))
    recent = previous.get('automation', [])
    if any(item['run'] == run for item in recent):
        return False
    if trigger == 'repository_dispatch':
        timer = env.get('TIMER_RUN', '')
        if (env.get('GITHUB_ACTOR') != 'github-actions[bot]' or
                env.get('TIMER_EVENT') != 'reddit-monitor-tick' or not timer.isdecimal()):
            raise ValueError('Unexpected timer source')
        if any(item.get('timer') == timer for item in recent):
            return False
        started = datetime.fromisoformat(env['TIMER_START'].replace('Z', '+00:00'))
        if now - started < timedelta(minutes=30):
            raise ValueError('Timer is early')
        event.update(timer=timer, started=started.isoformat(timespec='seconds'))
    elif previous.get('checked'):
        # Native cron can be delayed. Avoid duplicate reads when the timer is healthy.
        last = datetime.fromisoformat(previous['checked'].replace('Z', '+00:00'))
        grace = 35 if previous.get('trigger') == 'repository_dispatch' else 25
        if now - last < timedelta(minutes=grace):
            return False
    return event


def reviewed_leads():
    return json.loads(Path(__file__).with_name('belleze_market.json').read_text(encoding='utf-8'))


def cloud_snapshot(now, history, previous, fetch, env):
    event = automatic_event(now, previous, env)
    if event is False:
        return None
    result = build(now, history, previous, fetch, SOURCES, env.get('GITHUB_EVENT_NAME','manual'),
                   backfill=reviewed_leads())
    log = previous.get('automation', [])
    if event:
        event.update(read=sum(stat['ok'] for stat in result['health'].values()), total=len(result['health']))
        log = [event, *log]
    result['automation'] = log[:12]
    return result


if __name__ == '__main__':
    prior = Path('previous.json')
    history = json.loads(Path('monitor/history.json').read_text(encoding='utf-8'))
    snapshot = cloud_snapshot(datetime.now(timezone.utc), history,
                              json.loads(prior.read_text(encoding='utf-8')) if prior.exists() else {},
                              download, os.environ)
    if snapshot is None:
        print('Snapshot already current or timer already handled. No data write.')
        raise SystemExit(0)
    resolve_titles(snapshot, history)
    Path('feed.json').write_text(json.dumps(snapshot, ensure_ascii=False) + '\n', encoding='utf-8')
    print('Sources checked:', {k:v['ok'] for k,v in snapshot['health'].items()})
    print('Verified query vocabulary:',snapshot['vocabulary'])
