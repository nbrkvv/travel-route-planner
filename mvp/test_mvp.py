import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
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
        self.assertEqual(len(self.c.get(P+path,headers=a).json()),1)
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
