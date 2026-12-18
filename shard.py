"""One writer service per physical partition. Only the gateway is public."""
import json
import os
import threading
import time
import logging
from datetime import datetime, timezone
from uuid import UUID, uuid4
import redis
from fastapi import FastAPI, HTTPException
from common import REDIS, Sale, db, initialize

node = int(os.environ['NODE'])
name = f'shard{node}'
initialize(name, 'schema.sql')
with db(name, True) as c:
    for sector in range(1, 17):
        if sector % 4 == node:
            c.execute('INSERT OR IGNORE INTO sectors VALUES(?,?,?,0)', (sector, 120, 120))

app = FastAPI()


def check(s):
    if not 1 <= s <= 16 or s % 4 != node:
        raise HTTPException(404, 'Wrong shard')


def record(c, oid, kind):
    order = dict(c.execute('SELECT * FROM orders WHERE id=?', (oid,)).fetchone())
    state = dict(c.execute('SELECT * FROM sectors WHERE id=?', (order['sector'],)).fetchone())
    event = dict(v=1, event_id=str(uuid4()), type=kind, shard=node, order=order,
                 state=state, at=datetime.now(timezone.utc).isoformat())
    c.execute('INSERT INTO outbox(event_id,payload) VALUES(?,?)',
              (event['event_id'], json.dumps(event)))
    return order


@app.post('/buy')
def buy(p: Sale):
    check(p.sector)
    oid = f'{p.sector}-{p.key}'
    with db(name, True) as c:
        old = c.execute('SELECT * FROM orders WHERE id=?', (oid,)).fetchone()
        if old:
            if old['qty'] != p.qty:
                raise HTTPException(409, 'Key reused with different quantity')
            return dict(old)
        changed = c.execute('''UPDATE sectors SET remaining=remaining-?,version=version+1
            WHERE id=? AND remaining>=?''', (p.qty, p.sector, p.qty))
        if not changed.rowcount:
            raise HTTPException(409, 'Not enough places available')
        c.execute("INSERT INTO orders VALUES(?,?,?,?,'sold',?)",
                  (oid, p.sector, p.qty, p.price*p.qty, datetime.now(timezone.utc).isoformat()))
        return record(c, oid, 'TicketSold')


@app.post('/refund/{s}/{key}')
def refund(s: int, key: UUID):
    check(s)
    oid = f'{s}-{key}'
    with db(name, True) as c:
        row = c.execute('SELECT * FROM orders WHERE id=?', (oid,)).fetchone()
        if not row:
            raise HTTPException(404, 'Order missing')
        if row['status'] == 'refunded':
            return dict(row)
        c.execute("UPDATE orders SET status='refunded' WHERE id=?", (oid,))
        c.execute('UPDATE sectors SET remaining=remaining+?,version=version+1 WHERE id=?',
                  (row['qty'], s))
        return record(c, oid, 'TicketRefunded')


@app.get('/stats')
def stats():
    with db(name) as c:
        return dict(shard=node, sectors=[dict(r) for r in c.execute('SELECT * FROM sectors')],
                    pending=c.execute('SELECT count(*) FROM outbox WHERE sent=0').fetchone()[0],
                    voter=dict(c.execute('SELECT * FROM voter').fetchone()))


@app.get('/sector/{s}')
def detail(s: int):
    check(s)
    with db(name) as c:
        return dict(shard=node, state=dict(c.execute('SELECT * FROM sectors WHERE id=?',(s,)).fetchone()),
                    orders=[dict(r) for r in c.execute(
                        'SELECT * FROM orders WHERE sector=? ORDER BY created DESC LIMIT 30', (s,))])


# Single-decree Paxos acceptor. Durable promises survive a process restart.
@app.post('/vote')
def vote(ballot: str, price: int | None = None):
    with db(name, True) as c:
        old = dict(c.execute('SELECT * FROM voter').fetchone())
        if ballot < old['promised'] or (old['ballot'] == ballot and price not in (None, old['price'])):
            raise HTTPException(409, 'Preempted')
        if price is None:
            c.execute('UPDATE voter SET promised=?',(ballot,))
        else:
            c.execute('UPDATE voter SET promised=?,ballot=?,price=?',(ballot, ballot, price))
        return old


def relay():
    bus = redis.Redis.from_url(REDIS, socket_timeout=2, socket_connect_timeout=2)
    while True:
        try:
            with db(name) as c:
                rows = c.execute('SELECT seq,payload FROM outbox WHERE sent=0 ORDER BY seq LIMIT 100').fetchall()
            if not rows:
                time.sleep(.15)
                continue
            with bus.pipeline(transaction=False) as pipe:
                for row in rows:
                    pipe.xadd(f'tickets:{node}', {'json': row['payload']})
                pipe.execute()
            with db(name, True) as c:
                c.execute('UPDATE outbox SET sent=1 WHERE sent=0 AND seq<=?', (rows[-1]['seq'],))
        except Exception:
            logging.exception('Outbox delivery failed, retrying')
            time.sleep(2)


threading.Thread(target=relay, daemon=True).start()
