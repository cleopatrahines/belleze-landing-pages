from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import unittest
from refresh import build, canonical, resolve_titles, FEED_PLAN, SOURCES, query_terms, cloud_snapshot, reviewed_leads


def feed(term, link='https://reddit.com/r/help/comments/abc/sample/def/'):
    return f'<feed xmlns="http://www.w3.org/2005/Atom"><entry><link href="{link}"/><title>{term}</title></entry></feed>'.encode()


class TestSnapshot(unittest.TestCase):
    def test_clock_identity_dedupe_and_backup(self):
        now = datetime.now(timezone.utc)
        def source(k):
            query = FEED_PLAN.get(k,{}).get('query','brand')
            return f'<feed xmlns="http://www.w3.org/2005/Atom"><title>Google Alert - {query}</title></feed>'.encode()
        tick = dict(GITHUB_EVENT_NAME='repository_dispatch', GITHUB_RUN_ID='123',
                    GITHUB_ACTOR='github-actions[bot]', TIMER_EVENT='reddit-monitor-tick',
                    TIMER_RUN='122', TIMER_START=(now-timedelta(minutes=30)).isoformat())
        cron = dict(GITHUB_EVENT_NAME='schedule', GITHUB_RUN_ID='124')
        first = cloud_snapshot(now, [], {}, source, tick)
        self.assertEqual(first['automation'][0]['timer'],'122')
        self.assertEqual(first['automation'][0]['read'],20)
        self.assertIsNone(first['scheduled'])
        self.assertIsNone(cloud_snapshot(now, [], first, source, dict(tick,GITHUB_RUN_ID='125')))
        self.assertIsNone(cloud_snapshot(now+timedelta(minutes=31), [], first, source, cron))
        fallback = cloud_snapshot(now+timedelta(minutes=36), [], first, source, cron)
        self.assertEqual(fallback['scheduled'],fallback['checked'])
        self.assertEqual(len(fallback['automation']),2)
        manual = cloud_snapshot(now+timedelta(minutes=37), [], fallback, source, dict(tick,GITHUB_EVENT_NAME='workflow_dispatch'))
        self.assertEqual(manual['automation'],fallback['automation'])
        self.assertEqual(manual['scheduled'],fallback['scheduled'])
        for invalid in [dict(GITHUB_ACTOR='other'),dict(TIMER_EVENT='fake'),dict(TIMER_RUN=''),
                        dict(TIMER_START=now.isoformat())]:
            with self.assertRaises(ValueError):
                cloud_snapshot(now, [], {}, source, dict(tick, **invalid))

    def test_extended_alert_vocabulary_matches_query_titles(self):
        rules = {
            'BELLEZE': 'site:reddit.com ("BELLEZE" OR "belleze.com")',
            'BELLEZE_MARKET': 'site:reddit.com ("TV stand" OR "fireplace TV stand" OR "entertainment center" OR "buffet cabinet" OR sideboard OR "entryway cabinet" OR "modular cabinets" OR "bookcase with doors" OR Mopio OR "Nathan James" OR Povison)',
            **{k:v['query'] for k,v in FEED_PLAN.items()}
        }
        self.assertEqual(len(rules),18)
        self.assertEqual(len(SOURCES),20)
        def xml(q):
            return f'<feed xmlns="http://www.w3.org/2005/Atom"><title>Google Alert - {q}</title></feed>'.encode()
        data = build(datetime.now(timezone.utc), [], {}, lambda s:xml(rules[s]),list(rules))
        self.assertEqual(data['vocabulary']['standard'],{'covered':40,'total':40})
        self.assertEqual(data['vocabulary']['aliases'],{'covered':64,'total':64})
        self.assertNotIn('furniture',query_terms(rules['BELLEZE_STYLE']))
        broken = build(datetime.now(timezone.utc),[],data,lambda s:xml(rules['BELLEZE'] if s=='BELLEZE_STYLE' else rules[s]),list(rules))
        self.assertFalse(broken['health']['BELLEZE_STYLE']['ok'])
        self.assertLess(broken['vocabulary']['standard']['covered'],40)
        self.assertTrue(broken['health']['BELLEZE_SIDE']['ok'])

    def test_new_leads_never_inflate_brand_totals(self):
        now = datetime.now(timezone.utc)
        for name in ('Walker Edison','Sauder','Ameriwood Home','VASAGLE'):
            r=build(now,[],{},lambda _:feed(name+' bookcase review'))
            self.assertFalse(r['rows'])
            self.assertEqual(r['market'][0]['kind'],'竞品讨论')
            self.assertIn(name,r['market'][0]['tags'])
        for term in ('best modular entertainment center','affordable built in cabinets alternative',
                     'fireplace TV stand recommendations','sideboard for long wall','IKEA Besta alternatives'):
            r=build(now,[],{},lambda _:feed(term))
            self.assertFalse(r['rows'])
            self.assertEqual(r['market'][0]['kind'],'市场需求')
        for code in ('014-HG-42011','B0CP94TFT5'):
            r=build(now,[],{},lambda _:feed('Amazon '+code))
            self.assertFalse(r['rows'])
            self.assertEqual(r['market'][0]['kind'],'型号待核实')
        r=build(now,[],{},lambda _:feed('Belleze projects','https://reddit.com/r/BangaloreRealEstates/comments/abc/'))
        self.assertFalse(r['rows'])
        self.assertFalse(build(now,[],{},lambda _:feed('Sauder business school'))['market'])

    def test_reviewed_leads_are_dated_unique_and_separate(self):
        now=datetime(2026,12,18,9,tzinfo=timezone.utc)
        seed=reviewed_leads()
        first=build(now,[],{},lambda _:feed('nothing'),backfill=seed)
        self.assertFalse(first['rows'])
        self.assertEqual(len(first['market']),len(seed))
        self.assertEqual(len({r['url'] for r in seed}),len(seed))
        self.assertEqual(sum(r['kind']=='竞品讨论' for r in first['market']),6)
        next_run=build(now,[],first,lambda _:feed('BELLEZE furniture',seed[0]['url']),backfill=seed)
        self.assertEqual(len(next_run['rows']),1)
        self.assertEqual(len(next_run['market']),len(seed)-1)
        self.assertFalse(build(now+timedelta(days=366),[],first,lambda _:feed('nothing'),backfill=seed)['market'])

    def test_noise_from_navigation_and_built_in_accessories(self):
        now = datetime.now(timezone.utc)
        for sample in ['Is it MCM? Iconic mid-century modern furniture pieces. Clear search. Search Reddit',
                       'TV room cabinet with built-in ambient light', 'MCM house has built-ins and a built-in planter']:
            self.assertFalse(build(now, [], {}, lambda _:feed(sample))['market'])
        data = build(now, [], {}, lambda _:feed('Built-in shelving for a media wall'))
        self.assertIn('Built-ins',data['market'][0]['tags'])

    def test_multi_source_duplicates_preserve_brand_and_market_boundaries(self):
        now = datetime.now(timezone.utc)
        def load(key):
            title=FEED_PLAN[key]['query']
            return feed('looking for a fluted credenza for my TV').replace(b'<entry>',f'<title>Google Alert - {title}</title><entry>'.encode())
        data=build(now,[],{},load,['BELLEZE_SHAPE','BELLEZE_SIDE'])
        self.assertEqual(len(data['market']),1)
        self.assertEqual(data['health']['BELLEZE_SIDE']['duplicate'],1)
        self.assertEqual(data['rows'],[])
        self.assertIn('Fluted',data['market'][0]['tags'])
        self.assertNotIn('Google Alert -',str(data))

    def test_series_and_product_or_question_must_cooccur(self):
        now = datetime.now(timezone.utc)
        for title,label in [('Which TV stand would you choose for our living room?', 'TV Stand'),
                            ('Looking for a credenza', 'Sideboard'),
                            ('Jagger wood door fireplace TV stand', 'Jagger')]:
            result=build(now, [], {}, lambda _:feed(title))
            self.assertFalse(result['rows'])
            self.assertIn(label,result['market'][0]['tags'])
        self.assertFalse(build(now,[],{},lambda _:feed('Fireplace remote recommendations'))['market'])

    def test_canonical_tags_and_context(self):
        now = datetime.now(timezone.utc)
        old = build(now, [], {}, lambda _:feed('Reeded furniture'))
        self.assertEqual(old['market'][0]['tags'], ['Fluted'])
        new = build(now, [], old, lambda _:feed('no relevant text'))
        self.assertEqual(old['market'],new['market'])
        title = 'Looking for a fluted credenza that could work as a media console.'
        snapshot = build(now, [], {}, lambda _: feed(title))
        self.assertEqual(set(snapshot['market'][0]['tags']), {'Fluted','TV Stand','Sideboard','选购'})
        self.assertFalse(snapshot['rows'])
        for text in ('modern curved monitor', 'MCM dress', 'built-in refrigerator', 'AC wall unit',
                     'breakfast buffet', 'rabbit hutch', 'Mick Jagger', 'fireplace remote'):
            self.assertFalse(build(now, [], {}, lambda _: feed(text))['market'], text)
        for text,label in [('reeded credenza','Fluted'),('MCM book shelf','Mid-Century Modern'),
                           ('Built-in storage cabinets','Built-ins'),('TV console with fireplace','Fireplace TV Stand')]:
            result = build(now, [], {}, lambda _:feed(text))
            self.assertIn(label,result['market'][0]['tags'])

    def test_specific_product_intent_and_noise(self):
        now = datetime.now(timezone.utc)
        for raw in ('DIY noise warranty installation', 'heat pump pool heater', 'heat pump water heater'):
            out = build(now, [], {}, lambda _: feed(raw))
            self.assertEqual(out['rows'] + out['market'], [])
        sample = build(now, [], {}, lambda _: feed('DELLA DIY 18,000 BTU mini-split for my garage'))
        for term in ('DIY mini split','18000 BTU mini split','mini split for garage'):
            self.assertIn(term,sample['rows'][0]['tags'])
        market = build(now, [], {}, lambda _:feed('modular media console'))
        self.assertNotIn('BELLEZE cabinet',market['market'][0]['tags'])
        self.assertIn('TV Stand',market['market'][0]['tags'])
        cabinet = build(now, [], {}, lambda _:feed('Is BELLEZE furniture good?'))
        self.assertIn('belleze furniture',cabinet['rows'][0]['tags'])
        self.assertIn('选购',cabinet['rows'][0]['signals'])

    def test_non_furniture_sideboards_and_mounts(self):
        now = datetime.now(timezone.utc)
        for title, sub in [('Boros sideboard', 'Pauper'),('Deck tech and sideboard guide','cards'),
                           ('Universal table top TV stand', 'review')]:
            result = build(now, [], {}, lambda _: feed(title,f'https://reddit.com/r/{sub}/comments/xyz/'))
            self.assertFalse(result['market'])
            self.assertEqual(result['health']['BELLEZE']['unrelated'], 1)
        keep = build(now, [], {}, lambda _: feed('Which TV stand for my living room?'))
        self.assertEqual(keep['market'][0]['kind'], '市场需求')
        self.assertIn('TV Stand', keep['market'][0]['tags'])

    def test_market_promotion_retention_and_no_private_content(self):
        now = datetime.now(timezone.utc)
        first = build(now, [], {}, lambda _: feed('entryway cabinet private test'))
        self.assertEqual(len(first['market']), 1)
        self.assertNotIn('private test', str(first))
        self.assertEqual(first['rows'], [])
        second = build(now + timedelta(hours=1), [], first, lambda _:feed('BELLEZE entryway cabinet'))
        self.assertEqual(second['market'], [])
        self.assertEqual(second['health']['BELLEZE']['added'], 1)
        self.assertEqual(second['rows'][0]['tags'], ['Storage Cabinet'])
        third = build(now + timedelta(days=29), [], second, lambda _: b'<broken>')
        self.assertEqual(third['rows'],second['rows'])
        self.assertEqual(len(third['days']),1)

    def test_invalid_date_isolated_and_market_links_deduplicated(self):
        raw = feed('heat pump warranty review').replace(b'<entry>',b'<entry><published>unknown</published>').replace(
            b'</feed>', b'<entry><title>mini split DIY</title><link href="https://reddit.com/r/DIY/comments/k9/"/></entry></feed>')
        data = build(datetime.now(timezone.utc),[],{},lambda _:raw,['DELLA','DELLA_MARKET'])
        self.assertEqual(len(data['market']),1)
        self.assertEqual(data['health']['DELLA']['invalid'],1)
        self.assertEqual(data['health']['DELLA_MARKET']['duplicate'],1)
        self.assertEqual(data['health']['DELLA_MARKET']['newMarket'],0)

    def test_cabinet_labels_do_not_publish_excerpts_or_count_competitor_only_discussions(self):
        now = datetime.now(timezone.utc)
        terms = 'Jagger modular fireplace TV wall units vs nathanjames.com private-text'
        self.assertEqual(build(now, [], {}, lambda _: feed(terms))['rows'], [])
        first = build(now, [], {}, lambda _: feed('Belleze ' + terms))
        self.assertEqual(len(first['rows']), 1)
        tags = first['rows'][0]['tags']
        self.assertIn('Jagger', tags)
        self.assertIn('Fireplace TV Stand', tags)
        self.assertIn('Nathan James', tags)
        self.assertNotIn('private-text', str(first))
        later = build(now + timedelta(days=1), [], first, lambda _: feed('Belleze vs Mopio'))
        self.assertIn('Mopio', later['rows'][0]['tags'])
        self.assertEqual(later['rows'][0]['discovered'], first['rows'][0]['discovered'])

    def test_unmatched_reply_in_known_thread_is_context_only(self):
        now = datetime.now(timezone.utc)
        history = [{'url':'https://www.reddit.com/r/help/comments/abc/','brand':'DELLA'}]
        incoming = lambda _: feed('not a brand or public text')
        result = build(now, history, {}, incoming)
        self.assertEqual(result['rows'], [])
        self.assertEqual(len(result['context']), 1)
        self.assertNotIn('public text', str(result))
        self.assertEqual(build(now, [], {}, incoming)['context'], [])
        self.assertEqual(build(now+timedelta(days=366),history,result,lambda _:feed('none','https://reddit.com/r/help/comments/xyz/'))['context'], [])

    def test_title_for_entire_thread(self):
        root = 'https://www.reddit.com/r/DIY/comments/abc/'
        snapshot = {'rows': [{'url': root}, {'url': root+'comment/xyz/'}]}
        calls = []
        def lookup(url):
            calls.append(url)
            return 'Original title'
        resolve_titles(snapshot, [], lookup)
        self.assertEqual(calls, [root])
        self.assertEqual([r['title'] for r in snapshot['rows']], ['Original title']*2)
        resolve_titles(snapshot, [], lookup)
        self.assertEqual(calls, [root])

    def test_links_only_and_no_refresh_of_discovery_time(self):
        now = datetime.now(timezone.utc)
        payload = feed('DELLA mini split warranty private-text')
        data = build(now, [], {}, lambda _: payload)
        self.assertEqual(len(data['rows']), 1)
        self.assertNotIn('private-text', str(data))
        self.assertEqual(data['rows'][0]['url'], 'https://www.reddit.com/r/help/comments/abc/comment/def/')
        later = build(now + timedelta(days=2), [], data, lambda _: payload)
        self.assertEqual(later['rows'], data['rows'])
        self.assertEqual(build(now + timedelta(days=91), [], data, lambda _: feed('no brand'))['rows'], data['rows'])
        empty = build(now + timedelta(days=366), [], data, lambda _: feed('no brand'))
        self.assertFalse(empty['rows'])

    def test_history_and_public_boundary(self):
        history = json.loads(Path('monitor/history.json').read_text(encoding='utf-8'))
        self.assertEqual(len({canonical(item['url']) for item in history}), len(history))
        self.assertTrue(all(canonical(row['url']) == row['url'] for row in history))
        self.assertIsNone(canonical('https://reddit.com.invalid/r/test/comments/a/'))
        data = build(datetime.now(timezone.utc), history, {}, lambda _: feed(
            'DELLA heat pump', history[0]['url']))
        self.assertEqual(data['rows'], [])
        broken = build(datetime.now(timezone.utc), [], {}, lambda _: b'<html/>')
        self.assertFalse(any(row['ok'] for row in broken['health'].values()))

    def test_only_belleze_brand_mentions_outlive_the_annual_window(self):
        now=datetime(2026,12,18,tzinfo=timezone.utc)
        payload={'DELLA':feed('DELLA mini split'), 'BELLEZE':feed('BELLEZE TV stand','https://reddit.com/r/DIY/comments/b12/')}
        first=build(now,[],{},payload.get)
        later=build(now+timedelta(days=400),[],first,lambda _:feed('no furniture'))
        self.assertEqual([row['brand'] for row in later['rows']],['BELLEZE'])
        self.assertEqual(build(now+timedelta(days=401),later['rows'],later,lambda _:feed('nothing'))['rows'],[])
        self.assertIsNone(canonical('https://www.reddit.com.invalid/comments/zm8zcs/'))

    def test_partial_outage_schedule_and_distinct_market(self):
        now = datetime.now(timezone.utc)
        previous = build(now, [], {}, lambda _:feed('BELLEZE cabinet'), trigger='schedule')
        def load(name):
            if name == 'BELLEZE':
                raise ValueError('private-subscription')
            if name == 'DELLA':
                return feed('Della Serena', 'https://reddit.com/r/home/comments/bb/')
            return feed('Mopio modular sideboard', 'https://reddit.com/r/home/comments/cc/')
        later = build(now+timedelta(hours=1), [], previous, load,
                      ['DELLA','BELLEZE','BELLEZE_MARKET'], 'workflow_dispatch')
        self.assertEqual(len(later['rows']), 2)
        self.assertEqual(later['market'][0]['kind'], '竞品讨论')
        self.assertFalse(later['health']['BELLEZE']['ok'])
        self.assertEqual(later['health']['BELLEZE']['success'], previous['checked'])
        self.assertEqual(later['health']['DELLA']['added'], 1)
        self.assertEqual(later['scheduled'], previous['checked'])
        self.assertNotIn('private-subscription', str(later))
        again = build(now+timedelta(hours=2), [], later, load)
        self.assertEqual(sum(day['DELLA']['runs'] for day in later['days'].values()), 2)
        self.assertEqual(sum(day['DELLA']['runs'] for day in again['days'].values()), 3)
        self.assertEqual(again['health']['DELLA']['duplicate'], 1)
        self.assertEqual(again['health']['DELLA']['added'], 0)

    def test_belleze_and_nonbrand(self):
        data = build(datetime.now(timezone.utc), [], {}, lambda _: feed('BELLEZE sideboard assembly'))
        self.assertEqual(data['rows'][0]['brand'], 'BELLEZE')
        self.assertEqual(data['rows'][0]['topic'], '安装与工具')
        data = build(datetime.now(timezone.utc), [], {}, lambda _: feed('via della strada'))
        self.assertFalse(data['rows'])


if __name__ == '__main__':
    unittest.main()
