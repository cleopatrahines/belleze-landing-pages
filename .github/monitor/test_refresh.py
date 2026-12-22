import json
import re
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import refresh  # noqa: E402

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)


def feed(entries, title='Google Alert - test'):
    items = ''.join(
        f'<entry><title>{t}</title><link href="https://www.google.com/url?url={u}"/>'
        f'<published>2026-12-20T10:00:00Z</published><content>{c}</content></entry>'
        for t, u, c in entries)
    return f'<feed xmlns="http://www.w3.org/2005/Atom"><title>{title}</title>{items}</feed>'.encode()


class Classify(unittest.TestCase):
    def check(self, brand, title, url='https://www.reddit.com/r/test/comments/abc/'):
        return refresh.classify(brand, url, title.lower())

    def test_brand_mentions_go_to_respond(self):
        self.assertEqual(self.check('DELLA', 'Della 12k mini split will not cool')[0], 'respond')
        self.assertEqual(self.check('BELLEZE', 'Belleze sideboard arrived broken')[0], 'respond')

    def test_della_needs_hvac_context(self):
        self.assertIsNone(self.check('DELLA', 'Della Street recipes')[0])

    def test_reasons_name_the_matched_words(self):
        lane, kind, why = self.check('BELLEZE', 'Which TV stand would you choose for our living room?')
        self.assertEqual((lane, kind), ('opportunity', '求推荐'))
        self.assertIn('产品词 tv stand', why)

    def test_competitor_with_intent(self):
        lane, kind, why = self.check('DELLA', 'mitsubishi mini split never shuts off')
        self.assertEqual(kind, '竞品')
        self.assertTrue(any('mitsubishi' in w for w in why))

    def test_noise_is_dropped(self):
        self.assertIsNone(self.check('BELLEZE', 'What does this bookshelf say about me?')[0])
        self.assertIsNone(self.check('BELLEZE', 'Best budget bookshelf speakers?')[0])
        self.assertIsNone(self.check('BELLEZE', 'Does anyone have the new Amazon Bookshelf reward?')[0])
        self.assertIsNone(self.check('BELLEZE', 'Wrong answers only: what does my bookcase tell you?')[0])
        self.assertEqual(self.check('BELLEZE', 'Which media console will fit my speakers?')[0], 'opportunity')

    def test_scenes_do_not_require_mini_split_or_create_brand_hits(self):
        cases = [
            ('DELLA', 'How can I cool my garage?', 'garage cooling'),
            ('DELLA', 'Need a quiet window AC for my bedroom', 'quiet bedroom AC'),
            ('DELLA', 'Cold climate heat pump recommendations?', 'cold climate heat pump'),
            ('DELLA', 'Heat pump not heating', 'heat pump not heating'),
            ('BELLEZE', 'Need a TV stand for a 75" screen', 'TV stand for large TVs'),
            ('BELLEZE', 'Which sideboard fits a long wall?', 'sideboard for long wall'),
            ('BELLEZE', 'Looking for an entertainment center with bookshelves', 'entertainment center with bookshelves'),
            ('BELLEZE', 'Any recommendations for a TV stand with drawers?', 'TV stand with drawers'),
            ('BELLEZE', 'Which curved end sideboard for a long wall?', 'curved end sideboard'),
            ('BELLEZE', 'How do I put two matching cabinets side by side?', 'matching cabinets side by side'),
            ('BELLEZE', 'Looking for an arched glass door sideboard', 'arched glass door sideboard'),
            ('BELLEZE', 'Best extra wide fireplace TV stand?', 'extra wide fireplace TV stand'),
        ]
        for brand, text, term in cases:
            with self.subTest(term=term):
                self.assertIn(term, refresh.scene_tags(brand, text))
                lane, kind, why = self.check(brand, text)
                self.assertEqual(lane, 'opportunity')
                self.assertTrue(why)
        self.assertEqual(self.check('DELLA', 'Heat pump not heating')[1],'痛点')
        self.assertEqual(self.check('DELLA', 'DELLA window AC not cooling')[0],'respond')
        self.assertIsNone(self.check('DELLA','Why is my electric bill so high?')[0])
        self.assertIsNone(self.check('DELLA','Best garage door opener?')[0])
        self.assertNotIn('garage cooling',refresh.scene_tags('DELLA','Mr Cool in the garage'))
        self.assertIsNone(self.check('BELLEZE','How to fix a broken AC wall unit?')[0])

    def test_focus_on_modular_cabinets_without_erasing_explicit_brand_mentions(self):
        for title in ('Best record player stand?', 'Best plant stand with grow lights?',
                      'Which home office desk?', 'Looking for a reading chair', 'Best vanity chair?'):
            self.assertIsNone(self.check('BELLEZE', title)[0])
            self.assertEqual(refresh.scene_tags('BELLEZE',title),[])
        self.assertEqual(self.check('BELLEZE','I bought a BELLEZE home office desk')[0],'respond')
        self.assertEqual(self.check('BELLEZE','Which cabinet for my TV, Jagger or Bijou?')[0],'opportunity')
        self.assertEqual(self.check('BELLEZE','Which Jagger TV stand with drawers?')[0],'opportunity')

    def test_product_without_intent_is_dropped(self):
        self.assertEqual(self.check('BELLEZE', 'My bookshelf')[1], 'no_intent')

    def test_books_are_not_cabinet_demand(self):
        url = 'https://www.reddit.com/r/BookshelvesDetective/comments/abc/'
        self.assertIsNone(self.check('BELLEZE','My thrifted bookshelf, thoughts?',url)[0])
        self.assertIsNone(self.check('BELLEZE','Which paperback set do you prefer on your book shelf?',url)[0])
        self.assertEqual(self.check('BELLEZE','Need a new bookcase with drawers',url)[0],'opportunity')
        self.assertEqual(self.check('BELLEZE','My BELLEZE bookshelf',url)[0],'respond')


class AuthorizedText(unittest.TestCase):
    def test_voc_overlap_and_posted_utc(self):
        base = [self.row('a11'), self.row('b22',format='excerpt')]
        delta = [self.row('a11',format='excerpt'), self.row('b22'),
                 self.row('c33',date='2026-12-16 23:54 UTC',format='excerpt'),
                 self.row('d44',date='2026-12-16 27:84 UTC'), self.row('e55',date='')]
        def collect(previous):
            return refresh.build(NOW, [], previous, lambda _:feed([]),
                                 texts={'BELLEZE':json.dumps(base)},
                                 supplements={'BELLEZE':json.dumps(delta)})
        first = collect({})
        a = first['postAnalysis']['BELLEZE']
        self.assertEqual((a['body'],a['excerpt'],a['state']), (2,1,'partial'))
        d = a['supplement']
        self.assertEqual((d['added'],d['duplicate'],d['invalid']), (2,1,2))
        self.assertEqual(first['leads'][0]['first_seen'][:10],'2026-12-16')
        self.assertEqual(collect(first)['postAnalysis']['BELLEZE']['supplement']['added'],0)
        self.assertTrue(all(l['lane']=='opportunity' for l in first['leads']))
        self.assertEqual(sum(r['newMarket']+r['added'] for r in first['health'].values()),0)
        self.assertNotIn('PRIVATE_TEXT',json.dumps(first))

    def test_voc_rejects_ads_brand_mentions_and_wrong_fields(self):
        delta = [self.row('a11',title='DELLA heat pump'),self.row('b22',title='Sponsored review'),
                 self.row('c33',title='My BELLEZE fireplace'),self.row('d44',author='private'),
                 self.row('e55',title='Castlery review',text='My sideboard with hutch was backordered. Customer service failed to arrange assembly.')]
        snap = refresh.build(NOW, [], {}, lambda _:feed([]), supplements={'BELLEZE':json.dumps(delta)})
        self.assertEqual([(l['id'],l['lane'],l['kind']) for l in snap['leads']],[('post:e55','opportunity','竞品')])
        self.assertIn('送货与安装服务',snap['leads'][0]['tags'])
        self.assertEqual(snap['postAnalysis']['BELLEZE']['supplement']['invalid'],1)

    def test_voc_purchase_versus_symptom(self):
        def check(title, body):
            return refresh.classify('DELLA','https://www.reddit.com/r/heatpumps/comments/test/',
                                    title+' '+body,title=title)[1]
        self.assertEqual(check('benefits of dual fuel','here are some things to consider: should i get a heat pump?'), 'guide')
        self.assertEqual(check('new heat pump quote, is it reasonable?', 'my old ac stopped working'), '求推荐')
        self.assertEqual(check('needing portable aircon recs','the bedroom is too hot'), '求推荐')
        self.assertEqual(check('diy heat pump warranty experience','hoping to hear about coverage before buying'), '求推荐')
        topics = refresh.post_topics('DELLA','portable aircon so i do not need to drain it often')
        self.assertIn('排水需求',topics)
        self.assertNotIn('漏水与排水',topics)
        self.assertEqual(check('heat pump staying on past set point','in heating mode'), '痛点')
        self.assertEqual(check('heat pump','it is icing up again'), '痛点')

    def test_archive_topics_do_not_match_word_fragments(self):
        self.assertEqual(refresh.post_topics('DELLA','heating oil price update'), ['采暖成本'])
        self.assertIn('结冰与除霜',refresh.post_topics('DELLA','the outdoor unit ices up'))
        self.assertNotIn('收纳尺寸',refresh.post_topics('BELLEZE','benefits of glass doors'))

    def row(self, post='abc', **overrides):
        base = dict(id=post, date='2026-12-19', sub='tcltvs', title='My latest setup',
                    text='The soundbar is overlapping the fireplace and the TV mount is not compatible. PRIVATE_TEXT',
                    format='body')
        return {**base, **overrides}

    def collect(self, texts, previous=None, history=None, entries=None):
        def fetch(key):
            title = refresh.FEED_PLAN.get(key, {}).get('query', 'base')
            return feed((entries or {}).get(key, []), title)
        return refresh.build(NOW, history or [], previous or {}, fetch, texts=texts)

    def test_matching_precedes_topic_filter_but_preserves_rss_and_mention_totals(self):
        entries = {'BELLEZE_SUB_TCLTVS':[('Got my TV!', 'https://reddit.com/r/tcltvs/comments/abc/slug/', '')],
                   'DELLA_MARKET':[('New room', 'https://reddit.com/r/HVAC/comments/def/slug/', '')]}
        texts = {'BELLEZE':json.dumps([self.row(), self.row()]),
                 'DELLA':json.dumps([self.row('def',sub='hvac',text='Which heat pump can heat my garage in winter?')])}
        snap = self.collect(texts, entries=entries)
        self.assertEqual(snap['health'],self.collect({},entries=entries)['health'])
        self.assertEqual(len(snap['leads']),2)
        for b in texts:
            stats = snap['postAnalysis'][b]
            self.assertEqual((stats['body'], stats['matched'], stats['added'], stats['beyondTitle']), (1,1,1,1))
        self.assertTrue(all(l['lane']=='opportunity' and l['source']=='post_text' for l in snap['leads']))
        self.assertEqual({l['kind'] for l in snap['leads']},{'痛点','求推荐'})
        refresh.resolve_titles(snap, lambda _: 'should never be used')
        for phrase in ['PRIVATE_TEXT','My latest setup','should never be used','Which heat pump']:
            self.assertNotIn(phrase,json.dumps(snap))
        again = self.collect(texts,snap,entries=entries)
        self.assertEqual(again['leads'],snap['leads'])
        self.assertTrue(all(s['added']==0 for s in again['postAnalysis'].values()))
        self.assertEqual(self.collect({},again,entries=entries)['leads'],[])

    def test_no_cross_community_comment_or_brand_promotion(self):
        rows = [self.row('aaa',text='BELLEZE TV stand arrived damaged'),
                self.row('bbb',text='My DELLA heat pump will not work'),
                self.row('ccc',sub='ikea',format='excerpt'), self.row('ddd')]
        entries = {'BELLEZE_MARKET':[('TV', 'https://reddit.com/r/tcltvs/comments/ccc/slug/', ''),
                                     ('TV', 'https://reddit.com/r/tcltvs/comments/ddd/slug/reply/', '')]}
        snap = self.collect({'BELLEZE':json.dumps(rows)},entries=entries)
        stats = snap['postAnalysis']['BELLEZE']
        self.assertEqual((stats['body'],stats['excerpt'],stats['matched'],stats['matchedExcerpts']), (3,1,0,0))
        self.assertEqual({l['id'] for l in snap['leads']},{'post:ccc','post:ddd'})
        self.assertTrue(all(l['lane']=='opportunity' for l in snap['leads']))

    def test_hvac_symptoms_and_completed_media_wall(self):
        rows = [self.row('hv1', sub='hvac', text='Heat pump blows cold air in heating mode.'),
                self.row('hv2', sub='hvac', text='Advice on sizing a mini split for a garage.'),
                self.row('hv3', sub='hvac', text='Pioneer mini split noise. Is this sound normal?')]
        finished = self.row('tv1', text='We built it out for the fireplace TV wall. Would you have done this?')
        snap = self.collect({'DELLA':json.dumps(rows),'BELLEZE':json.dumps([finished])})
        self.assertEqual({r['id']:r['kind'] for r in snap['leads']},
                         {'post:hv1':'痛点','post:hv2':'求推荐','post:hv3':'竞品'})

    def test_prefer_confirmed_history_and_live_source(self):
        first = self.collect({'BELLEZE':json.dumps([self.row()])})
        url = 'https://www.reddit.com/r/tcltvs/comments/abc/'
        texts = {'BELLEZE':json.dumps([self.row()])}
        self.assertFalse(self.collect(texts,history=[dict(url=url)])['leads'])
        entries = {'BELLEZE_MARKET':[('Which TV stand should I buy?',url,'')]}
        after = self.collect(texts,first,entries=entries)
        self.assertEqual(after['health']['BELLEZE_MARKET']['newMarket'],0)
        self.assertEqual(after['leads'][0]['source'],'BELLEZE_MARKET')
        self.assertEqual(len(after['leads']),1)
        brand = self.collect(texts,first,entries={'BELLEZE':[('BELLEZE TV stand',url,'')]})
        self.assertEqual(brand['leads'][0]['lane'],'respond')
        self.assertEqual(brand['health']['BELLEZE']['added'],1)

    def test_private_source_failures_do_not_break_rss(self):
        bad = [self.row(sub='bad/../../'),self.row(id='xx#secret'),self.row(format='comment'),
               self.row(author='PRIVATE_NAME'),self.row(date='2026-12-21'),self.row(date='2020-11-01')]
        snap = self.collect({'BELLEZE':json.dumps(bad),'DELLA':'PRIVATE_ERROR'})
        self.assertEqual(snap['postAnalysis']['BELLEZE']['invalid'],5)
        self.assertEqual(snap['postAnalysis']['BELLEZE']['expired'],1)
        self.assertEqual(snap['postAnalysis']['DELLA']['state'],'invalid')
        self.assertEqual(sum(s['ok'] for s in snap['health'].values()),76)
        self.assertFalse(snap['leads'])
        self.assertNotIn('PRIVATE', json.dumps(snap))


class Timer(unittest.TestCase):
    def test_timer_receipt_replay_and_backup(self):
        env = dict(GITHUB_EVENT_NAME='repository_dispatch', GITHUB_RUN_ID='901',
                   TIMER_RUN='900', TIMER_START='2026-12-20T11:30:00Z')
        with self.assertRaises(ValueError):
            refresh.due(NOW - timedelta(seconds=1), {}, env)
        self.assertTrue(refresh.due(NOW, {}, env))
        snapshot = dict(automation=[], checked=NOW.isoformat(), health={'sample': {'ok': True}})
        refresh.record_trigger(snapshot, env)
        self.assertEqual(snapshot['automation'][0]['timer'], '900')
        self.assertEqual(snapshot['automation'][0]['read'], 1)
        self.assertFalse(refresh.due(NOW + timedelta(hours=1), snapshot, env))
        schedule = dict(GITHUB_EVENT_NAME='schedule')
        self.assertFalse(refresh.due(NOW + timedelta(minutes=31), snapshot, schedule))
        self.assertTrue(refresh.due(NOW + timedelta(minutes=45), snapshot, schedule))
        self.assertTrue(refresh.due(NOW + timedelta(minutes=30), snapshot,
                                   dict(env, TIMER_RUN='902', TIMER_START=NOW.isoformat())))
        refresh.record_trigger(snapshot, dict(GITHUB_EVENT_NAME='workflow_dispatch'))
        self.assertEqual(len(snapshot['automation']), 1)


class Build(unittest.TestCase):
    def routed(self, sources, previous=None):
        def fetch(name):
            title = 'Google Alert - ' + refresh.FEED_PLAN.get(name, {}).get('query', 'base')
            return feed(sources.get(name, []), title)
        return refresh.build(NOW, [], previous or {}, fetch)

    def test_missed_credenza_is_observed_but_not_purchase_intent(self):
        title = 'Florence KNOLL walnut credenza…found on side of the road'
        url = 'https://www.reddit.com/r/Mid_Century/comments/1yp20x0/'
        old = dict(id='post:1yp20x0', url=url, title=title, brand='BELLEZE', lane='opportunity',
                   kind='求推荐', first_seen=NOW.isoformat(), source='BELLEZE_SIDE')
        entry = (title, url, 'Does anyone have any ideas? private-snippet')
        snap = self.routed({'BELLEZE_SIDE':[entry], 'BELLEZE_MARKET':[entry]}, {'leads':[old]})
        self.assertEqual(snap['leads'], [])
        h = snap['health']['BELLEZE_SUB_MID_CENTURY']
        self.assertEqual((h['raw'], h['siteOnly'], h['siteKept']), (0,1,0))
        self.assertEqual(h['siteMatches'], {'post:1yp20x0':'showcase'})
        self.assertNotIn('private-snippet', json.dumps(snap))
        for change in [dict(source='reviewed'), dict(lane='respond'), dict(kind='痛点'),
                       dict(url=url+'comment/abc/'), dict(title='I made a sideboard. Where can I buy a matching one?')]:
            self.assertEqual(len(self.routed({}, {'leads':[dict(old, **change)]})['leads']), 1)

    def test_empty_direct_feed_recovers_real_requests_without_double_count(self):
        key = 'BELLEZE_SUB_MID_CENTURY'
        entry = ('Where can I buy a matching hutch?', 'https://reddit.com/r/mid_century/comments/a45/slug/', '')
        sources = {'BELLEZE_SIDE':[entry], 'BELLEZE_MARKET':[entry]}
        snap = self.routed(sources)
        self.assertEqual(snap['health'][key]['siteMatches'], {'post:a45':'求推荐'})
        self.assertEqual(snap['health'][key]['siteKept'], 1)
        self.assertEqual(sum(h['newMarket'] for h in snap['health'].values()), 1)
        self.assertEqual(sum(h['added'] for h in snap['health'].values()), 0)
        again = self.routed(dict(sources, **{key:[entry]}), snap)
        self.assertEqual(again['health'][key]['siteOnly'], 0)
        self.assertEqual(again['health'][key]['raw'], 1)
        self.assertEqual(len(again['leads']), 1)
        self.assertEqual(sum(h['newMarket'] for h in again['health'].values()), 0)

    def test_routing_keeps_comment_ids_and_both_brand_boundaries(self):
        url = 'https://reddit.com/r/Mid_Century/comments/c12/slug/'
        snap = self.routed({'BELLEZE_MARKET':[
            ('My new BELLEZE sideboard', url, ''),
            ('Which sideboard?', url+'abc/', ''),
            ('Which sideboard?', url.replace('Century','CenturyOther'), ''),
            ('A credenza?', url.replace('c12','b34'), ''),
        ], 'DELLA_MARKET': [('How can I cool my garage?', 'https://reddit.com/r/DIY/comments/a01/', '')]})
        hits = snap['health']['BELLEZE_SUB_MID_CENTURY']['siteMatches']
        self.assertEqual(hits, {'post:c12':'品牌提及','comment:abc':'求推荐','post:b34':'no_intent'})
        self.assertEqual(snap['health']['DELLA_SUB_DIY']['siteKept'], 1)
        self.assertEqual(sum(h['added'] for h in snap['health'].values()), 1)

    def test_showcases_and_genuine_needs(self):
        url = 'https://reddit.com/r/Mid_Century/comments/example/'
        for text in ('Federal Sideboard I made.', 'Temple-Stuart corner hutch I finally bought yesterday',
                     'My new sideboard, thoughts?', 'Credenza?'):
            self.assertIsNone(refresh.classify('BELLEZE', url, text.lower())[0])
        for text, kind in [('just bought a sideboard, damaged legs', '痛点'),
                           ('what width credenza would fit?', '求推荐'), ('my new belleze sideboard', '品牌提及')]:
            self.assertEqual(refresh.classify('BELLEZE', url, text)[1], kind)

    def test_workflow_covers_every_registered_source_and_scene(self):
        folder=Path(refresh.__file__).parent
        workflow=folder/'monitor.yml'
        if not workflow.is_file():
            workflow=folder.parent/'workflows'/'monitor.yml'
        lines=workflow.read_text(encoding='utf-8').splitlines()
        mapped=[line.strip() for line in lines if '_ALERT_FEED:' in line]
        expected=[key+'_ALERT_FEED: ${{ secrets.'+key+'_ALERT_FEED }}' for key in refresh.SOURCES]
        self.assertCountEqual(mapped,expected)
        self.assertEqual(len(set(refresh.SOURCES)),76)
        self.assertEqual(sum(key.startswith('DELLA') for key in refresh.SOURCES),29)
        for b in ('DELLA','BELLEZE'):
            intents=[k for k,v in refresh.FEED_PLAN.items() if k.startswith(b+'_') and v.get('marketOnly')]
            self.assertEqual(len(intents),12)
            self.assertTrue(all('_INTENT_' in k for k in intents))
        queries=[rule['query'] for rule in refresh.FEED_PLAN.values()]
        self.assertEqual(len(queries),len(set(queries)))
        targets=set()
        for name,rule in refresh.FEED_PLAN.items():
            community=rule.get('community')
            prefix=f'site:reddit.com/r/{community}/' if community else 'site:reddit.com '
            self.assertTrue(rule['query'].startswith(prefix))
            self.assertNotIn('http',rule['query'])
            if community:
                brand=name.split('_')[0]
                self.assertEqual(name,brand+'_SUB_'+community.upper())
                if brand == 'BELLEZE':
                    self.assertEqual(rule['query'], prefix)
                    self.assertIn(brand, rule['localTerms'])
                else:
                    self.assertIn(f'"{brand}"',rule['query'])
                    self.assertTrue(rule['query'].startswith(prefix+'comments/ '))
                targets.add((brand,community.lower()))
        for brand in ('DELLA','BELLEZE'):
            self.assertEqual(sum(b==brand for b,_ in targets),10)
        health={k:dict(ok=True) for k in refresh.SOURCES}
        for brand,groups in refresh.SCENES.items():
            phrases={t.lower() for k,v in refresh.FEED_PLAN.items() if k.startswith(brand+'_')
                     for t in re.findall(r'"([^"]+)"',v['query'])}
            terms={t.lower() for g in groups.values() for t in g}
            self.assertEqual(terms-phrases,set())
            self.assertEqual(refresh.scene_coverage(health)[brand]['covered'],len(terms))
        health['DELLA_ROOM_AC']['ok']=False
        self.assertLess(refresh.scene_coverage(health)['DELLA']['covered'],20)
        self.assertEqual(refresh.scene_coverage(health)['BELLEZE']['covered'],32)

    def test_ikea_storage_signals_survive_both_filters_without_brand_credit(self):
        source = 'BELLEZE_SUB_IKEA'
        base = 'https://reddit.com/r/IKEA/comments/'
        items = [('Ivar 30cm or 50cm : r/IKEA - Reddit', base+'a1/', 'Long wall, books and vinyl records.'),
                 ('Has Kallax always had paper filling?', base+'a2/', 'The materials are atrocious.'),
                 ('IVAR 30cm or 50cm', base+'a3/', 'Colors shown in store'),
                 ('IKEA Kallax shelf', base+'a4/', 'I like my walnut finish and honeycomb core.'),
                 ('Bedroom furniture', base+'a5/', 'IKEA solid wood wardrobes, looking for a bed'),
                 ('BELLEZE and Kallax', base+'a6/', 'Flimsy paper filling')]
        result = self.routed({source:items})
        h = result['health'][source]
        self.assertEqual((h['raw'],h['kept'],h['newMarket'],h['added']),(6,3,2,1))
        self.assertEqual([(l['id'], l['lane'], l['kind']) for l in result['leads']],
                         [('post:a1','opportunity','竞品'),('post:a2','opportunity','竞品'),('post:a6','respond','品牌提及')])
        self.assertIn('收纳尺寸选型', result['leads'][0]['why'])
        self.assertIn('柜体材质反馈', result['leads'][1]['why'])
        again = self.routed({source:items},result)
        self.assertEqual(again['health'][source]['newMarket'],0)
        self.assertEqual(again['health'][source]['duplicate'],3)
        self.assertIsNone(refresh.classify('BELLEZE', 'https://reddit.com/r/books/comments/a/',
                                           'ivar 30cm or 50cm for books')[0])

    def test_layout_conflicts_are_distinct_from_audio_and_mount_advice(self):
        key = 'BELLEZE_SUB_TCLTVS'
        url = 'https://reddit.com/r/tcltvs/comments/t1/'
        snippet = ('85 inch TV purchase',url,'Costco delivered it a couple days ago')
        full = ('TV mount and soundbar not compatible',url,'The soundbar was overlapping with the fireplace.')
        reviewed = [dict(date='2026-12-19', url=url, kind='痛点', title='壁炉布局冲突', why=['原帖正文复核'])]
        known = refresh.build(NOW, [], {}, lambda name: feed([snippet] if name==key else [],
            refresh.FEED_PLAN.get(name,{}).get('query','base')), reviewed)
        self.assertEqual(known['leads'][0]['kind'],'痛点')
        self.assertEqual(known['leads'][0]['why'],['原帖正文复核'])
        self.assertEqual(known['health'][key]['newMarket'],0)
        fresh = self.routed({key:[full]})
        self.assertEqual(fresh['leads'][0]['kind'],'痛点')
        self.assertEqual(fresh['health'][key]['added'],0)
        self.assertEqual(self.routed({key:[full]},known)['health'][key]['duplicate'],1)
        for text in ['Which soundbar do you recommend? Due to the height of my TV stand it is at eye level.',
                     'Speakers in front of the TV stand. Should I get speaker stands?',
                     'QM7L stand installation. How do I assemble this stand?',
                     '85 inch VESA measurement for my TV mount?',
                     'Bookshelf speakers for PC?']:
            self.assertIsNone(refresh.classify('BELLEZE',url,text.lower())[0], text)
        self.assertEqual(refresh.classify('BELLEZE',url,'need a lower tv stand, soundbar is blocking the screen')[0],
                         'opportunity')

    def test_ikea_appliance_is_not_a_furniture_competitor(self):
        key = 'BELLEZE_SUB_IKEA'
        url = 'https://www.reddit.com/r/IKEA/comments/1yqdmm5/'
        title = 'How do I remove this glass above the salad drawer?'
        old = dict(id='post:1yqdmm5', url=url, title=title, brand='BELLEZE', lane='opportunity',
                   kind='竞品', first_seen=NOW.isoformat(), source=key)
        items = [(title, url, 'IKEA built in fridge has a leak'),
                 ('IKEA built in speaker problems?',url.replace('1yqdmm5','a2'), ''),
                 ('Which IKEA built in cabinets for a media wall?',url.replace('1yqdmm5','a3'),''),
                 ('BELLEZE sideboard by the built in fridge',url.replace('1yqdmm5','a4'),'')]
        snap = self.routed({key:items}, {'leads':[old]})
        self.assertEqual({l['id']:l['kind'] for l in snap['leads']}, {'post:a3':'竞品','post:a4':'品牌提及'})
        self.assertEqual(snap['health'][key]['offTopic'],2)

    def test_google_epoch_placeholders_do_not_hide_real_leads_or_override_valid_dates(self):
        key = 'BELLEZE_SUB_MID_CENTURY'
        base = 'https://reddit.com/r/Mid_Century/comments/'
        title = 'Google Alert - ' + refresh.FEED_PLAN[key]['query']
        epoch = '1970-01-01T00:00:00Z'
        entries = [('Which credenza?',base+'a1/',''),('Rug recommendations?',base+'a2/',''),
                   ('Florence KNOLL walnut credenza…found on side of the road',base+'a3/','Any thoughts?'),
                   ('Which sideboard?',base.replace('Century','CenturyOther')+'a4/','')]
        xml = feed(entries,title).decode().replace('2026-12-20T10:00:00Z',epoch).replace(
            '</published>',f'</published><updated>{epoch}</updated>')
        leads, stats = refresh.read_feed(xml.encode(),key,NOW)
        self.assertEqual((stats['unknownTime'],stats['offTopic'],stats['outside'],stats['rejected']), (4,1,1,1))
        self.assertEqual((stats['kept'],stats['dropped']), (1,3))
        self.assertTrue(leads[0]['unknownTime'])
        self.assertEqual(leads[0]['first_seen'], NOW.isoformat(timespec='seconds'))
        for field, date, reason in [('updated','2026-09-01T00:00:00Z','stale'),
                                    ('published','2026-08-01T00:00:00Z','stale'),
                                    ('published','2026-12-21T01:00:00Z','invalid'),
                                    ('published','2026-12-20T01:00:00','invalid'),
                                    ('published','not-a-date','invalid')]:
            changed = xml.replace(f'<{field}>{epoch}',f'<{field}>{date}')
            leads, stats = refresh.read_feed(changed.encode(),key,NOW)
            self.assertEqual(leads, [])
            self.assertEqual(stats[reason], 4)
        dated = xml.replace(f'<updated>{epoch}', '<updated>2026-12-19T03:00:00Z')
        self.assertEqual(refresh.read_feed(dated.encode(),key,NOW)[1]['unknownTime'],0)

    def test_broad_retrieval_keeps_only_matching_products_and_exact_subreddit(self):
        key = 'BELLEZE_SUB_MID_CENTURY'
        base = 'https://reddit.com/r/Mid_Century/comments/'
        items = [('Rug recommendations?',base+'aaa/',''),
                 ('Looking for a coffee table',base+'bbb/',''),
                 ('Which credenza for a long wall?',base+'ccc/',''),
                 ('Need a sideboard',base.replace('Century','CenturyOther')+'ddd/',''),
                 ('My BELLEZE unit',base+'eee/','')]
        snap = self.routed({key:items})
        h = snap['health'][key]
        self.assertEqual((h['scope'], h['raw'], h['offTopic'], h['outside']), ('community',5,2,1))
        self.assertEqual((h['added'],h['newMarket'],h['dropped']), (1,1,3))
        self.assertEqual({l['id'] for l in snap['leads']}, {'post:ccc','post:eee'})
        previous = 'site:reddit.com/r/Mid_Century/comments/ ("BELLEZE" OR "belleze.com" OR "sideboard" OR "credenza" OR "buffet cabinet" OR "TV stand" OR "media console" OR "bar cabinet" OR "display cabinet" OR "hutch")'
        self.assertEqual(refresh.read_feed(feed([],previous),key,NOW)[1]['scope'],'legacy')
        with self.assertRaises(ValueError):
            refresh.read_feed(feed([], 'Google Alert - site:reddit.com/r/IKEA/'),key,NOW)

    def test_targeted_feed_rejects_other_subs_including_similar_names(self):
        source='DELLA_SUB_DIY'
        title='Google Alert - '+refresh.FEED_PLAN[source]['query']
        xml=feed([('DELLA heat pump',f'https://www.reddit.com/r/{sub}/comments/p{i}/topic/','')
                  for i,sub in enumerate(['diy','DIYHeatPumps','HVAC'])], title)
        leads,stats=refresh.read_feed(xml,source,NOW)
        self.assertEqual([r['id'] for r in leads],['post:p0'])
        self.assertEqual((stats['raw'],stats['kept'],stats['outside'],stats['dropped']),(3,1,2,2))
        with self.assertRaises(ValueError):
            refresh.read_feed(xml,'DELLA_SUB_HOMEXPERT',NOW)

    def test_cross_feed_duplicates_do_not_add_mentions(self):
        def fetch(key):
            title='Google Alert - '+refresh.FEED_PLAN.get(key,{}).get('query','base')
            entries=[('Which TV stand for a 75 inch TV?', 'https://reddit.com/r/4kTV/comments/post1/original/','')]
            return feed(entries if key in ('BELLEZE_MARKET','BELLEZE_SUB_4KTV') else [],title)
        result=refresh.build(NOW,[],{},fetch)
        self.assertEqual(len(result['leads']),1)
        self.assertEqual(result['leads'][0]['lane'],'opportunity')
        self.assertEqual(result['health']['BELLEZE_SUB_4KTV']['duplicate'],1)
        self.assertEqual(result['health']['BELLEZE_SUB_4KTV']['community'],'4kTV')
        self.assertEqual(result['health']['BELLEZE_SUB_4KTV']['newMarket'],0)

    def test_scene_query_rollover_preserves_only_the_same_subscription(self):
        rules = {k:v for k,v in refresh.FEED_PLAN.items() if v.get('marketOnly')}
        self.assertEqual(len(rules),24)
        self.assertEqual(len({v['previousQuery'] for v in rules.values()}),24)
        for key, rule in rules.items():
            self.assertNotIn(') (', rule['query'])
            for field, state in [('previousQuery','previous'),('query','current')]:
                _, h = refresh.read_feed(feed([], 'Google Alert - '+rule[field]),key,NOW)
                self.assertEqual(h['sceneQuery'], state)
        with self.assertRaises(ValueError):
            refresh.read_feed(feed([],rules['DELLA_INTENT_COLD']['previousQuery']), 'BELLEZE_INTENT_HEIGHT', NOW)

    def test_scene_samples_from_alerts_are_not_brand_mentions(self):
        # Public IDs from the December preview, with abbreviated test text.
        def item(sub, key, title, snippet=''):
            return (title, f'https://reddit.com/r/{sub}/comments/{key}/',snippet)
        d='DELLA_INTENT_COLD'
        b='BELLEZE_INTENT_MATERIAL'
        entries={
            d:[item('DIYHeatPumps','1yqsfa1','Two-month-old Pioneer mini-split keeps rattling'),
               item('heatpumps','1yq8vwq','Heat pump making unusual noises'),
               item('hvacadvice','1yq8e9f','Heat pump continues to run even when house is at temp'),
               item('appliances','oven','Gas oven not heating')],
            b:[item('ikeahacks','1yqf4h8','Drilling and Mounting into a Kallax','Planning on buying one for cable management.'),
               item('StandardMTG','1yqrr52','Best Sideboard strategy for 4cc?'),
               item('PioneerMTG','1yqe48s','Pioneer deck tech and sideboard guide'),
               item('interiordecorating','1ypqih6','Anyone got a recommendation for a corner CRT TV stand?')],
            'BELLEZE_INTENT_HEIGHT':[item('BangaloreMarketplace','1yq2sfx','Selling my IKEA BRIMNES TV bench unit','Best price?')],
            'BELLEZE_INTENT_SOUNDBAR':[item('Soundbars','abc456','Soundbar blocking the screen of my TV')],
        }
        snap=self.routed(entries)
        self.assertEqual({x['id']:x['kind'] for x in snap['leads']},{
            'post:1yqsfa1':'竞品','post:1yq8vwq':'痛点','post:1yq8e9f':'痛点',
            'post:1yqf4h8':'竞品','post:1ypqih6':'求推荐','post:abc456':'痛点'})
        self.assertEqual(sum(h['added'] for h in snap['health'].values()),0)
        self.assertEqual(sum(h['newMarket'] for h in snap['health'].values()),6)
        self.assertTrue(all(x['lane']=='opportunity' for x in snap['leads']))

    def test_real_alerts_separate_finished_walls_from_planning_and_hvac_failures(self):
        b='BELLEZE_INTENT_WALL'
        d='DELLA_INTENT_COLD'
        wall='https://reddit.com/r/IndianHomeDecor/comments/1yq2bl9/'
        hvac='https://reddit.com/r/hvacadvice/comments/1yqnxy3/'
        old={'leads':[dict(brand=brand,source=source,url=url,id=refresh.lead_id(url),title=title,
                           lane='opportunity',kind='求推荐',first_seen=NOW.isoformat(),why=['旧判断'])
                      for brand,source,url,title in [('BELLEZE',b,wall,'My finished TV wall'),('DELLA',d,hvac,None)]]}
        entries={b:[
            ('My finished TV wall',wall,'I was asking for opinions and now it is finally done'),
            ('My finished TV wall : r/interiordesignsindia','https://reddit.com/r/interiordesignsindia/comments/1yq281g/','Thoughts on the TV unit placement?'),
            ('Advice on my asymmetrical fireplace and TV wall for our new home?', 'https://reddit.com/r/InteriorDesignAdvice/comments/1yqfzhk/','Considering this layout')],
            d:[('Heat pump not working.',hvac,'Filters need changing'),
               ('Heat pump noise','https://reddit.com/r/heatpumps/comments/1yqhp59/','Started to make a buzzing sound.'),
               ('New heat pump for winter','https://reddit.com/r/heatpumps/comments/1yqtlh9/','Snow will refreeze in the fan area.')]}
        result=self.routed(entries,old)
        self.assertEqual({r['id']:r['kind'] for r in result['leads']},
                         {'post:1yqfzhk':'求推荐','post:1yqnxy3':'痛点','post:1yqhp59':'痛点','post:1yqtlh9':'痛点'})
        self.assertEqual(result['health'][d]['newMarket'],2)
        self.assertEqual(result['health'][b]['newMarket'],1)
        self.assertEqual(sum(v['added'] for v in result['health'].values()),0)
        self.assertEqual(self.routed(entries,result)['health'][b]['newMarket'],0)

    def test_two_incomplete_summaries_recover_one_market_post(self):
        url = 'https://reddit.com/r/4kTV/comments/abcde/slug/'
        for a,b,product,ask in [
            ('BELLEZE_SUB_4KTV','BELLEZE_INTENT_SOUNDBAR','My TV stand is by the window','Which one should I buy?'),
            ('DELLA_INTENT_SLEEP','DELLA_INTENT_COLD','A bedroom heat pump','It is not heating at night')]:
            entries = {a:[('My room',url,product+' private-alpha')],
                       b:[('My room',url.replace('/slug/','/other/'),ask+' private-beta')]}
            for single in (a,b):
                self.assertFalse(self.routed({single:entries[single]})['leads'])
            snap = self.routed(entries)
            self.assertEqual(len(snap['leads']),1)
            item = snap['leads'][0]
            self.assertEqual((item['lane'],item['snippetCount']),('opportunity',2))
            self.assertCountEqual(item['evidenceSources'],[a,b])
            self.assertEqual(snap['snippetMerge'][item['brand']]['added'],1)
            self.assertEqual(sum(v['newMarket'] for v in snap['health'].values()),1)
            self.assertNotIn('private-',json.dumps(snap))
            for k in entries:
                h=snap['health'][k]
                self.assertEqual(h['kept']+h['dropped'],h['raw'])
            again = self.routed(entries,snap)
            self.assertEqual(again['snippetMerge'][item['brand']]['added'],0)
            self.assertEqual(sum(v['newMarket'] for v in again['health'].values()),0)

    def test_never_promote_new_search_or_combined_fragments_into_brand_records(self):
        url='https://reddit.com/r/DIY/comments/abcd/slug/'
        for brand,source in [('DELLA','DELLA_INTENT_GARAGE'),('BELLEZE','BELLEZE_INTENT_DEPTH')]:
            entry=(brand+' furniture heat pump mini split',url,'Need help')
            snap=self.routed({source:[entry]})
            self.assertEqual(snap['health'][source]['added'],0)
            self.assertFalse(snap['leads'])
            snap=self.routed({source:[entry],brand:[entry]})
            self.assertEqual(sum(v['added'] for v in snap['health'].values()),1)
            self.assertEqual(snap['leads'][0]['source'],brand)
        snap=self.routed({'DELLA_MARKET':[('My setup',url,'della')],
                          'DELLA_INTENT_GARAGE':[('My setup',url,'heat pump')]})
        self.assertFalse(snap['leads'])

    def test_market_scenes_do_not_change_confirmed_brand_tags(self):
        url = 'https://reddit.com/r/DIY/comments/foo1/topic/'
        brand = ('DELLA heat pump', url, '')
        scene = ('Which cold climate heat pump?', url, 'Need new equipment for cold weather')
        old = self.routed({'DELLA':[brand]})
        after = self.routed({'DELLA':[brand], 'DELLA_INTENT_COLD':[scene]})
        self.assertTrue(self.routed({'DELLA_INTENT_COLD':[scene]})['leads'][0]['tags'])
        self.assertEqual(after['leads'], old['leads'])
        self.assertEqual(after['health']['DELLA_INTENT_COLD']['duplicate'],1)

    def test_duplicate_excerpts_and_unrelated_ids_are_not_combined(self):
        a,b='BELLEZE_INTENT_HEIGHT','BELLEZE_INTENT_PAIR'
        url='https://reddit.com/r/IKEA/comments/abc1/test/'
        item=('Room',url,'My TV stand')
        snap=self.routed({a:[item],b:[item]})
        self.assertEqual(snap['snippetMerge']['BELLEZE']['distinct'],0)
        for src,link in [(b,url+'c123/'),(b,url.replace('IKEA','4ktv')),
                         (b,url.replace('abc1','abc2')),('DELLA_INTENT_SLEEP',url)]:
            snap=self.routed({a:[item],src:[('Room',link,'Which one should I buy?')]})
            self.assertFalse(snap['leads'])
            self.assertEqual(snap['snippetMerge']['BELLEZE']['distinct'],0)

    def test_merge_upgrades_existing_individual_signal_without_second_count(self):
        link='https://reddit.com/r/4ktv/comments/p123/'
        snap=self.routed({'BELLEZE_INTENT_HEIGHT':[('Which TV stand?',link,'For a 75 inch screen')],
                          'BELLEZE_INTENT_WIDE':[('Which TV stand?',link,'my previous one was damaged')]})
        self.assertEqual([(l['kind'],l['snippetCount']) for l in snap['leads']],[('痛点',2)])
        self.assertEqual(snap['snippetMerge']['BELLEZE']['recovered'],0)
        self.assertEqual(sum(h['newMarket'] for h in snap['health'].values()),1)
        self.assertEqual(sum(h['duplicate'] for h in snap['health'].values()),1)

    def test_recheck_removes_only_unrelated_automatic_book_posts(self):
        previous={'leads':[
            dict(id=f'post:{i}',url=f'https://www.reddit.com/r/bookshelf/comments/{i}/',
                 lane=lane,source=source,title=title,first_seen=NOW.isoformat())
            for i,(lane,source,title) in enumerate([
                ('opportunity','BELLEZE_STORE','My thrifted bookshelf'),
                ('opportunity','BELLEZE_STORE','Need a new bookcase with drawers'),
                ('respond','BELLEZE_STORE','My BELLEZE bookshelf'),
                ('opportunity','reviewed','My thrifted bookshelf')])]}
        result=refresh.build(NOW,[],previous,lambda _:feed([]))
        self.assertEqual([r['id'] for r in result['leads']],['post:1','post:2','post:3'])

    def test_live_query_title_verification_not_just_a_config_count(self):
        def fetch(name):
            query = refresh.FEED_PLAN.get(name,{}).get('query','base feed')
            return feed([], 'Google Alert - '+query)
        snap = refresh.build(NOW,[],{},fetch)
        self.assertEqual(sum(h['ok'] for h in snap['health'].values()),len(refresh.SOURCES))
        self.assertEqual(snap['scene_coverage'],refresh.scene_coverage(snap['health']))
        self.assertNotIn('site:reddit.com',json.dumps(snap))
        wrong = refresh.build(NOW,[],snap,lambda _:feed([], 'different query'))
        self.assertTrue(all(v['covered']==0 for v in wrong['scene_coverage'].values()))

    def test_new_sources_do_not_duplicate_one_shared_post(self):
        def fetch(name):
            query = refresh.FEED_PLAN.get(name,{}).get('query','base feed')
            title = 'Which TV stand for a 75 inch screen?' if name.startswith('BELLEZE') else 'No content'
            return feed([(title,'https://reddit.com/r/HomeDecorating/comments/a123/topic/','')], 'Google Alert - '+query)
        snap = refresh.build(NOW,[],{},fetch)
        self.assertEqual(len(snap['leads']),1)
        self.assertEqual(snap['leads'][0]['lane'],'opportunity')
        self.assertEqual(sum(h['newMarket'] for h in snap['health'].values()),1)
        self.assertEqual(sum(h['added'] for h in snap['health'].values()),0)

    def test_duplicate_keeps_private_snippet_evidence_once(self):
        url='https://www.reddit.com/r/hvacadvice/comments/example/'
        def load(source):
            text={'DELLA':'DELLA heat pump','DELLA_MARKET':'DELLA heat pump in a cold climate private-example'}
            return feed([('Question',url,text[source])]) if source in text else feed([])
        snapshot=refresh.build(NOW,[],{},load)
        self.assertEqual(len(snapshot['leads']),1)
        self.assertEqual(snapshot['leads'][0]['tags'],['cold climate heat pump'])
        self.assertNotIn('private-example',json.dumps(snapshot))
        self.assertEqual(snapshot['health']['DELLA_MARKET']['duplicate'],1)

    def test_market_backlog_preserves_brand_history(self):
        def row(n,lane):
            return dict(id=f'post:{n}',brand='DELLA',lane=lane,first_seen=NOW.isoformat())
        leads = [row(0,'respond')]+[row(i,'opportunity') for i in range(1,3002)]
        batch = refresh.build(NOW,[],{'leads':leads},lambda _:feed([]))
        self.assertEqual(len(batch['leads']),3001)
        self.assertEqual(batch['leads'][0]['id'],'post:0')

    def test_build_keeps_reasons_and_skips_known_history(self):
        xml = feed([('Which credenza for a long wall?', 'https://www.reddit.com/r/HomeDecorating/comments/aaa111/x/', ''),
                    ('Della mini split install', 'https://www.reddit.com/r/hvacadvice/comments/bbb222/x/', ''),
                    ('Shelfie time', 'https://www.reddit.com/r/bookshelf/comments/ccc333/x/', '')])
        history = [dict(url='https://www.reddit.com/r/hvacadvice/comments/bbb222/', brand='DELLA')]
        snap = refresh.build(NOW, history, {}, lambda s: xml if s == 'BELLEZE_MARKET' else feed([]))
        ids = {r['id']: r for r in snap['leads']}
        self.assertIn('post:aaa111', ids)
        self.assertNotIn('post:bbb222', ids)
        self.assertEqual(snap['health']['BELLEZE_MARKET']['kept'], 1)
        self.assertEqual(snap['health']['BELLEZE_MARKET']['newMarket'], 1)
        self.assertEqual(snap['days'][NOW.date().isoformat()]['BELLEZE_MARKET']['newMarket'], 1)
        again = refresh.build(NOW, history, snap, lambda s: xml if s == 'BELLEZE_MARKET' else feed([]))
        self.assertEqual(again['health']['BELLEZE_MARKET']['newMarket'], 0)
        self.assertEqual(again['health']['BELLEZE_MARKET']['duplicate'], 1)
        self.assertEqual(again['days'][NOW.date().isoformat()]['BELLEZE_MARKET']['runs'], 2)
        self.assertTrue(ids['post:aaa111']['why'])

    def test_failed_source_counts_failures_and_hides_errors(self):
        def fetch(source):
            raise RuntimeError('https://www.google.com/alerts/feeds/1/2')
        snap = refresh.build(NOW, [], {}, fetch)
        self.assertEqual(snap['health']['DELLA']['fails'], 1)
        self.assertNotIn('alerts/feeds', json.dumps(snap))
        snap = refresh.build(NOW, [], snap, fetch)
        self.assertEqual(snap['health']['DELLA']['fails'], 2)

    def test_feed_plan_query_mismatch_is_rejected(self):
        source = next(iter(refresh.FEED_PLAN))
        snap = refresh.build(NOW, [], {}, lambda s: feed([], 'Google Alert - other'))
        self.assertFalse(snap['health'][source]['ok'])


if __name__ == '__main__':
    unittest.main()
