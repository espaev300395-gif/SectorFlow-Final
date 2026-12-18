import asyncio
import json
import os
import time
from uuid import UUID, uuid4
import httpx
from fastapi import FastAPI, HTTPException, Path
from fastapi.responses import FileResponse
from common import NODES, Purchase, db, initialize

app = FastAPI(title='SectorFlow',version='1.0')
client = httpx.AsyncClient(timeout=10, trust_env=False)
initialize('replica','replica.sql')
price = None
lock = asyncio.Lock()


async def call(i, path, body=None, timeout=10):
    try:
        r = await client.request('GET' if body is None else 'POST', NODES[i]+path,
                                 json=body, timeout=timeout)
        if r.status_code in (404,409,422):
            raise HTTPException(r.status_code, r.json()['detail'])
        r.raise_for_status()
        return r.json()
    except httpx.HTTPError:
        raise HTTPException(503, f'Shard {i} unavailable. Retry with the same key.')


async def fanout(path, n=4, post=False):
    answers = await asyncio.gather(*(call(i,path,{} if post else None,1.5) for i in range(n)),
                                   return_exceptions=True)
    return [a if isinstance(a,dict) else {'shard':i,'offline':True} for i,a in enumerate(answers)]


async def decide():
    """One immutable concert price, fixed acceptor set 0,1,2."""
    global price
    async with lock:
        if price is not None:
            return price
        ballot = f'{time.time_ns():020d}-{uuid4()}'
        url = '/vote?ballot='+ballot
        promises = [p for p in await fanout(url,3,True) if 'promised' in p]
        if len(promises)>=2:
            latest = max(promises,key=lambda p:p['ballot'] or '')
            chosen = latest['price'] or int(os.getenv('PRICE','15000'))
            if not 1000 <= chosen <= 100000:
                raise HTTPException(500,'Invalid price configuration')
            acks = await fanout(url+'&price='+str(chosen),3,True)
            if sum('promised' in a for a in acks)>=2:
                price = chosen
                return price
        raise HTTPException(503,'Price unavailable. Fewer than two voters agreed.')


@app.get('/')
def home():
    return FileResponse('index.html')


@app.get('/api/stats')
async def stats():
    try:
        await decide()
    except HTTPException:
        pass
    return dict(price=price, nodes=await fanout('/stats'))


@app.get('/api/sector/{s}')
async def detail(s: int = Path(ge=1,le=16)):
    return await call(s%4, f'/sector/{s}')


@app.post('/api/buy')
async def buy(p: Purchase):
    return await call(p.sector%4, '/buy', dict(**p.model_dump(mode='json'), price=await decide()))


@app.post('/api/refund/{s}/{key}')
async def refund(key: UUID, s: int = Path(ge=1,le=16)):
    return await call(s%4, f'/refund/{s}/{key}', {})


@app.get('/api/replica')
def projection():
    with db('replica') as c:
        sold, revenue = c.execute("SELECT coalesce(sum(qty),0),coalesce(sum(total),0) FROM sales WHERE status='sold'").fetchone()
        return dict(sold=sold, revenue=revenue,
                    inventory=[dict(r) for r in c.execute('SELECT * FROM inventory')],
                    offsets=dict(c.execute('SELECT * FROM offsets')),
                    events=[json.loads(r[0]) for r in c.execute('SELECT payload FROM events ORDER BY seq DESC LIMIT 15')])
