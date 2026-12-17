"""Linux only, dev.py + private local Redis. Never target a shared broker."""
import os
import signal
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4
import httpx
import redis

c=httpx.Client(base_url='http://127.0.0.1:8080/api/', timeout=20,trust_env=False)
bus=redis.Redis(decode_responses=True)


@contextmanager
def paused(service):
    pid=int(Path('data',service+'.pid').read_text())
    os.kill(pid,signal.SIGSTOP)
    try:
        yield
    finally:
        os.kill(pid,signal.SIGCONT)


def wait(predicate):
    for _ in range(100):
        if predicate():
            return
        time.sleep(.15)
    raise AssertionError('Did not converge')


def replica():
    return c.get('replica').raise_for_status().json()


def sell(s):
    return c.post('buy',json=dict(sector=s,key=str(uuid4()),qty=1)).raise_for_status().json()


def refund(o):
    c.post('refund/'+o['id'].replace('-','/',1)).raise_for_status()


def backlog():
    return c.get('stats').json()['nodes'][1]['pending']


assert c.get('stats').json()['price']
def caught_up():
    nodes=c.get('stats').json()['nodes']
    r=replica()
    versions={t['sector']:t['version'] for t in r['inventory']}
    return r['sold']==0 and all(versions.get(s['id'],0)==s['version']
                                 for n in nodes for s in n['sectors'])


wait(caught_up)
with paused('worker'):
    order=sell(5)
    wait(lambda:backlog()==0)
    assert replica()['sold']==0
wait(lambda:replica()['sold']==1)
print('PASS worker lag and catch-up')
raw=bus.xrevrange('tickets:1',count=1)[0][1]
cursor=bus.xadd('tickets:1',raw)
wait(lambda:replica()['offsets']['tickets:1']==cursor)
assert sum(e['order']['id']==order['id'] for e in replica()['events'])==1
print('PASS duplicate event')
refund(order)
wait(lambda:replica()['sold']==0)
with paused('redis'):
    order=sell(5)
    assert backlog()>=1
    assert replica()['sold']==0
wait(lambda:replica()['sold']==1)
refund(order)
wait(lambda:replica()['sold']==0)
print('PASS broker delay and outbox recovery')
with paused('shard3'):
    assert c.get('stats').json()['nodes'][3]['offline']
    order=sell(6)
    refund(order)
print('PASS isolated partition outage')
