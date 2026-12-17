import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import date
from pathlib import Path
from contextlib import asynccontextmanager
from asyncio import to_thread
import jwt
from dotenv import dotenv_values
from fastapi import FastAPI, HTTPException, Depends, Request
from fastapi.staticfiles import StaticFiles
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ConfigDict
from .store import setup, db, places
from .catalog import ANCHORS, GROUPS
from .engine import build, NoFeasibleRoute
from .walking import walking_route

KEY = os.getenv('WALK_KEY') or secrets.token_hex(32)
PREFIX = '/api/v1'


@asynccontextmanager
async def lifespan(app):
    await to_thread(setup)
    yield


app = FastAPI(title='Прогулка', lifespan=lifespan)


def map_key(name):
    key = os.getenv(name)
    if key is None:
        env_file = Path(__file__).resolve().parents[1] / '.env'
        key = dotenv_values(env_file, interpolate=False).get(name)
    return (key or '').strip()


@app.get(PREFIX+'/map-config')
def map_config():
    # Only the public browser key is sent to the map.
    return JSONResponse({'apiKey': map_key('YANDEX_MAPS_API_KEY')}, headers={'Cache-Control': 'no-store'})


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse({'detail':'Проверьте поле '+str(exc.errors()[0]['loc'][-1])}, 422)


class Login(BaseModel):
    login: str = Field(pattern=r'^[a-zA-Z0-9_.-]{3,32}$')
    password: str = Field(min_length=8, max_length=128)


class Trip(BaseModel):
    model_config = ConfigDict(extra='forbid')
    day: date
    start: str
    finish: str
    begin: int = Field(ge=0, lt=1440)
    end: int = Field(gt=0, le=1440)
    budget: int = Field(ge=0, le=1000000)
    interests: list[str] = Field(min_length=1, max_length=5)
    count: int = Field(ge=3, le=8)
    exclude: list[str] = Field(default_factory=list, max_length=100)


def canonical(obj):
    # JavaScript serializes integral floats as integers.
    def normalize(x):
        if isinstance(x, dict):
            return {k: normalize(v) for k,v in x.items()}
        if isinstance(x, list):
            return [normalize(v) for v in x]
        return int(x) if isinstance(x,float) and x.is_integer() else x
    return json.dumps(normalize(obj), sort_keys=True, ensure_ascii=False)


class Ticket(BaseModel):
    ticket: str = Field(max_length=8192)


class Rating(BaseModel):
    value: int = Field(ge=1, le=5)


class Edit(BaseModel):
    price: int = Field(ge=0, le=100000)
    duration: int = Field(gt=0, le=600)
    opens: int = Field(ge=0, lt=1440)
    closes: int = Field(gt=0, le=1440)


def issue(kind, payload):
    return jwt.encode(dict(aud=kind, exp=int(time.time())+7200, **payload), KEY, algorithm='HS256')


def read(token, kind):
    try:
        return jwt.decode(token, KEY, algorithms=['HS256'], audience=kind, options={'require':['exp']})
    except jwt.InvalidTokenError:
        raise HTTPException(401, 'Срок действия истёк или подпись неверна. Повторите действие.')


def user(auth: HTTPAuthorizationCredentials = Depends(HTTPBearer())):
    return read(auth.credentials, 'account')['sub']


def digest(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 600000).hex()


@app.post(PREFIX+'/register')
def register(data: Login):
    salt = secrets.token_hex(16)
    with db() as run:
        if not run('INSERT INTO member VALUES (?,?) ON CONFLICT DO NOTHING',
                   data.login.lower(), salt+digest(data.password,salt)).rowcount:
            raise HTTPException(409, 'Логин занят')
    return login(data)


@app.post(PREFIX+'/login')
def login(data: Login):
    name = data.login.lower()
    with db() as run:
        r = run('SELECT digest FROM member WHERE login=?', name).fetchone()
    if not r or not hmac.compare_digest(r[0][32:], digest(data.password,r[0][:32])):
        raise HTTPException(401, 'Проверьте логин и пароль')
    return dict(token=issue('account', {'sub':name}), login=name, editor=editor(name))


def editor(name):
    with db() as run:
        row = run('SELECT digest FROM member WHERE login=?',name).fetchone()
    return bool(row and os.getenv('WALK_EDITOR_ID') == name+':'+row[0][:32])


@app.get(PREFIX+'/places')
def catalog():
    return dict(places=places(), anchors=ANCHORS, groups=list(GROUPS))


@app.put(PREFIX+'/places/{key}')
def edit(key: str, data: Edit, owner=Depends(user)):
    if not editor(owner):
        raise HTTPException(403, 'Требуется роль редактора')
    if data.opens >= data.closes:
        raise HTTPException(422,'Проверьте часы работы')
    with db() as run:
        row = run('SELECT body FROM spot WHERE id=?', key).fetchone()
        if not row:
            raise HTTPException(404,'Место не найдено')
        obj = dict(json.loads(row[0]), **data.model_dump())
        run('UPDATE spot SET body=? WHERE id=?', json.dumps(obj), key)
    return obj


@app.post(PREFIX+'/routes')
async def calculate(q: Trip):
    if q.start not in ANCHORS or q.finish not in ANCHORS or not set(q.interests)<=GROUPS.keys():
        raise HTTPException(422,'Выберите станции и интересы из списка')
    if q.begin >= q.end:
        raise HTTPException(422,'Финиш должен быть позднее старта')
    try:
        result = await to_thread(lambda: build(q, places()))
    except NoFeasibleRoute as e:
        raise HTTPException(422,str(e))
    body = canonical(result)
    return dict(plan=result, ticket=issue('plan', {'hash':hashlib.sha256(body.encode()).hexdigest()}))


class Save(Ticket):
    plan: dict


def verified_plan(data: Save):
    key = read(data.ticket,'plan')['hash']
    body = canonical(data.plan)
    if not hmac.compare_digest(key, hashlib.sha256(body.encode()).hexdigest()):
        raise HTTPException(422,'Изменённый маршрут нужно пересчитать')
    return key, body


@app.post(PREFIX+'/walking-route')
async def walking(data: Save, request: Request):
    # Only request directions for a plan actually issued by the planner.
    verified_plan(data)
    key = map_key('YANDEX_ROUTING_API_KEY')
    if not key:
        raise HTTPException(503, 'Для построения пути по улицам нужен ключ маршрутизации.')
    return await walking_route(data.plan, key, str(request.base_url))


@app.post(PREFIX+'/saved-routes')
def save(data: Save, owner=Depends(user)):
    key, body = verified_plan(data)
    with db() as run:
        run('INSERT INTO saved(owner,id,body) VALUES (?,?,?) ON CONFLICT DO NOTHING', owner,key,body)
    return {'id':key}


@app.get(PREFIX+'/saved-routes')
def saved(owner=Depends(user)):
    with db() as run:
        return [dict(id=k,plan=json.loads(b),rating=v,ticket=issue('plan', {'hash': k})) for k,b,v in
                run('SELECT id,body,rating FROM saved WHERE owner=? ORDER BY id',owner)]


@app.put(PREFIX+'/saved-routes/{key}/rating')
def rate(key: str, data: Rating, owner=Depends(user)):
    with db() as run:
        if not run('UPDATE saved SET rating=? WHERE owner=? AND id=?', data.value,owner,key).rowcount:
            raise HTTPException(404,'Маршрут не найден')
    return data


app.mount('/', StaticFiles(directory=Path(__file__).parent/'web',html=True))
