# SectorFlow verification notes

## English edition · 18 December 2026

Verified with Python 3.12, Redis 6.2.14 with AOF, Chromium and separate Linux processes. The dashboard purchase and refund were tested in Chromium. The mobile check confirmed that the page fits a 375 px viewport. The restart check recovered 10 active tickets and 150,000 KZT in both the primary counts and reporting totals. Docker Compose and GitHub Actions were not run for this translation. Compose targets Redis 7.4.

~~~text
PASS cold gateway needs 2 out of 3 voters
PASS browser desktop, refund, mobile width
PASS routing and quorum
PASS validation, sale and idempotency
PASS refund, stream delivery and replica
PASS worker lag and catch-up
PASS duplicate event
PASS broker delay and outbox recovery
PASS isolated partition outage
PASS four orders, 10 tickets 150000 KZT
hot {200: 120, 409: 40} 140.5 req/s p50=50.9ms p95=737.4ms
PASS no oversell, inventory restored
spread {200: 160} 228.6 req/s p50=45.1ms p95=345.7ms
PASS no oversell, inventory restored
hot {200: 96} 177.2 req/s p50=50.9ms p95=393.8ms
PASS no oversell, inventory restored
spread {200: 96} 205.8 req/s p50=70.0ms p95=179.9ms
PASS no oversell, inventory restored
hot {200: 120, 409: 380} 240.3 req/s p50=112.9ms p95=570.1ms
PASS no oversell, inventory restored
spread {200: 500} 209.1 req/s p50=166.5ms p95=265.8ms
PASS no oversell, inventory restored
hot {200: 120, 409: 880} 201.4 req/s p50=181.1ms p95=644.7ms
PASS no oversell, inventory restored
spread {200: 1000} 152.2 req/s p50=307.2ms p95=504.1ms
PASS no oversell, inventory restored
PASS full restart, 10 tickets and 150000
~~~

The runs used 24 clients for 160 and 96 requests, 40 for 500, and 50 for 1,000. Hot targets one sector of 120 places. Spread distributes bookings across all sectors. Throughput counts rejected requests too. The measurements are individual local observations, not production capacity estimates.

## Original baseline · 16 December 2026

Original Linux run with Python 3.12, the pinned dependencies, Redis 6.2.14 with AOF, Chromium and fresh databases. The Compose YAML was checked structurally.

~~~
PASS cold gateway needs 2 out of 3 voters
PASS routing and quorum
PASS validation, sale and idempotency
PASS refund, stream delivery and replica
PASS browser
PASS worker lag and catch-up
PASS duplicate event
PASS broker delay and outbox recovery
PASS isolated partition outage
hot {200: 120, 409: 40} 115.5 req/s p50=122.0ms p95=464.1ms
PASS no oversell, inventory restored
spread {200: 160} 193.7 req/s p50=91.7ms p95=201.7ms
PASS no oversell, inventory restored
EXPLAIN QUERY PLAN SELECT * FROM orders WHERE sector=5 ORDER BY created DESC LIMIT 30
5 0 62 SEARCH orders USING INDEX by_sector (sector=?)
PRAGMA integrity_check
ok
~~~

The baseline used 24 concurrent clients and 160 attempts per mode. Refunds ran after timing. The Windows results in the README came from separate runs.

## Reproduce locally without Docker

Use Linux, Python 3.12 and a dedicated local Redis server. Start with a fresh project directory, no data folder and free ports 6379, 8080 and 8100–8103. Run the commands in one terminal from the repository root. Never run these failure tests against a shared broker.

~~~bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
mkdir data
redis-server --bind 127.0.0.1 --dir "$PWD/data" --appendonly yes --appendfsync always --daemonize yes --pidfile "$PWD/data/redis.pid"
python dev.py > data/dev.log 2>&1 &
runner=$!
sleep 5
python tests/quorum.py
python tests/smoke.py --local
python tests/failures.py
python scripts/load.py --local
NODE=1 python scripts/inspect_db.py
~~~

Run quorum.py before opening the interface or making a stats or buy request. The gateway must still have an empty price cache. The failures script uses PIDs from data to pause the local processes. Use it only with the fresh local dev.py instance and its private Redis. For Docker use the manual failure scenarios in the demo guide.

To repeat the browser check, select sector 6, buy two tickets, verify the order and the new replica count, then refund the order. Return all test tickets before running failure checks.

Stop the local demo in the same terminal once the checks finish.

~~~bash
kill -INT "$runner"
redis-cli -p 6379 shutdown
~~~
