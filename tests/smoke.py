"""Run against a quiet, running system with at least 2 free seats in sector 5."""
import time
from uuid import uuid4
import httpx

c = httpx.Client(base_url='http://127.0.0.1:8000/api/',trust_env=False,timeout=15)
if __name__=='__main__':
    import sys
    if '--local' in sys.argv:
        c.base_url='http://127.0.0.1:8080/api/'
    stats=c.get('stats').json()
    assert stats['price'] and len(stats['nodes'])==4
    assert sorted(t['id'] for n in stats['nodes'] for t in n['sectors'])==list(range(1,17))
    assert all(t['id']%4==n['shard'] for n in stats['nodes'] for t in n['sectors'])
    print('PASS routing and quorum')
    def state():
        return c.get('sector/5').json()['state']
    before=state()
    p=dict(sector=5,qty=2,key=str(uuid4()))
    assert c.post('buy',json={**p,'qty':0}).status_code==422
    order=c.post('buy',json=p).raise_for_status().json()
    assert order['total']==2*stats['price']
    assert c.post('buy',json=p).json()==order
    assert c.post('buy',json={**p,'qty':1}).status_code==409
    assert state()['remaining']==before['remaining']-2
    print('PASS validation, sale and idempotency')
    for _ in range(2):
        assert c.post('refund/5/'+p['key']).json()['status']=='refunded'
    after=state()
    assert after['remaining']==before['remaining'] and after['version']==before['version']+2
    for _ in range(60):
        replica=c.get('replica').json()
        if any(r['sector']==5 and r['version']==after['version'] and r['remaining']==after['remaining']
               for r in replica['inventory']):
            break
        time.sleep(.2)
    else:
        raise AssertionError('Replica did not catch up')
    assert sum(e['order']['id']==order['id'] for e in replica['events'])==2
    print('PASS refund, stream delivery and replica')
