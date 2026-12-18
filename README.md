# SectorFlow

**A distributed ticket booking system for studying horizontal partitioning under concurrent load.**

SectorFlow simulates ticket sales for Almaty Open Air. The venue has 16 sectors with 120 places each, for a total capacity of 1,920. Customers can buy one to eight tickets in a single sector and refund an entire order. The default price is 15,000 KZT per ticket. The application does not process payments or assign individual seats.

The project explores a practical question for the *Data-Intensive Application Development* course. What happens when every buyer wants the same sector, and how does performance change when demand spreads across four database shards?

[Quick start](#quick-start) · [Architecture](#architecture) · [API](#api) · [Load test results](#load-test-results) · [Failure scenarios](#failure-scenarios)

## Quick start

Start Docker Desktop in Linux container mode. Open PowerShell in the directory containing [compose.yaml](compose.yaml). Docker installs the Python dependencies during the build. Port 8080 must be available.

```powershell
docker compose config --quiet
docker compose up -d --build
docker compose ps
Start-Process http://127.0.0.1:8080
```

Wait for the dashboard to show **4/4** available shards and a ticket price. Open [Swagger UI](http://127.0.0.1:8080/docs) to explore the API.

Run the smoke test while all services are available and sector 5 has at least two free places.

```powershell
docker compose exec gateway python tests/smoke.py
```

Expected output

```text
PASS routing and quorum
PASS validation, sale and idempotency
PASS refund, stream delivery and replica
```

The test refunds its purchase. The order and event history remain available for inspection.

To stop the application while keeping its data, run `docker compose down`. To start it again, run `docker compose up -d`. **Adding `-v` to the shutdown command deletes the project's named volumes**, including orders, events and voting records.

## Architecture

![SectorFlow architecture showing the gateway, four SQLite shards, Redis Streams, the worker and the read model](docs/architecture.png)

Docker Compose starts seven containers. The gateway serves the web interface and routes requests. Four independent shard services own the ticket inventory. Redis stores event streams, and a worker builds a separate SQLite database for reporting.

| Component | Technology | Responsibility |
|---|---|---|
| [Web interface](index.html) | HTML, CSS, JavaScript | Select a sector, buy or refund tickets, and compare primary and replica totals |
| [Gateway](gateway.py) | Python 3.12, FastAPI, HTTPX | Route requests, collect shard status and coordinate price agreement |
| [Shared models](common.py) | Pydantic, SQLite | Validate request data and manage database transactions |
| [Shard service](shard.py) | FastAPI, SQLite in WAL mode | Own sector inventory, record orders and publish committed events |
| [Message broker](compose.yaml) | Redis 7.4 Streams with AOF | Retain events while the worker is offline |
| [Worker](worker.py) | Python, Redis client, SQLite | Apply events to the read model and save stream positions |

## Horizontal partitioning

The gateway uses the sector number as the partition key.

```python
shard_id = sector_id % 4
```

| Shard | Sectors | Database file | Redis stream |
|---|---|---|---|
| 0 | 4, 8, 12, 16 | `shard0.sqlite` | `tickets:0` |
| 1 | 1, 5, 9, 13 | `shard1.sqlite` | `tickets:1` |
| 2 | 2, 6, 10, 14 | `shard2.sqlite` | `tickets:2` |
| 3 | 3, 7, 11, 15 | `shard3.sqlite` | `tickets:3` |

For example, sector 6 belongs to shard 2 because `6 % 4 = 2`. Buying three tickets there reduces the available inventory by three and creates a 45,000 KZT order at the default price. The order, inventory change and outgoing event share one database transaction.

Each SQLite file allows one active writer at a time. Different shards can write independently. A popular sector can still become a bottleneck even when the other three shards have spare capacity.

## Data model and transactions

The [primary schema](schema.sql) runs on every shard. The [reporting schema](replica.sql) stores the worker's read model.

| Database | Tables | Purpose |
|---|---|---|
| Each shard | `sectors`, `orders` | Sector capacity, remaining places, inventory versions and order status |
| Each shard | `outbox`, `voter` | Pending events and durable price agreement records |
| Read model | `sales`, `inventory` | Current order status and the latest observed inventory for sectors with events |
| Read model | `events`, `offsets` | Processed event IDs and the last applied Redis ID for each stream |

The inventory rule for each sector is **remaining places + tickets in active orders = capacity**. The shard starts a write transaction with `BEGIN IMMEDIATE` and checks availability in the update itself.

```sql
UPDATE sectors
SET remaining = remaining - ?, version = version + 1
WHERE id = ? AND remaining >= ?;
```

If the update affects no rows, the API returns HTTP 409. If writing the order or outbox entry fails, the transaction rolls back. A refund restores inventory only once.

The index on `orders(sector, created DESC)` supports recent-order queries. Inspect a shard's inventory, orders, outbox, query plan and SQLite integrity check with the following command.

```powershell
docker compose exec shard1 python scripts/inspect_db.py
```

## Event delivery and replication

1. A shard records a `TicketSold` or `TicketRefunded` event in its outbox when it changes an order.
2. A background relay publishes the JSON payload with Redis `XADD`. It marks the outbox entry as sent after Redis acknowledges the write.
3. The worker uses `XREAD` to resume from its saved position in each stream.
4. The worker commits the event ID, reporting updates and stream position in one transaction.

The JSON payload carries a schema version, event UUID, event type, shard number, order, sector state and UTC timestamp. Money is stored as whole KZT. The event UUID identifies the business event, while the Redis ID identifies its position in a stream.

Delivery is **at least once** under temporary failures with intact storage. A relay can publish a duplicate if it stops after publishing but before saving the acknowledgement. The worker deduplicates events by UUID. Each stream has its own ordering.

The reporting database is an **eventually consistent logical replica**. Sales can continue while the worker is offline. An empty outbox means Redis has acknowledged the messages. The worker may still have messages to process.

## Price agreement

The gateway uses a single-decree Paxos implementation to agree on one fixed concert price. Shards 0, 1 and 2 vote. Shard 3 stores tickets without voting.

On the first price request after startup, the gateway needs promises from at least two voters. It carries forward the value with the highest previously accepted ballot, or proposes the configured price if none was accepted. Two acceptances establish the price. The gateway caches that decision until it restarts.

The quorum applies only to the concert price. Each shard manages orders locally. The read model cannot take over writes if a shard fails.

## API

Base URL — [http://127.0.0.1:8080](http://127.0.0.1:8080)

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Open the dashboard |
| GET | `/api/stats` | Check shard availability, inventory, pending events and price |
| GET | `/api/sector/{s}` | Retrieve a sector and up to 30 recent orders |
| POST | `/api/buy` | Buy tickets with a client-generated UUID |
| POST | `/api/refund/{s}/{key}` | Refund the full order using its sector and original UUID |
| GET | `/api/replica` | Retrieve reported sales, revenue, inventory, offsets and recent events |

### Try a purchase and refund

Run the block in one PowerShell session. Both purchase requests use the same key. With two places available, the second request returns the original order without reducing inventory again.

```powershell
$api = 'http://127.0.0.1:8080/api'
$key = [guid]::NewGuid().ToString()
$body = @{sector=9; qty=2; key=$key} | ConvertTo-Json
Invoke-RestMethod "$api/buy" -Method Post -ContentType 'application/json' -Body $body
Invoke-RestMethod "$api/buy" -Method Post -ContentType 'application/json' -Body $body
(Invoke-RestMethod "$api/sector/9").state
Invoke-RestMethod "$api/refund/9/$key" -Method Post
```

Keys are scoped to a sector. Reusing a saved key with a different quantity returns HTTP 409. Invalid input returns 422. If a timeout leaves the purchase outcome uncertain, retry with the original key and quantity.

## Load test results

The [load generator](scripts/load.py) compares two demand patterns. **Hot** sends all purchases to sector 16 on shard 0. **Spread** cycles through all 16 sectors. Each request buys one ticket.

```powershell
docker compose exec gateway python scripts/load.py --workers 24 --count 96
docker compose exec gateway python scripts/load.py --workers 24 --count 160
```

These measurements came from local Docker runs on Windows with up to 24 concurrent requests. The script checks inventory and refunds successful purchases after each scenario. Refund time is excluded. Throughput counts completed purchase requests, including HTTP 409 responses.

| Requests | Mode | HTTP 200 | HTTP 409 | Requests/s | p50 (ms) | p95 (ms) |
|---:|---|---:|---:|---:|---:|---:|
| 96 | Hot | 96 | 0 | 60.8 | 47.8 | 1,162.3 |
| 96 | Spread | 96 | 0 | 167.3 | 86.0 | 229.5 |
| 160 | Hot | 120 | 40 | 115.7 | 41.9 | 1,035.4 |
| 160 | Spread | 160 | 0 | 205.1 | 79.4 | 233.8 |

**Equal purchase volume.** Both 96-request runs completed every purchase. Spreading demand increased throughput by 2.75× and reduced p95 latency by 80.3% in this comparison. Median latency increased from 47.8 to 86.0 ms.

**Inventory limit.** When 160 buyers requested the same 120 places, the shard accepted 120 purchases and rejected 40. Both modes passed the inventory checks.

These are individual runs on one computer. Results depend on available inventory, hardware and concurrent activity. To reproduce the counts, start with sector 16 empty of bookings and at least ten free places in every other sector. Avoid manual orders during testing.

## Failure scenarios

Run one experiment at a time. Restore the stopped services before starting the next test.

| Experiment | Stop | What to observe | Restore |
|---|---|---|---|
| Replica lag | `docker compose stop worker` | Buy a ticket. The primary count changes while the replica lags. | `docker compose start worker` |
| Broker outage | `docker compose stop redis` | Buy in sector 5. Shard 1 keeps the event with `sent = 0` until delivery succeeds. | `docker compose start redis` |
| Shard outage | `docker compose stop shard3` | Sectors 3, 7, 11 and 15 become unavailable. Sector 6 can still accept orders. | `docker compose start shard3` |
| Lost price quorum | `docker compose stop shard0 shard1` | Restart the gateway and check the price as shown below. | `docker compose start shard0 shard1` |

For the quorum experiment, run these commands after stopping shards 0 and 1. Wait for the gateway to start before querying it. The first response should show a null price. After shard 1 rejoins, two voters can confirm the stored price.

```powershell
docker compose restart gateway
Start-Sleep -Seconds 3
Invoke-RestMethod http://127.0.0.1:8080/api/stats | ConvertTo-Json -Depth 6
docker compose start shard1
Start-Sleep -Seconds 3
(Invoke-RestMethod http://127.0.0.1:8080/api/stats).price
docker compose start shard0
```

### Inspect delivery

After restoring Redis, check the latest messages for shard 1 and compare their event IDs with the outbox records.

```powershell
docker compose exec redis redis-cli PING
docker compose exec redis redis-cli --raw XREVRANGE tickets:1 + - COUNT 2
docker compose exec shard1 python scripts/inspect_db.py
docker compose logs --tail=10 worker
```

## Scope and further reading

SectorFlow is a local educational deployment. It has one gateway, one Redis instance and one worker. The system has no authentication, automatic shard failover or online resharding. Changing the shard count requires migrating data and updating routing together.

- [Docker Compose configuration](compose.yaml)
- [Integration workflow](.github/workflows/check.yml)
- [Detailed demonstration guide](docs/GUIDE_RU.md)
- [Local test notes](docs/TESTS.md)

This project builds on the original SectorFlow prototype developed with AI assistance.
