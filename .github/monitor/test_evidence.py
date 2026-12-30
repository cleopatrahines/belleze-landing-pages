import json
import sys
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

sys.path.insert(0,str(Path(__file__).parent))
import evidence
import refresh
from test_refresh import feed

NOW = datetime(2026,12,20,11,tzinfo=timezone.utc)
ROOT = 'https://www.reddit.com/r/Example/comments/ad123/'
URL = ROOT+'comment/ef456/'


class EvidenceTests(unittest.TestCase):
    def test_video_suffix_is_not_a_comment(self):
        self.assertEqual(refresh.canonical(ROOT+'some_title/video/'), ROOT)
        self.assertEqual(refresh.canonical(URL), URL)
        old=dict(id='comment:video',url=ROOT+'comment/video/',lane='opportunity',
                 source='DELLA_ROOM_AC',brand='DELLA',first_seen=NOW.isoformat(),kind='痛点',why=['test'])
        snap=refresh.build(NOW,[],dict(leads=[old]),lambda name:feed([]))
        self.assertEqual([(r['id'],r['url']) for r in snap['leads']],[('post:ad123',ROOT)])

    def test_text_safety(self):
        def read(text):
            return evidence.excerpt(ET.fromstring('<entry><content>'+text+'</content></entry>'))
        self.assertEqual(read('Mini-Split &lt;b&gt;English&lt;/b&gt; &#x4e2d;'),'Mini-Split English 中')
        self.assertEqual(read('www.google.com/alerts/feeds/123/456'), '')
        self.assertEqual(read('site:reddit.com stuff'), '')
        self.assertNotIn('secret',read('user@secret.invalid https://secret.invalid u/secret'))

    def test_private_match_and_exact_ids(self):
        def fetch(name):
            if name not in refresh.PRODUCT:raise ValueError()
            product='DELLA heat pump' if name=='DELLA' else 'BELLEZE TV stand'
            path=ROOT if name=='DELLA' else ROOT.replace('ad123','bz123')
            return feed([(product,path,'index-Test'),(product,path+'comment/'+name.lower()+'22/','Reply-Test')])
        company=json.dumps([dict(id='ad123',sub='Example',date='2026-12-19',title='test title',
             text='HIDDEN internal post contents',format='body')])
        def seal(batch,receiver):
            self.assertEqual(len(batch),4)
            self.assertEqual(batch['DELLA|'+ROOT]['text'],'index-Test')
            self.assertEqual(batch['BELLEZE|'+ROOT.replace('ad123','bz123')+'comment/belleze22/']['text'],'Reply-Test')
            return {k:dict(at=v['at'],box='A'*560) for k,v in batch.items()}
        with patch.object(evidence,'seal',side_effect=seal) as mock:
            s=refresh.build(NOW,[],{},fetch,texts={'DELLA':company},receiver='device')
            self.assertEqual(s['evidence']['matched'],{'DELLA|'+ROOT:'body'})
            again=refresh.build(NOW,[],s,fetch,receiver='device')
            self.assertEqual(again['evidence']['matched'],{})
            self.assertEqual(mock.call_count,1)
            for word in ('index-Test','Reply-Test','HIDDEN'):
                self.assertNotIn(word,json.dumps(s))
            self.assertEqual(len(again['evidence']['packets']),4)
            self.assertTrue(all(x['duplicate']==2 for x in again['health'].values() if x['ok']))
    def test_failure_retention_expiry_and_device_rotation(self):
        row=dict(brand='DELLA',url=URL)
        batches={'DELLA':([dict(url=URL,display='test value')],)}
        old=dict(receiver='device',packets={'DELLA|'+URL:dict(at=NOW.isoformat(),box='A'*560)})
        with patch.object(evidence,'seal',side_effect=OSError()):
            data=evidence.collect(NOW+timedelta(days=1),batches,[row],{},old,'device')
            self.assertEqual(data['state'],'seal_failed')
            self.assertEqual(old['packets'],data['packets'])
            self.assertNotIn('test value',json.dumps(data))
        for at,rows,key in [(NOW+timedelta(days=121),[row],'device'),(NOW,[],'device'),(NOW,[row],'other')]:
            self.assertEqual(evidence.collect(at,{},rows,{},old,key)['packets'],{})
