from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import unittest
from refresh import build, canonical, resolve_titles


def feed(term, link='https://reddit.com/r/help/comments/abc/sample/def/'):
    return f'<feed xmlns="http://www.w3.org/2005/Atom"><entry><link href="{link}"/><title>{term}</title></entry></feed>'.encode()


class TestSnapshot(unittest.TestCase):
    def test_cabinet_labels_do_not_publish_excerpts_or_count_competitor_only_discussions(self):
        now = datetime.now(timezone.utc)
        terms = 'Jagger modular fireplace TV wall units vs nathanjames.com private-text'
        self.assertEqual(build(now, [], {}, lambda _: feed(terms))['rows'], [])
        first = build(now, [], {}, lambda _: feed('Belleze ' + terms))
        self.assertEqual(len(first['rows']), 1)
        tags = first['rows'][0]['tags']
        self.assertIn('BELLEZE Jagger', tags)
        self.assertIn('entertainment center with fireplace', tags)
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
        with self.assertRaises(SystemExit):
            build(datetime.now(timezone.utc), [], {}, lambda _: b'<html/>')

    def test_belleze_and_nonbrand(self):
        data = build(datetime.now(timezone.utc), [], {}, lambda _: feed('BELLEZE sideboard assembly'))
        self.assertEqual(data['rows'][0]['brand'], 'BELLEZE')
        self.assertEqual(data['rows'][0]['topic'], '安装与工具')
        data = build(datetime.now(timezone.utc), [], {}, lambda _: feed('via della strada'))
        self.assertFalse(data['rows'])


if __name__ == '__main__':
    unittest.main()
