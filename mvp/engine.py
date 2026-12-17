from decimal import Decimal
from math import hypot, ceil
from src.planner import (Place, RankedPlace, TravelMatrix, TripPreferences,
                         RoutePlanner, PreferenceFirstStrategy, NearestNextStrategy,
                         NoFeasibleRoute)
from .catalog import ANCHORS
from .ranking import rank, VERSION


def minutes(a, b):
    # Local projection near central Moscow, detour factor 1.25, 75 m/min
    return ceil(hypot((a[0]-b[0])*111000, (a[1]-b[1])*62500)*1.25/75)


def build(q, rows):
    coords = {'S': ANCHORS[q.start], 'T': ANCHORS[q.finish]}
    candidates, details = [], {}
    for r in rows:
        key = r['id']
        if key in q.exclude or None in (r['price'], r['opens'], r['closes']):
            continue
        coords[key] = r['lat'], r['lon']
        score, reason = rank(r, q.interests)
        details[key] = dict(r, reason=reason, score=score)
        candidates.append(RankedPlace(Place(key, r['name'], r['duration'],
                                            Decimal(r['price']), r['opens'], r['closes']), score))
    matrix = TravelMatrix({(a,b): minutes(x,y) for a,x in coords.items() for b,y in coords.items()})
    pref = TripPreferences('S','T',q.begin,q.end,Decimal(q.budget))
    for strategy in (PreferenceFirstStrategy(), NearestNextStrategy()):
        try:
            result = RoutePlanner(strategy).plan(candidates, pref, matrix)
        except NoFeasibleRoute:
            continue
        if len(result.stops) < 3:
            continue
        stops, total = [], 0
        for s in result.stops[:q.count]:
            row = details[s.place.id]
            total += row['price']
            stops.append(dict(row, arrival=s.arrival, visit=s.visit_start, leave=s.departure))
        last = stops[-1]
        return dict(stops=stops, total=total, finish=last['leave']+matrix.duration(last['id'],'T'),
                    query=q.model_dump(mode='json'), version=VERSION,
                    strategy=type(strategy).__name__)
    raise NoFeasibleRoute('Не удалось подобрать три места. Увеличьте время или бюджет либо снимите исключения.')
