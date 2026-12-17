"""Fetch walking directions for the ordered stops of a verified plan."""
from math import isfinite

import httpx
from fastapi import HTTPException

from .catalog import ANCHORS


def summarize(route, expected_legs):
    legs = route['legs']
    if len(legs) != expected_legs:
        raise ValueError('Partial route')
    path = []
    meters = seconds = 0
    for leg in legs:
        if leg['status'] != 'OK':
            raise ValueError('Unreachable stop')
        for step in leg['steps']:
            meters += step.get('length', 0)
            seconds += step.get('duration', 0)
            for lat, lon in step.get('polyline', {}).get('points', []):
                if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    raise ValueError('Invalid coordinates')
                if not path or path[-1] != [lat, lon]:
                    path.append([lat, lon])
    if len(path) < 2 or not all(isfinite(x) and x > 0 for x in (meters, seconds)):
        raise ValueError('Missing walking directions')
    return dict(points=path, meters=round(meters), seconds=round(seconds))


async def walking_route(plan, key, referer):
    query = plan['query']
    points = [ANCHORS[query['start']]]
    points.extend((stop['lat'], stop['lon']) for stop in plan['stops'])
    points.append(ANCHORS[query['finish']])
    params = {
        'apikey': key,
        'waypoints': '|'.join(f'{lat},{lon}' for lat, lon in points),
        'mode': 'walking',
    }
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get('https://api.routing.yandex.net/v2/route',
                                        params=params, headers={'Referer': referer})
        if response.status_code in (401, 403):
            raise HTTPException(503, 'Яндекс отклонил ключ маршрутизации.')
        if response.status_code == 429:
            raise HTTPException(503, 'Исчерпан лимит запросов маршрутизации.')
        response.raise_for_status()
        return summarize(response.json()['route'], len(points) - 1)
    except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError, OverflowError):
        # HTTP exceptions may include the API key in the original request URL.
        raise HTTPException(502, 'Не удалось получить путь по улицам.') from None
