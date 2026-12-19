import json
import sys
import unittest
from datetime import datetime, timezone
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

    def test_product_without_intent_is_dropped(self):
        self.assertEqual(self.check('BELLEZE', 'My bookshelf')[1], 'no_intent')


class Build(unittest.TestCase):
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
