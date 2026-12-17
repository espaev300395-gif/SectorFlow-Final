"""Exercise real sales. Refund every accepted order after timing."""
import asyncio
import argparse
import time
from uuid import uuid4
from collections import Counter
import httpx

parser=argparse.ArgumentParser()
parser.add_argument('--local', action='store_true')
parser.add_argument('--workers', type=int, default=24)
parser.add_argument('--count', type=int, default=160)
args=parser.parse_args()
assert 1<=args.workers<=80 and 1<=args.count<=5000


async def run(mode):
    port=8080 if args.local else 8000
    async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{port}/api/',trust_env=False,timeout=25) as c:
        async def inventory():
            nodes=(await c.get('stats')).raise_for_status().json()['nodes']
            return {s['id']:s['remaining'] for n in nodes for s in n['sectors']}
        before=await inventory()
        sem=asyncio.Semaphore(args.workers)
        elapsed=[]
        accepted=[]
        results=Counter()
        async def send(i):
            s=16 if mode=='hot' else 1+i%16
            p=dict(sector=s,key=str(uuid4()),qty=1)
            async with sem:
                start=time.perf_counter()
                for attempt in range(3):
                    try:
                        r=await c.post('buy',json=p)
                        if r.status_code in (200,409):
                            break
                    except httpx.TransportError:
                        pass
                    await asyncio.sleep(.25)
                else:
                    raise RuntimeError(f'Unknown order state: {p}')
                elapsed.append((time.perf_counter()-start)*1000)
                results[r.status_code]+=1
                if r.status_code==200:
                    accepted.append(p)
        async def revert(p):
            async with sem:
                (await c.post(f"refund/{p['sector']}/{p['key']}")).raise_for_status()
        start=time.perf_counter()
        errors=await asyncio.gather(*(send(i) for i in range(args.count)),return_exceptions=True)
        duration=time.perf_counter()-start
        try:
            for err in errors:
                if err:
                    raise err
            elapsed.sort()
            print(mode,dict(results),f'{len(elapsed)/duration:.1f} req/s',
                  f'p50={elapsed[len(elapsed)//2]:.1f}ms p95={elapsed[int(.95*len(elapsed))]:.1f}ms')
            after=await inventory()
            sold=Counter(p['sector'] for p in accepted)
            attempts=Counter(16 if mode=='hot' else 1+i%16 for i in range(args.count))
            for s,v in before.items():
                assert sold[s]==min(attempts[s],v) and after[s]==v-sold[s]>=0, (s,v,sold[s],after[s])
        finally:
            await asyncio.gather(*(revert(p) for p in accepted))
        assert await inventory()==before
        print('PASS no oversell, inventory restored')


for mode in ('hot','spread'):
    asyncio.run(run(mode))
