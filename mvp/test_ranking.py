import unittest
from .catalog import GROUPS, seed
from .ranking import rank


class TestRanking(unittest.TestCase):
    def test_profiles(self):
        for a in GROUPS:
            for b in GROUPS:
                if a==b:
                    continue
                rows=sorted(seed(),key=lambda x: -rank(x,[a,b])[0])
                self.assertTrue(all(x['category'] in (a,b) for x in rows[:5]))
                self.assertTrue(all(0<=rank(x,[a,b])[0]<=1 for x in rows))
