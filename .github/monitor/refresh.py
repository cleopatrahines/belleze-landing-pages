"""Read Google Alerts feeds, keep only leads with a reason, publish links, titles and reasons.

Each lead records why it was kept. Leads without a brand name, a buying question, a
complaint or a competitor are dropped and only counted.
"""
import html
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree as ET
import evidence

HERE = Path(__file__).parent
FEED_PLAN = json.loads((HERE / 'feeds.json').read_text(encoding='utf-8'))
SCENES = json.loads((HERE / 'scenes.json').read_text(encoding='utf-8'))
SOURCES = ('DELLA', 'BELLEZE', 'DELLA_MARKET', 'BELLEZE_MARKET', *FEED_PLAN)
LIMIT = 2 * 1024 * 1024
MARKET_DAYS = 120
TARGETS = {(key.split('_')[0], rule['community'].lower()): key
           for key, rule in FEED_PLAN.items() if rule.get('community')}


def target_terms(rule):
    # Community alerts have one OR group, including unquoted ASHP and minisplit.
    terms = rule.get('localTerms') or rule['query'].split('(', 1)[1].rstrip(')').split(' OR ')
    return re.compile(r'\b(?:' + '|'.join(re.escape(t.strip('"').lower()) for t in terms) + r')\b')


TERMS = {key: target_terms(FEED_PLAN[key]) for key in TARGETS.values()}
QUALIFIED = {'品牌提及', '竞品', '痛点', '求推荐'}

PRODUCT = {
    'DELLA': (r'\b(mini ?splits?|ductless|heat pumps?|air condition(?:ing|ers?)|window ac|portable (?:ac|aircon)|'
              r'central ac|central air|ac units?|hvac|garage heaters?|dehumidifiers?|rv ac|rooftop ac|ashp)\b'),
    'BELLEZE': (r'\b(tv (?:stand|console|cabinet|wall)s?|media (?:console|cabinet|wall)s?|'
                r'entertainment (?:center|centre|unit|wall)s?|sideboards?|credenzas?|buffet(?: cabinet)?s?|'
                r'bookcases?|book ?shel(?:f|ves)|bar cabinets?|display cabinets?|curio(?: cabinet)?s?|'
                r'storage cabinets?|wall units?|fireplace (?:tv|console|stand|cabinet)s?|built ?ins|'
                r'built ?in (?:cabinets?|shelves|shelving|storage|entertainment centers?|media walls?)|'
                r'modular (?:furniture|storage|cabinets?|sideboards?)|buffet tables?|ikea best[aå]|'
                r'(?:arched|fluted|reeded|curved|glass door|wood door|bar|buffet) cabinets?|tv units?|'
                r'entertainment stands?|media units?|av receiver storage|dining room storage|(?:buffet|bar|china|dining) hutch(?:es)?|'
                r'cabinets? (?:for|under|around|next to) (?:my |the |a )?tv)\b'),
}
RIVALS = {
    'DELLA': r'\b(mr ?cool|senville|daikin|mitsubishi|costway|pioneer|tosot|gree|midea|rovsun|cooper (?:and|&) hunter)\b',
    'BELLEZE': r'\b(walker edison|sauder|ameriwood|vasagle|nathan james|povison|mopio|castlery|ikea|besta|hemnes|billy)\b',
}
INTENT = (r'\b(which|recommend\w*|looking for|should i|vs|versus|worth it|ideas?|opinions?|help|need|budget|'
          r'best|suggestions?|alternatives?|where to buy|thoughts|choose|deciding)\b')
PAIN = (r'\b(broke|broken|leak\w*|not cooling|stopped working|error code|warranty|refund|returns?|'
        r'missing (?:parts?|pieces?)|damaged|wobbl\w*|customer service|never shuts off|cutting out|'
        r'issues?|problems?|cracked|sagging)\b')
NOISE = r'book ?shelf speakers?|bookshelf reward|wrong answers only|say about me|judge me|verdict|shelfie|rate my|gleanable|what does (?:my|this)'
APPLIANCE = r'\b(?:salad|crisper|vegetable) (?:drawers?|bins?)\b|\bbuilt ?in (?:fridge|refrigerator|freezer|dishwasher|oven|microwave)s?\b'
DELLA_CONTEXT = (r'\bdella ?home\b|mini ?split|heat pump|air condition|garage heater|dehumidifier|'
                 r'\b(ac|btu|hvac|ductless|optima|serena|vario|econo|motto|\d{1,2}k)\b')
HVAC_SUBS = r'/r/(hvac(advice|people)?|diyheatpumps|heatpumps|ukheatpumps|minisplits|airconditioners)/'
OFF_TOPIC = (r'/r/(pauper|magictcg|mtg\w*|\w+mtg|custommagic|modernmagic|yugioh|spikes|\w*edh|sims\d*|thesimscc|victoria3|ubcsauder)/',
             r'\b(deck tech|mana curve|sideboarding|mtg|main ?deck|magic the gathering|pool heat pump|'
             r'heat pump (?:dryer|water heater)|table ?top tv (?:stand|mount))\b')


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def download(source):
    url = os.environ[source + '_ALERT_FEED'].strip()
    if not re.fullmatch(r'https://www\.google\.com/alerts/feeds/[0-9]+/[0-9]+', url):
        raise ValueError('Invalid feed configuration')
    with build_opener(NoRedirects).open(url, timeout=15) as response:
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
    # Media URLs can end in /<slug>/video/. Using 'video' as a comment
    # identifier would accidentally merge unrelated video posts.
    if comment and comment.lower() == 'video':
        comment = None
    return f'https://www.reddit.com/r/{sub}/comments/{post}/' + (f'comment/{comment}/' if comment else '')


def lead_id(url):
    match = re.search(r'/comments/([a-z0-9]+)/(?:comment/([a-z0-9]+)/)?', url)
    return ('comment:' + match[2]) if match[2] else ('post:' + match[1])


def subreddit(url):
    match = re.search(r'/r/(\w+)/', url)
    return match[1].lower() if match else ''


def shelf_showcase(url, text):
    """Book and bookshelf communities often ask about reading tastes, not storage."""
    if subreddit(url) not in {'bookshelf', 'bookshelvesdetective', 'bookshelfdetective', 'redrising'}:
        return False
    return not re.search(
        r'\b(?:need|recommend|looking for|buy|where (?:did|can)|which|what kind of)\b.{0,38}\b(?:bookcase|shelving unit|new bookshelf|new bookshelves)\b'
        r'|\b(?:billy|hemnes|ikea|adjustable shelves|sagging|shelf depth|bookcase height|built ins|wall unit|shelf brackets?)\b',
        text, re.I)


def scene_tags(brand, text):
    """Match all required groups, with whole-word alternatives for English."""
    text = re.sub(r'(\d)\s*["″”]', r'\1 inch ', text.lower().replace('bestå', 'besta'))
    text = ' ' + re.sub(r'[^a-z0-9\u4e00-\u9fff]+', ' ', text).strip() + ' '
    text = text.replace(' mr cool ', ' mrcool ')

    def matches(options):
        return any((f' {word} ' if word.isascii() else word) in text for word in options.split('|'))

    return [term for group in SCENES[brand].values() for term, rule in group.items()
            if all(matches(options) for options in rule['all'])]


SHOWCASE = (r'\b(?:(?:my|our) (?:recently )?finished (?:tv|media|entertainment) (?:wall|unit|center)|'
            r'found (?:it |this )?(?:on |at |by )?(?:the )?(?:side of (?:the )?road|curb|roadside|dumpster)|'
            r'curb(?:side)? find|thrift (?:store )?find|i (?:made|built|restored|refinished)|'
            r'finally (?:bought|finished|got)|just (?:bought|finished|picked up)|my new (?:sideboard|credenza))\b')
BUY = (r'\b(?:where (?:can|could|do|did|to)|looking for|recommend(?:ations?)?|suggestions?|'
       r'which (?:one|cabinet|sideboard|credenza|tv stand)|should i (?:buy|get)|need (?:a|an|new)|'
       r'what (?:size|width|height|depth)|how (?:wide|deep|tall)|would .{1,45} fit)\b')
QUESTION = (r'\b(?:how (?:can|do|should|to|big|much)|what (?:are|is|would|to)|can (?:i|anyone)|'
            r'anyone (?:have|know|tried|using)|will .{1,50} fit|does .{1,50} (?:fit|work)|'
            r'fits?|suitable|too (?:wide|narrow|short|tall|small|big))\b')


def showcase(text):
    return bool(re.search(SHOWCASE, text) and not re.search(BUY, text))


def storage_signal(url, text):
    """Evidence of cabinet use even when no generic product name is present."""
    if subreddit(url) in ('ikea','ikeahacks','ikeapcstations') or re.search(r'\bikea\b', text):
        model = re.search(r'\b(ivar|kallax|billy|best[aå])\b', text)
        if model:
            model_name = 'IKEA ' + model[0].upper()
            if (re.search(r'\b(?:drill(?:ing)?|anchor(?:ing)?|screw(?:ing)?)\b', text)
                    and re.search(r'\b(?:mounting|support|weight|load|hold|cable management)\b', text)
                    and re.search(r'\b(?:can i|planning|how|safe|will it|anyone|recommend\w*)\b|\?', text)):
                return '竞品', [model_name, '柜体固定与承重', '钻孔、安装或走线咨询']
            dimensions = re.search(
                r'\b\d+(?:\.\d+)?\s*(?:cm|mm|inches|inch|in|")?\s*(?:or|vs\.?|versus|/)\s*'
                r'\d+(?:\.\d+)?\s*(?:cm|mm|inches|inch|in\b|")', text)
            if dimensions and re.search(r'\b(books?|shelves|storage|long wall|depth|deep|vinyl|records?|fit)\b', text):
                return '竞品', [model_name, '收纳尺寸选型', '比较两种尺寸与可用空间']
            if (re.search(r'\b(honeycomb|paper filling|particle ?board|mdf|cardboard|veneer)\b', text)
                    and re.search(r'\b(atrocious|flimsy|cheap|disappointed|peeling|swollen|weak|durability|sagging|warped)\b', text)):
                return '竞品', [model_name, '柜体材质反馈', '填充材料或饰面质量不满']
    if (re.search(r'\bsound ?bar\b', text) and re.search(r'\b(tv|television)\b', text)
            and re.search(r'\b(?:blocks?|blocking|obscures?|covering)\b.{0,25}\b(?:screen|tv|bottom of|sensor)\b', text)):
        return '痛点', ['影音柜摆放', '回音壁遮挡电视']
    if (re.search(r'\b(tv|television)\b', text) and re.search(r'\bsound ?bar\b', text)
            and re.search(r'\bfireplace\b', text)
            and re.search(r'\b(overlap\w*|obstruct\w*|blocks?|blocking|not compatible|not enough clearance)\b', text)):
        return '痛点', ['壁炉影音布局', '电视、回音壁与壁炉存在安装冲突']
    return None


def classify(brand, url, text, scenes=None, title=''):
    """Return (lane, kind, reasons) for a kept lead, or (None, drop_reason, [])."""
    if brand == 'BELLEZE':
        hit = re.search(r'\bbelleze\b', text) and not (
            re.search(r'/r/(belize|bangalorerealestates)/', url, re.I) and not re.search(r'belleze\.com|belleze furniture', text))
    else:
        hit = re.search(r'\bdella(?:home)?\b', text) and (re.search(DELLA_CONTEXT, text) or re.search(HVAC_SUBS, url, re.I))
    if hit:
        return 'respond', '品牌提及', [f'提到 {brand}']
    if (re.search(r'\b(?:for sale|selling (?:my|our|a|an)|wts|moving sale)\b', title)
            or re.search(r'/r/\w*(?:marketplace|classifieds|buysell|bazaar|mark[e]?t|forsale)\w*/', url, re.I)):
        return None, 'resale', []
    if (brand == 'DELLA' and re.search(r'\b(?:benefits of|guide to|explaining)\b', title)
            and re.search(r"\b(?:here are some things|i've seen a whole series|often asked)\b", text)):
        return None, 'guide', []
    if brand == 'BELLEZE' and re.search(APPLIANCE, text):
        return None, 'appliance', []
    # Google snippets can include unrelated questions from replies. Only apply
    # the showcase veto to posts, never to a comment under someone else's title.
    if brand == 'BELLEZE' and '/comment/' not in url and showcase(title or text) and not re.search(PAIN, text):
        return None, 'showcase', []
    if brand == 'BELLEZE' and shelf_showcase(url, text):
        return None, 'noise', []
    if brand == 'BELLEZE' and re.search(r'\b(ac wall unit|wall unit ac|wall unit air conditioner|wall mounted ac|rabbit hutch|bunny hutch|guinea pig hutch)\b', text):
        return None, 'noise', []
    if re.search(OFF_TOPIC[0], url, re.I) or re.search(OFF_TOPIC[1], text) or re.search(NOISE, text):
        return None, 'noise', []
    if brand == 'BELLEZE':
        if (re.search(r'\bwe built (?:it|this) out\b', text)
                and re.search(r'\bwould you have done\b', text) and not re.search(PAIN, text)):
            return None, 'showcase', []
        signal = storage_signal(url, text)
        if signal:
            return 'opportunity', *signal
        # An existing TV stand can simply describe where speakers are placed.
        if (re.search(r'\b(?:in front of|height of) (?:my |the )?tv stand\b', text)
                and re.search(r'\b(?:speakers?|sound ?bar|surrounds?)\b', text)
                and not re.search(r'\b(?:fit|clearance|blocks?|blocking|too tall|too high|too low|new tv stand|replace|wider|lower)\b', text)
                and not re.search(PAIN, text)):
            return None, 'audio_only', []
    product = re.search(PRODUCT[brand], text)
    if not product and brand == 'BELLEZE' and (brand, subreddit(url)) in TARGETS:
        # These terms need the community's furniture context to be unambiguous.
        sub = subreddit(url)
        if sub == 'ikea':
            product = re.search(r'\bbest[aå]\b', text)
        elif sub == 'mid_century':
            product = re.search(r'\bhutch(?:es)?\b', text)
        elif sub == 'fireplaces':
            product = re.search(r'\belectric fireplace\b', text)
    if scenes is None:
        scenes = scene_tags(brand, text)
    # Unqualified words such as "defrost" or "electric bill" need HVAC evidence.
    if not product and brand == 'BELLEZE':
        # A cabinet layout can be explicit even if no retail product name appears.
        if not scenes or not re.search(r'\b(cabinets?|shelving|shelves|media units?|tv|television|besta|bestå)\b', text):
            return None, 'no_product', []
    elif not product:
        specific = set(scenes).intersection({
            'garage cooling', 'garage heating', 'workshop cooling', 'basement humidity',
            'upstairs too hot', 'mobile home heating'})
        hvac = re.search(HVAC_SUBS, url, re.I) or re.search(r'\b(ac|a/c|heating|cooling|heater|thermostat)\b', text)
        if brand != 'DELLA' or not scenes or not (hvac or specific):
            return None, 'no_product', []
    rival, pain, intent = re.search(RIVALS[brand], text), re.search(PAIN, text), re.search(INTENT, text)
    request = re.search(BUY, text) or ('?' in text and re.search(QUESTION, text))
    reasons = [f'产品词 {product[0]}'] if product else [f'场景 {scenes[0]}']
    # A quote request can mention a failure of the old system.
    if brand == 'DELLA':
        selection = re.search(
            r'\b(?:quote\b.{0,60}\breasonable|needing\b.{0,36}\brecs|thinking about replacing|'
            r'gas backup or skip|any real world experience)\b', title or text)
        if not selection and 'warranty experience' in title:
            selection = re.search(r'\b(?:hoping to hear|before buying|which brand)\b', text)
        if not selection and re.search(r'\blow temp heat pumps?\b', title):
            selection = re.search(r'\banyone with real experience\b', text)
        if selection:
            if rival:
                return 'opportunity', '竞品', [f'提到 {rival[0]}', *reasons, '选型与报价咨询']
            return 'opportunity', '求推荐', [*reasons, '选型与报价咨询']
    if not pain and brand == 'DELLA':
        pain = re.search(r'\b(not heating|no heat|freezing up|iced up|short cycling|too hot|not cooling|uneven temperatures|'
                         r'not working|refreez(?:e|es|ing)|buzzing (?:sound|noise)|installed not what was requested|'
                         r'keeps? rattling|rattling noise|unusual noises?|no heating|installation nightmare|'
                         r'continues to run even when|won.t stop running|won.t turn off|won.t defrost|'
                         r'icing up|staying on past set point|blows? (?:distinctly )?cold air in heat(?:ing)?|'
                         r'erratic behavio[u]?r|is this (?:noise|sound) normal)\b', text)
    if not intent and brand == 'DELLA':
        intent = re.search(r'\b(advice on (?:size|sizing)|what capacity|what size|how many btus?)\b', text)
    if not intent:
        # The question must come from the post title, not suggested links in the snippet.
        intent = re.search(r'\b(?:advice on|advice for|what (?:dehumidifier |heat pump |air conditioner )?features are worth paying|'
                           r'how would you route|what type of media console)\b', title)
    if pain:
        reasons.append(f'问题词 {pain[0]}')
    if intent:
        reasons.append(f'意图词 {intent[0]}')
    elif request:
        reasons.append('询问购买渠道、尺寸或使用方案')
    if rival and (pain or intent or request):
        return 'opportunity', '竞品', [f'提到 {rival[0]}', *reasons]
    if pain:
        return 'opportunity', '痛点', reasons
    if intent or request:
        return 'opportunity', '求推荐', reasons
    return None, 'no_intent', []


def entry_text(entry, key):
    value = html.unescape(entry.findtext('{*}' + key, ''))
    return ' '.join(re.sub('<[^>]*>', ' ', value).lower().replace('-', ' ').split())


def entry_time(entry):
    """Google Alerts may put the Unix epoch in BOTH Atom date fields."""
    for field in ('published', 'updated'):
        value = entry.findtext('{*}' + field, '').strip()
        if not value:
            continue
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if stamp.tzinfo is None:
            raise ValueError('Missing timezone')
        if stamp != datetime(1970, 1, 1, tzinfo=timezone.utc):
            return stamp
    return None


def read_feed(xml, source, now, matches=None, candidates=None, fragments=None):
    """Yield kept leads and fill per-source counts."""
    brand = source.split('_')[0]
    community = FEED_PLAN.get(source, {}).get('community')
    stats = dict(raw=0, kept=0, dropped=0, outside=0, invalid=0, stale=0, unknownTime=0, rejected=0)
    if len(xml) > LIMIT or b'<!DOCTYPE' in xml.upper():
        raise ValueError('Invalid XML')
    root = ET.fromstring(xml.decode('utf-8-sig'))
    if root.tag != '{http://www.w3.org/2005/Atom}feed':
        raise ValueError('Invalid feed')
    if source in FEED_PLAN:
        title = ' '.join(root.findtext('{*}title', '').split())
        rule = FEED_PLAN[source]
        if rule.get('localTerms'):
            # During the in-place migration a cached Atom title can still carry
            # the old, narrower query. Never accept an arbitrary feed title.
            legacy = rule['query'] + 'comments/ ("' + '" OR "'.join(rule['localTerms']) + '")'
            if title.endswith(rule['query']):
                stats['scope'] = 'community'
            elif title.endswith(legacy):
                stats['scope'] = 'legacy'
            else:
                raise ValueError('Unexpected community feed')
            stats['offTopic'] = 0
        elif rule.get('marketOnly'):
            if title.endswith(rule['query']):
                stats['sceneQuery'] = 'current'
            elif rule.get('previousQuery') and title.endswith(rule['previousQuery']):
                stats['sceneQuery'] = 'previous'
            else:
                raise ValueError('Unexpected scene query')
        elif not title.endswith(rule['query']):
            raise ValueError('Feed query mismatch')
    leads = []
    for entry in root.findall('{*}entry'):
        stats['raw'] += 1
        link = entry.find('{*}link')
        try:
            url = canonical(link.get('href', '')) if link is not None else None
            seen = entry_time(entry)
        except ValueError:
            url = None
        if not url or (seen and seen > now + timedelta(minutes=5)):
            stats['invalid'] += 1
            stats['dropped'] += 1
            continue
        if seen and seen < now - timedelta(days=30):
            stats['stale'] += 1
            stats['dropped'] += 1
            continue
        if seen is None:
            stats['unknownTime'] += 1
        # A search constraint alone cannot guarantee that a returned URL is in scope.
        if community and subreddit(url) != community.lower():
            stats['outside'] += 1
            stats['dropped'] += 1
            continue
        # Include posts discarded by the topic filter. Never join a comment as its parent.
        if candidates is not None and '/comment/' not in url and subreddit(url):
            candidates.add((subreddit(url), lead_id(url)))
        title = entry_text(entry, 'title')
        snippet = ' '.join(dict.fromkeys(s for s in (entry_text(entry, 'content'), entry_text(entry, 'summary')) if s))
        text = (title + ' ' + snippet).strip()
        fragment = dict(title=title, snippet=snippet, url=url, undated=seen is None,
                        display=evidence.excerpt(entry),
                        revision=seen.astimezone(timezone.utc).isoformat(timespec='seconds') if seen else '',
                        lead=None, drop='rejected', explicit=False)
        if fragments is not None:
            fragments.append(fragment)
        if 'scope' in stats and not (TERMS[source].search(text) or re.search(PRODUCT[brand], text)
                                     or storage_signal(url, text)):
            stats['offTopic'] += 1
            fragment['drop'] = 'offTopic'
            stats['dropped'] += 1
            if matches is not None:
                matches.setdefault(source, {})[lead_id(url)] = 'off_topic'
            continue
        tags = scene_tags(brand, text)
        lane, kind, reasons = classify(brand, url, text, tags, title)
        if lane == 'respond':
            fragment['explicit'] = True
            if FEED_PLAN.get(source, {}).get('marketOnly'):
                lane, kind = None, 'brand_excluded'
        target = TARGETS.get((brand, subreddit(url)))
        # Compare valid permalinks BEFORE discarding irrelevant posts. A post
        # recovered from site search must never increment a direct RSS counter.
        if matches is not None and target and (community or TERMS[target].search(text) or lane):
            hits = matches.setdefault(target, {})
            key = lead_id(url)
            if lane or key not in hits:
                hits[key] = kind
        if not lane:
            stats['rejected'] += 1
            stats['dropped'] += 1
            continue
        stats['kept'] += 1
        leads.append(dict(id=lead_id(url), url=url, brand=brand, lane=lane, kind=kind, why=reasons, tags=tags,
                          source=source, first_seen=now.isoformat(timespec='seconds')))
        if seen is None:
            leads[-1]['unknownTime'] = True
        fragment['lead'] = leads[-1]
    return leads, stats


def scene_coverage(health):
    """Only count literal scene phrases in verified, successfully read Google queries."""
    result = {}
    for brand, groups in SCENES.items():
        words = {term.casefold() for group in groups.values() for term in group}
        found = set()
        for name, spec in FEED_PLAN.items():
            if not spec.get('community') and name.startswith(brand + '_') and health.get(name, {}).get('ok'):
                query = spec['previousQuery'] if health[name].get('sceneQuery') == 'previous' else spec['query']
                found.update(t.casefold() for t in re.findall(r'"([^"]+)"', query))
        result[brand] = dict(covered=len(words & found), total=len(words))
    return result


def read_sources(fetch, now):
    # Bound concurrent requests but merge in source order so deduplication stays stable.
    def read_one(name):
        try:
            matches, candidates, fragments = {}, set(), []
            leads, stats = read_feed(fetch(name), name, now, matches, candidates, fragments)
            return leads, stats, matches, candidates, fragments
        except Exception:
            # Errors may contain the private subscription URL.
            return None

    with ThreadPoolExecutor(max_workers=6) as pool:
        return zip(SOURCES, list(pool.map(read_one, SOURCES)))


def merge_snippets(batches, now):
    """Combine independent sources for one post/comment before final deduplication."""
    groups = {}
    totals = {b:dict(multiple=0, distinct=0, qualified=0, recovered=0, added=0) for b in PRODUCT}
    for source, batch in batches.items():
        if batch is None:
            continue
        brand = source.split('_')[0]
        for fragment in batch[4]:
            key = (brand, subreddit(fragment['url']), lead_id(fragment['url']))
            groups.setdefault(key, []).append((source, fragment))

    for (brand, sub, key), records in groups.items():
        sources = list(dict.fromkeys(s for s, _ in records))
        if len(sources) < 2 or not sub:
            continue
        metrics = totals[brand]
        metrics['multiple'] += 1
        snippets = list(dict.fromkeys(r['snippet'] for _, r in records if r['snippet']))
        if len(snippets) < 2:
            continue
        metrics['distinct'] += 1
        # Only independent original feeds may establish a brand mention.
        if any(r['explicit'] for _, r in records):
            continue
        title = next((r['title'] for _, r in records if r['title']), '')
        url = records[0][1]['url']
        text = ' … '.join([title, *snippets])
        tags = scene_tags(brand, text)
        lane, kind, why = classify(brand, url, text, tags, title)
        if lane != 'opportunity':
            continue
        metrics['qualified'] += 1
        existing = [r['lead'] for _, r in records if r['lead']]
        if existing:
            lead = existing[0]
            # A duplicate snippet cannot downgrade a stronger individual signal.
            rank = {'求推荐':1, '痛点':2, '竞品':3}
            if rank[kind] > rank[lead['kind']]:
                lead.update(kind=kind, why=why)
            lead['tags'] = list(dict.fromkeys(lead['tags'] + tags))
        else:
            # Reclassify one rejected entry only. Keep direct raw counts intact.
            source, fragment = records[-1]
            found, stats, matches, _, _ = batches[source]
            stats[fragment['drop']] -= 1
            stats['dropped'] -= 1
            stats['kept'] += 1
            lead = dict(id=key, url=url, brand=brand, lane=lane, kind=kind, why=why,
                        tags=tags, source=source, first_seen=now.isoformat(timespec='seconds'),
                        recovered=True)
            if fragment['undated']:
                lead['unknownTime'] = True
            found.append(lead)
            target = TARGETS.get((brand, sub))
            if target:
                matches.setdefault(target, {})[key] = kind
            metrics['recovered'] += 1
        lead['why'] = list(dict.fromkeys([*lead['why'], '多摘要合并']))
        lead['evidenceSources'] = sources
        lead['snippetCount'] = len(snippets)
    return totals


def stale_recommendation(row):
    if (row.get('source') == 'reviewed' or row.get('brand') != 'BELLEZE' or
            not row.get('title') or '/comment/' in row['url']):
        return False
    title = row['title'].lower().replace('-', ' ')
    if re.search(APPLIANCE, title):
        return True
    return row.get('kind') == '求推荐' and (showcase(title) or bool(re.search(NOISE, title)))


def post_texts(raw, now, stats):
    """Accept only dated public post IDs. Never follow links from a payload."""
    if not raw:
        stats['state'] = 'missing'
        return {}
    try:
        rows = json.loads(raw)
        if not isinstance(rows, list) or len(rows) > 500:
            raise ValueError
    except (ValueError, TypeError, RecursionError):
        stats['state'] = 'invalid'
        return {}
    records = {}
    for row in rows:
        try:
            if not isinstance(row, dict) or set(row) != {'id','sub','date','title','text','format'}:
                raise ValueError
            if not all(isinstance(v, str) for v in row.values()):
                raise ValueError
            # Use the published UTC timestamp, never a batch observation date.
            if re.fullmatch(r'\d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC', row['date']):
                row['date'] = datetime.strptime(row['date'], '%Y-%m-%d %H:%M UTC').date().isoformat()
            if not (re.fullmatch('[a-z0-9]{3,12}', row['id']) and
                    re.fullmatch('[a-zA-Z0-9_]{2,32}', row['sub']) and
                    re.fullmatch(r'\d{4}-\d{2}-\d{2}', row['date']) and
                    row['format'] in ('body','excerpt') and len(row['title']) <= 350 and
                    20 <= len(row['text'].strip()) <= 40000 and
                    row['text'].strip().lower() != row['title'].strip().lower()):
                raise ValueError
            age = (now.date() - datetime.fromisoformat(row['date']).date()).days
            if age < 0:
                raise ValueError
            if age >= MARKET_DAYS:
                stats['expired'] += 1
                continue
        except (TypeError, ValueError):
            stats['invalid'] += 1
            continue
        key = 'post:' + row['id']
        if key not in records or records[key]['format'] == 'excerpt':
            records[key] = row
    if stats['invalid']:
        stats['state'] = 'partial' if records else 'invalid'
    return records


def post_topics(brand, text):
    # Labels are selected from a fixed vocabulary, never excerpts.
    topics = {
        'DELLA': {
            '制热异常': r'not heating|no heat|blows? cold|cold air.*heat',
            '漏水与排水': r'\b(?:leaks?|leaking|condensate|drain(?:age)? (?:line|issue|problem))\b',
            '排水需求': r'\b(?:drain it|self evaporating)\b',
            '移动空调': r'\bportable (?:ac|aircon|air conditioner)\b',
            '结冰与除霜': r'\b(?:froze|frozen|freeze|refreez\w*|freezing up|icing up|ice[ds]? up|defrost\w*)\b',
            '温控异常': r'staying on past set point',
            '报价与替换': r'\b(?:quote|replacing|replacement)\b',
            '保修体验': r'\bwarranty\b',
            '采暖成本': r'\b(?:heating oil|oil furnace|heating cost[s]?|electricity costs?|electric bills?)\b',
            '噪声与振动': r'noise|noisy|vibrat|humm?ing|buzzing|rattling',
            '容量选择': r'siz(?:e|ing)|\bbtu\b|\bsq ?ft\b',
            '安装与维护': r'install|lineset|line set|motor|disconnect|mounting|disassembly',
        },
        'BELLEZE': {
            '壁炉与影音墙': r'fireplace|tv wall|media wall',
            '电视柜选型': r'tv stand|media console|entertainment (?:stand|center)',
            '收纳尺寸': r'\b(?:clearance|shelf depth|fits?|fitting|width|depth)\b',
            '材质与耐用性': r'honeycomb|wood|particle ?board|veneer|sagging',
            '送货与安装服务': r'\b(?:white glove delivery|assembly included|backordered)\b',
        },
    }
    labels = [label for label, expr in topics[brand].items() if re.search(expr, text)]
    competitor = re.search(RIVALS[brand], text)
    if competitor:
        labels.append('竞品 ' + competitor[0].upper())
    return list(dict.fromkeys(labels + scene_tags(brand, text)))


def analyze_posts(now, brand, raw, candidates, leads, known, previous_ids, supplement=None, matches=None):
    """Join authorized text while keeping RSS and brand receipts independent."""
    stats = dict(state='ok', candidates=len(candidates), matched=0, matchedExcerpts=0,
                 body=0, excerpt=0, expired=0, invalid=0, qualified=0, added=0,
                 existing=0, beyondTitle=0, excluded=0)
    records = post_texts(raw, now, stats)
    delta = dict(state='ok', expired=0, invalid=0)
    extra = post_texts(supplement, now, delta)
    delta.update(body=0, excerpt=0, duplicate=0, added=0)
    incoming = set()
    for key, row in extra.items():
        previous = records.get(key)
        if previous and (previous['sub'].lower() != row['sub'].lower()
                         or previous['format'] == 'body' or row['format'] != 'body'):
            delta['duplicate'] += 1
            continue
        records[key] = row
        incoming.add(key)
        delta[row['format']] += 1
    stats['supplement'] = delta
    stats['latestPost'] = max((r['date'] for r in records.values()), default=None)
    if records:
        stats['state'] = 'partial' if any(s['state'] in ('partial', 'invalid') for s in (delta,stats)) else 'ok'
    for key, row in records.items():
        form = row['format']
        stats[form] += 1
        if (row['sub'].lower(), key) in candidates:
            stats['matched' if form == 'body' else 'matchedExcerpts'] += 1
        url = 'https://www.reddit.com/r/' + row['sub'] + '/comments/' + row['id'] + '/'
        if matches is not None:
            matches[evidence.identity(brand,url)] = form
        title, body = (re.sub(r'\s+', ' ', row[k].lower().replace('-', ' ')).strip() for k in ('title','text'))
        text = title + ' ' + body
        # Only the existing alerts path and confirmed history can supply brand mentions.
        if (key in known or re.search(r'\b(?:belleze|della(?:home)?)\b', text) or
                re.search(r'\b(?:sale|sponsored|affiliate links?|my picks|i curated|i did the digging)\b', title)):
            stats['excluded'] += 1
            continue
        lane, kind, _ = classify(brand, url, text, title=title)
        if lane != 'opportunity':
            stats['excluded'] += 1
            continue
        stats['qualified'] += 1
        beyond = classify(brand, url, title)[0] is None
        stats['beyondTitle'] += int(beyond)
        if key in leads:
            stats['existing'] += 1
            continue
        # Emit only fixed labels and configured scenes, never private text.
        why = ['授权正文分析' if form == 'body' else '授权片段分析']
        if key in incoming:
            why.append('VOC 补充批次')
            delta['added'] += int(key not in previous_ids)
        if beyond:
            why.append('仅标题未命中')
        leads[key] = dict(id=key, url=url, brand=brand, lane='opportunity', kind=kind,
                          why=why, tags=post_topics(brand, text), source='post_text',
                          first_seen=row['date']+'T00:00:00+00:00')
        stats['added' if key not in previous_ids else 'existing'] += 1
    return stats


def build(now, history, previous, fetch, reviewed=(), texts=None, supplements=None, receiver=None):
    stamp = now.isoformat(timespec='seconds')
    known = {lead_id(row['url']) for row in history}
    cutoff = (now - timedelta(days=MARKET_DAYS)).isoformat()
    leads = {}
    previous_ids = set()
    for row in previous.get('leads', []):
        if row.get('id')=='comment:video' and row['url'].endswith('/comment/video/'):
            parent=canonical(row['url'])
            if not parent or lead_id(parent) in known or lead_id(parent) in leads:
                continue
            row=dict(row,url=parent,id=lead_id(parent))
        if row.get('source') == 'post_text':
            # Rebuild from the current export so that withdrawn records expire.
            previous_ids.add(row['id'])
            continue
        if row['lane'] == 'opportunity':
            if row['first_seen'] < cutoff or stale_recommendation(row):
                continue
            if (row.get('source') == 'BELLEZE_STORE' and row.get('title')
                    and shelf_showcase(row['url'],row['title'])
                    and re.search(r'\b(my (?:\w+ )?(?:book ?)?shelf|paperback set|encyclop(?:a)?edia|bookshelf \d+ of \d+)\b',row['title'],re.I)):
                continue
        leads[row['id']] = row
    for entry in reviewed:
        url = canonical(entry['url'])
        if url and lead_id(url) not in leads and entry['date'] >= cutoff[:10]:
            leads[lead_id(url)] = dict(id=lead_id(url), url=url, brand=entry.get('brand', 'BELLEZE'), lane='opportunity',
                                       kind={'竞品讨论':'竞品', '痛点':'痛点'}.get(entry['kind'], '求推荐'),
                                       why=entry.get('why') or ['人工核实'],
                                       source='reviewed', first_seen=entry['date'] + 'T00:00:00+00:00',
                                       title=entry['title'], tags=entry.get('tags', []))
    health = {}
    direct, site = {}, {}
    candidates = {brand:set() for brand in PRODUCT}
    batches = dict(read_sources(fetch, now))
    merged = merge_snippets(batches, now)
    for source, batch in batches.items():
        old = previous.get('health', {}).get(source, {})
        # Field names match what the dashboard's source panel reads.
        record = dict(checked=stamp, ok=False, success=old.get('success'), discovery=old.get('discovery'),
                      fails=old.get('fails', 0) + 1, last_raw=old.get('last_raw'), since=old.get('since', stamp),
                      raw=0, kept=0, dropped=0, added=0, newMarket=0, duplicate=0, unrelated=0, stale=0, invalid=0)
        if source in FEED_PLAN:
            record['label'] = FEED_PLAN[source]['label']
            if FEED_PLAN[source].get('marketOnly'):
                record['marketOnly'] = True
            if FEED_PLAN[source].get('community'):
                record['community'] = FEED_PLAN[source]['community']
        health[source] = record
        if batch is None:
            continue
        found, stats, matches, indexed, _ = batch
        candidates[source.split('_')[0]].update(indexed)
        for target, hits in matches.items():
            bucket = (direct if target == source else site).setdefault(target, {})
            for key, kind in hits.items():
                if key not in bucket or kind in QUALIFIED:
                    bucket[key] = kind
        record.update(stats, ok=True, success=stamp, fails=0,
                      unrelated=stats['rejected'] + stats.get('offTopic', 0) + stats['outside'])
        if stats['raw']:
            record['last_raw'] = stamp
        for lead in found:
            current = leads.get(lead['id'])
            if current and current['brand'] == lead['brand'] and current['lane'] == lead['lane']:
                if (current['lane']=='opportunity' and current.get('source')==source
                        and record.get('marketOnly') and current['kind']=='求推荐' and lead['kind']=='痛点'):
                    current.update(kind=lead['kind'], why=lead['why'])
                if lead.get('evidenceSources') and current['lane']=='opportunity' and current.get('source')!='reviewed':
                    current['evidenceSources'] = lead['evidenceSources']
                    current['snippetCount'] = lead['snippetCount']
                    if current['kind']=='求推荐' and lead['kind'] in ('竞品','痛点'):
                        current['kind'] = lead['kind']
                        current['why'] = lead['why']
                    current['why'] = list(dict.fromkeys([*current.get('why', []), '多摘要合并']))
                combined = list(dict.fromkeys(current.get('tags', []) + lead['tags']))
                lead['tags'] = combined
                if combined:
                    current['tags'] = combined
            if lead['id'] in known or (current and (current['lane'] == 'respond' or lead['lane'] != 'respond')):
                record['duplicate'] += 1
                continue
            if lead['lane'] == 'opportunity' and lead['id'] in previous_ids:
                record['duplicate'] += 1
            else:
                record['added' if lead['lane'] == 'respond' else 'newMarket'] += 1
                if lead.get('recovered'):
                    merged[lead['brand']]['added'] += 1
                record['discovery'] = stamp
            leads[lead['id']] = dict(lead, title=leads.get(lead['id'], {}).get('title'))
    for target in TARGETS.values():
        # Same post in several site searches, or later in the direct feed,
        # counts once. Keep only public Reddit IDs and fixed reason codes.
        extra = {key: kind for key, kind in site.get(target, {}).items()
                 if key not in direct.get(target, {})}
        health[target]['siteOnly'] = len(extra)
        health[target]['siteKept'] = sum(kind in QUALIFIED for kind in extra.values())
        health[target]['siteMatches'] = extra
    authorized = {}
    analysis = {brand:analyze_posts(now, brand, (texts or {}).get(brand), candidates[brand],
                                    leads, known, previous_ids, (supplements or {}).get(brand), authorized) for brand in PRODUCT}
    ordered = sorted(leads.values(), key=lambda row: row['first_seen'])
    # Per-day counts for the last 28 days, as the source panel shows them.
    days = {d: v for d, v in previous.get('days', {}).items() if d >= (now - timedelta(days=27)).date().isoformat()}
    today = days.setdefault(stamp[:10], {})
    for source, h in health.items():
        c = today.setdefault(source, dict(runs=0, success=0, raw=0, added=0, newMarket=0))
        c['runs'] += 1
        if h['ok']:
            c['success'] += 1
            for k in ('raw', 'added', 'newMarket'):
                c[k] += h[k]
    # Market volume must not evict an older confirmed mention.
    market = [row for row in ordered if row['lane'] == 'opportunity']
    expired = {row['id'] for row in market[:-3000]}
    retained = [row for row in ordered if row['id'] not in expired]
    snapshot = dict(version=2, checked=stamp, leads=retained, health=health, days=days,
                scene_coverage=scene_coverage(health), postAnalysis=analysis, snippetMerge=merged,
                automation=previous.get('automation', []))
    if receiver:
        indexed = [dict(brand=b,url=canonical(r['url'])) for r in history
                   for b in PRODUCT if b in r.get('brand','') and canonical(r['url'])]
        snapshot['evidence'] = evidence.collect(now, batches, [*retained,*indexed], authorized,
                                                previous.get('evidence',{}),receiver)
    return snapshot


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
    public_rows = [r for r in snapshot['leads'] if r.get('source') != 'post_text']
    known = {parent(row): row['title'] for row in public_rows if row.get('title')}
    for row in reversed(public_rows):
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


def due(now, previous, env):
    event = env.get('GITHUB_EVENT_NAME')
    runs = previous.get('automation', [])
    if event == 'repository_dispatch':
        timer = env.get('TIMER_RUN', '')
        start = datetime.fromisoformat(env['TIMER_START'].replace('Z', '+00:00'))
        if not timer.isdigit() or now - start < timedelta(minutes=30):
            raise ValueError('Invalid timer receipt')
        if any(r.get('timer') == timer for r in runs):
            return False
    if event not in ('schedule', 'repository_dispatch') or not runs:
        return True
    # Cron is a fallback. Do not race a normal tick or re-read immediately
    # after a recovery. Allow for a small variation in runner startup time.
    age = now - datetime.fromisoformat(runs[0]['checked'])
    return age >= timedelta(minutes=45 if event == 'schedule' else 28)


def record_trigger(snapshot, env):
    event = env.get('GITHUB_EVENT_NAME', 'manual')
    snapshot['trigger'] = event
    if event in ('schedule', 'repository_dispatch'):
        run = dict(run=env['GITHUB_RUN_ID'], event=event, checked=snapshot['checked'],
                   read=sum(h['ok'] for h in snapshot['health'].values()), total=len(snapshot['health']))
        if event == 'repository_dispatch':
            run.update(timer=env['TIMER_RUN'], wait_started=env['TIMER_START'])
        snapshot['automation'] = [run, *snapshot['automation']][:12]


if __name__ == '__main__':
    prior = Path('previous.json')
    previous = json.loads(prior.read_text(encoding='utf-8')) if prior.exists() else {}
    if previous.get('version') != 2:
        previous = {}
    history = json.loads(Path('monitor/history.json').read_text(encoding='utf-8'))
    reviewed = json.loads((HERE / 'reviewed.json').read_text(encoding='utf-8'))
    now = datetime.now(timezone.utc)
    if not due(now, previous, os.environ):
        print('No collection due. Keeping the existing snapshot.')
        raise SystemExit(0)
    texts = {brand: os.environ.pop(brand + '_POST_TEXTS', '') for brand in PRODUCT}
    supplements = {brand: os.environ.pop(brand + '_VOC_DELTA', '') for brand in PRODUCT}
    public_key = HERE / 'receiver.spki'
    receiver = public_key.read_text(encoding='ascii').strip() if public_key.is_file() else None
    snapshot = build(now, history, previous, download, reviewed, texts, supplements, receiver)
    resolve_titles(snapshot, budget=8)
    record_trigger(snapshot, os.environ)
    print('Post analysis:', snapshot['postAnalysis'])
    Path('feed.json').write_text(json.dumps(snapshot, ensure_ascii=False) + '\n', encoding='utf-8')
    print('Sources:', {k: (v['ok'], v['raw'], v['kept']) for k, v in snapshot['health'].items()})
