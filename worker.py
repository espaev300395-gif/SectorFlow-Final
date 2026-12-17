import time
import json
import logging
import redis
from common import REDIS, db, initialize

initialize('replica','replica.sql')
bus = redis.Redis.from_url(REDIS, decode_responses=True, socket_connect_timeout=2, socket_timeout=4)


def apply(batch):
    # The offset commits with all derived rows. Replays cannot double-count revenue.
    with db('replica', True) as c:
        for stream, entries in batch:
            for cursor, fields in entries:
                raw = fields['json']
                e = json.loads(raw)
                if e['v'] != 1 or stream != f"tickets:{e['shard']}":
                    raise ValueError('Unexpected schema or stream')
                if c.execute('INSERT OR IGNORE INTO events(id,payload) VALUES(?,?)',
                             (e['event_id'],raw)).rowcount:
                    s, o = e['state'], e['order']
                    c.execute('INSERT OR REPLACE INTO inventory VALUES(:id,:remaining,:version)', s)
                    c.execute('INSERT OR REPLACE INTO sales VALUES(:id,:sector,:qty,:total,:status)',o)
                c.execute('INSERT OR REPLACE INTO offsets VALUES(?,?)',(stream,cursor))


if __name__ == '__main__':
    while True:
        try:
            with db('replica') as con:
                offsets = {f'tickets:{i}':'0-0' for i in range(4)}
                offsets.update(dict(con.execute('SELECT * FROM offsets')))
            batch = bus.xread(offsets, count=200, block=1000)
            if batch:
                apply(batch)
                print('Projected',sum(len(entries) for _,entries in batch),flush=True)
        except Exception:
            logging.exception('Projection paused, retry in 2s')
            time.sleep(2)
