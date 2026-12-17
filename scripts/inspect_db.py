import os
import sqlite3
from pathlib import Path
path=Path(os.getenv('DATA','data')) / ('shard'+os.environ['NODE']+'.sqlite')
c=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)
for query in [
    'SELECT * FROM sectors',
    'SELECT * FROM orders ORDER BY created DESC LIMIT 5',
    'SELECT seq,sent,payload FROM outbox ORDER BY seq DESC LIMIT 2',
    'EXPLAIN QUERY PLAN SELECT * FROM orders WHERE sector=5 ORDER BY created DESC LIMIT 30',
    'PRAGMA integrity_check'
]:
    print(query)
    for row in c.execute(query):
        print(*row)
