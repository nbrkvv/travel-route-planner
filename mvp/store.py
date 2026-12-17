import os
import sqlite3
import json
from pathlib import Path
from contextlib import contextmanager, closing
from .catalog import seed

URL = os.getenv('WALK_DATABASE_URL')
FILE = os.getenv('WALK_FILE', str(Path.home()/'.travel-route-v1.sqlite3'))


@contextmanager
def db():
    if URL:
        import psycopg
        connection = psycopg.connect(URL)
    else:
        connection = sqlite3.connect(FILE, timeout=10)
    with closing(connection), connection:
        def run(sql, *args):
            return connection.execute(sql.replace('?', '%s') if URL else sql, args)
        yield run


def setup():
    with db() as run:
        run('CREATE TABLE IF NOT EXISTS member (login TEXT PRIMARY KEY, digest TEXT NOT NULL)')
        run('''CREATE TABLE IF NOT EXISTS saved (
               owner TEXT, id TEXT, body TEXT NOT NULL, rating INTEGER CHECK(rating BETWEEN 1 AND 5),
               PRIMARY KEY(owner,id))''')
        run('CREATE TABLE IF NOT EXISTS spot (id TEXT PRIMARY KEY, body TEXT NOT NULL)')
        for r in seed():
            run('INSERT INTO spot VALUES (?,?) ON CONFLICT DO NOTHING', r['id'], json.dumps(r))
        if URL:
            run('CREATE EXTENSION IF NOT EXISTS postgis')
            run("""ALTER TABLE spot ADD COLUMN IF NOT EXISTS geo geography(Point,4326)
                GENERATED ALWAYS AS (ST_SetSRID(ST_MakePoint((body::jsonb->>'lon')::float8,
                (body::jsonb->>'lat')::float8),4326)::geography) STORED""")
            run('CREATE INDEX IF NOT EXISTS spot_geo ON spot USING gist(geo)')


def places():
    with db() as run:
        region = ' WHERE ST_DWithin(geo, ST_SetSRID(ST_MakePoint(37.62,55.75),4326)::geography,5000)' if URL else ''
        return [json.loads(r[0]) for r in run('SELECT body FROM spot'+region+' ORDER BY id')]
