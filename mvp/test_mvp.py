import os
import tempfile
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
import httpx
from fastapi.testclient import TestClient
from . import store, api
from .catalog import GROUPS, seed
from .ranking import rank

Q = dict(day='2026-12-15',start='Охотный Ряд',finish='Китай-город',
         begin=600,end=960,budget=1200,count=5,interests=['Парки','Музеи'])
P = '/api/v1/'


class TestWalk(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        old = store.URL, store.FILE
        self.addCleanup(lambda: setattr(store,'URL',old[0]))
        self.addCleanup(lambda: setattr(store,'FILE',old[1]))
        store.URL, store.FILE = None, tmp.name+'/test.db'
        self.c = self.enterContext(TestClient(api.app))

    def post(self,path='routes',data=Q,h=None):
        return self.c.post(P+path,json=data,headers=h)

    def test_map_config(self):
        for key in ('demo-browser-key', ''):
            with self.subTest(configured=bool(key)), patch.dict(
                os.environ, YANDEX_MAPS_API_KEY=key, YANDEX_ROUTING_API_KEY='server-only',
                WALK_KEY='private-test-value'
            ):
                response = self.c.get(P+'map-config')
                self.assertEqual(response.json(), {'apiKey': key})
                self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertEqual(self.c.get('/.env').status_code, 404)
        self.assertEqual(self.c.get('/walk-map.js').status_code, 200)

    @patch.dict(os.environ, YANDEX_ROUTING_API_KEY='server-only')
    @patch('mvp.walking.httpx.AsyncClient.get')
    def test_walking_path(self, get):
        item = self.post().json()
        stops = item['plan']['stops']
        points = [list(api.ANCHORS[Q['start']]), *[[s['lat'],s['lon']] for s in stops],
                  list(api.ANCHORS[Q['finish']])]
        legs = [dict(status='OK', steps=[dict(duration=60, length=90, polyline=dict(points=[a,b]))])
                for a,b in zip(points, points[1:])]
        get.return_value = httpx.Response(200, json={'route': {'legs': legs}},
                                          request=httpx.Request('GET', 'https://example.org'))
        response = self.post('walking-route', item)
        self.assertEqual(response.json(), dict(points=points, seconds=60*len(legs), meters=90*len(legs)))
        params = get.call_args.kwargs['params']
        self.assertEqual(params['mode'], 'walking')
        self.assertEqual(params['apikey'], 'server-only')
        self.assertEqual(params['waypoints'], '|'.join(f'{a},{b}' for a,b in points))
        stops[0]['lat'] += 0.1
        self.assertEqual(self.post('walking-route', item).status_code, 422)
        get.assert_awaited_once()

    @patch.dict(os.environ, YANDEX_ROUTING_API_KEY='server-only')
    @patch('mvp.walking.httpx.AsyncClient.get')
    def test_walking_unavailable(self, get):
        item = self.post().json()
        for code, expected in [(200,502), (401,503), (429,503), (500,502)]:
            get.return_value = httpx.Response(code, json={'route': {'legs': []}},
                                              request=httpx.Request('GET', 'https://example.org?apikey=server-only'))
            response = self.post('walking-route', item)
            self.assertEqual(response.status_code, expected)
            self.assertNotIn('server-only', response.text)
        with patch.dict(os.environ, YANDEX_ROUTING_API_KEY=''):
            self.assertEqual(self.post('walking-route',item).status_code,503)
        self.assertEqual(get.await_count, 4)

    def test_control(self):
        for i in range(20):
            q = dict(Q,interests=[list(GROUPS)[i%5]],budget=(i//5)*500,count=3+i%6,begin=540+i*3)
            plan = self.post(data=q).json()['plan']
            self.assertTrue(3<=len(plan['stops'])<=q['count'])
            self.assertLessEqual(plan['finish'],q['end'])
            self.assertEqual(plan['total'],sum(x['price'] for x in plan['stops']))
            self.assertLessEqual(plan['total'],q['budget'])
            self.assertEqual(len(set(x['id'] for x in plan['stops'])),len(plan['stops']))
            for x in plan['stops']:
                self.assertTrue(x['opens']<=x['visit']<x['leave']<=x['closes'])
        for i in range(10):
            self.assertEqual(self.post(data=dict(Q,end=601+i)).status_code,422)

    def test_owner(self):
        def register(name):
            token=self.post('register',dict(login=name,password='example123')).json()['token']
            return {'Authorization':'Bearer '+token}
        a,b = register('anna'), register('alex')
        result = self.post().json()
        for stop in result['plan']['stops']:
            if stop['score'].is_integer():
                stop['score']=int(stop['score'])
        path='saved-routes'
        self.assertEqual(self.c.get(P+path,headers=a).json(),[])
        for _ in range(2):
            key=self.post(path,result,a).json()['id']
        items = self.c.get(P+path,headers=a).json()
        self.assertEqual(len(items),1)
        with patch('mvp.api.walking_route',return_value={}), patch.dict(os.environ, YANDEX_ROUTING_API_KEY='test'):
            self.assertEqual(self.post('walking-route',items[0]).status_code,200)
        self.assertEqual(self.c.get(P+path,headers=b).json(),[])
        url=P+path+'/'+key+'/rating'
        for h,status in [(a,200),(b,404)]:
            self.assertEqual(self.c.put(url,json={'value':4},headers=h).status_code,status)
        result['plan']['total']=-1
        self.assertEqual(self.post(path,result,a).status_code,422)

    def test_change(self):
        key=self.post().json()['plan']['stops'][0]['id']
        self.assertNotIn(key,[x['id'] for x in self.post(data=dict(Q,exclude=[key])).json()['plan']['stops']])
        self.assertEqual(self.post(data=dict(Q,budget=-1)).status_code,422)
        self.assertEqual(self.post(data=dict(Q,begin=1000)).status_code,422)

    def test_load(self):
        self.post().raise_for_status()
        def run(i):
            t=perf_counter()
            self.post(data=dict(Q,begin=600+i)).raise_for_status()
            return (perf_counter()-t)*1000
        with ThreadPoolExecutor(5) as pool:
            p95=sorted(pool.map(run,range(100)))[94]
        print('p95 ms',round(p95,1))
        self.assertLess(p95,10000)
