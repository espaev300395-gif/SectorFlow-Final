# SectorFlow demo and defense guide

**Course topic 6 · Horizontal partitioning**

SectorFlow sells general admission tickets for a single concert. A buyer selects a sector and a quantity. A ticket reserves space in that sector without assigning a seat. The venue has 1,920 places across 16 sectors. Each order contains one to eight tickets, and a refund reverses the whole order. The default price is 15,000 KZT. No money changes hands.

![Booking two tickets in sector 6](demo.png)

## 1. Prepare the Windows demo

Use Docker Desktop with Linux containers, a browser and PowerShell. The Python runtime and Redis run in containers. Allow time to download the images before the exam.

Open the directory containing compose.yaml in File Explorer. Type powershell in the address bar and press Enter. Run each command in that directory.

~~~powershell
Get-Location
Get-ChildItem
docker version
docker compose version
docker compose config --quiet
$LASTEXITCODE
~~~

Look for both Client and Server in the Docker output. A valid Compose configuration normally produces no output and returns 0.

### Start the application

~~~powershell
docker compose up -d --build
docker compose ps
docker compose logs --tail=25 gateway worker
Start-Process http://127.0.0.1:8080
~~~

The build flag rebuilds the application images. Detached mode leaves the containers running in the background. Expect gateway, shard0 through shard3, redis and worker. Wait until the page displays 4/4 shards and a price.

### Open the supporting views

~~~powershell
Start-Process http://127.0.0.1:8080/docs
Start-Process http://127.0.0.1:8080/api/stats
Start-Process http://127.0.0.1:8080/api/replica
Start-Process .\docs\architecture.png
docker compose exec gateway python tests/smoke.py
~~~

Swagger UI lets you try requests. The stats endpoint reports shard inventory, pending events and voter state. The replica endpoint reports sales, revenue, recent events and stream positions. Refresh these JSON pages manually. The smoke test needs two free places in sector 5 and no competing orders. It should print three PASS lines. Its refund restores available inventory while preserving the order history.

## 2. Explain the architecture in one minute

![SectorFlow data flow](architecture.png)

The browser sends HTTP requests to the gateway. For a purchase, the gateway calculates the sector number modulo four. The selected shard checks its own inventory, creates the order and records an outgoing event in one SQL transaction. It can acknowledge the purchase as soon as that transaction commits. A background relay sends the event to Redis Streams. The worker reads each stream and updates a separate reporting database. Sales can continue when reporting falls behind. Three of the four shard services also vote to establish one price for the concert.

| Shard | Sectors | Volume | Stream |
|---|---|---|---|
| shard0 | 4, 8, 12, 16 | db0 | tickets:0 |
| shard1 | 1, 5, 9, 13 | db1 | tickets:1 |
| shard2 | 2, 6, 10, 14 | db2 | tickets:2 |
| shard3 | 3, 7, 11, 15 | db3 | tickets:3 |

The partition key is the sector number. For example, 5 and 13 both leave remainder 1 when divided by four. Each shard owns different rows with the same schema. This is horizontal partitioning. Splitting columns across tables would be vertical partitioning.

Using the sector as the key keeps all requests for the same inventory under one writer. Random order IDs would scatter related purchases and require coordination around the remaining places. The tradeoff is that one popular sector can overload its shard.

## 3. Live demonstration

### Step 1. Trace a purchase

Choose sector 05 and quantity 2. Show the route 5 % 4 = 1. Click **Buy tickets**. With an initial 120 places, 118 remain. At the default price the total is 30,000 KZT. The primary count increases by two and the replica catches up. Expand the TicketSold event.

~~~powershell
Invoke-RestMethod http://127.0.0.1:8080/api/sector/5 | ConvertTo-Json -Depth 6
docker compose exec shard1 python scripts/inspect_db.py
docker compose exec shard2 python scripts/inspect_db.py
~~~

Find shard 1, the new order and its sold status. Shard 1 contains sectors 1, 5, 9 and 13. Shard 2 has no sector 5. The inspection script opens the database in read-only mode. It prints the last five orders, two recent events, an execution plan and an integrity check. SEARCH orders USING INDEX by_sector indicates an indexed lookup. The same example query uses sector 5 on every shard to illustrate the plan.

### Step 2. Inspect the broker

~~~powershell
docker compose exec redis redis-cli PING
docker compose exec redis redis-cli --scan
docker compose exec redis redis-cli XLEN tickets:1
docker compose exec redis redis-cli --raw XREVRANGE tickets:1 + - COUNT 2
docker compose logs --tail=12 worker
~~~

PING should return PONG. Streams appear when they receive their first message. XLEN includes previous events. XREVRANGE returns the most recent entries first. Match the event_id to the outbox. The Redis ID records a position in the stream. A repeated publication can have a new Redis ID while retaining the original event UUID.

Click **Refund** next to your order and repeat XREVRANGE. TicketRefunded restores the places. The order remains in the history with status refunded.

### Step 3. Simulate a lost response

Keep the same PowerShell session and reuse the generated key.

~~~powershell
$api = 'http://127.0.0.1:8080/api'
$key = [guid]::NewGuid().ToString()
$body = @{sector=9; qty=2; key=$key} | ConvertTo-Json
Invoke-RestMethod "$api/buy" -Method Post -ContentType 'application/json' -Body $body
Invoke-RestMethod "$api/buy" -Method Post -ContentType 'application/json' -Body $body
(Invoke-RestMethod "$api/sector/9").state
Invoke-RestMethod "$api/refund/9/$key" -Method Post
Invoke-RestMethod "$api/refund/9/$key" -Method Post
(Invoke-RestMethod "$api/sector/9").state
~~~

Both purchases should return the same order ID. Inventory decreases once and the two refunds restore it once. The version rises by two in total. Keys are scoped to a sector. Changing the quantity with an already saved key returns HTTP 409. Use a fresh key for a new purchase.

### Step 4. Demonstrate replica lag

~~~powershell
docker compose stop worker
~~~

Buy one ticket in sector 6. The primary count increases while the replica count stays unchanged. Pending outbox events may already be zero because the relay can still reach Redis.

~~~powershell
docker compose exec redis redis-cli --raw XREVRANGE tickets:2 + - COUNT 1
docker compose start worker
docker compose logs --tail=10 worker
~~~

Wait for the counts to agree and refund the ticket. The worker resumes from its stored position. Once updates stop and delivery recovers, the two views converge. This is eventual consistency.

### Step 5. Interrupt event delivery

~~~powershell
docker compose stop redis
~~~

Buy one ticket in sector 5. The sale commits and the outbox retains a record with sent = 0.

~~~powershell
docker compose exec shard1 python scripts/inspect_db.py
docker compose logs --tail=15 shard1
docker compose start redis
~~~

The relay should log a connection failure during the outage. After Redis restarts, repeat the inspection and check that the same event now has sent = 1. Verify the replica and refund the ticket. When the worker stops, the event waits in Redis. When the broker stops, it waits in the shard's outbox.

### Step 6. Stop one partition

~~~powershell
docker compose stop shard3
~~~

The page should show 3/4 shards. Sectors 3, 7, 11 and 15 become unavailable. Buy and refund one ticket in sector 6. The application hides incomplete primary totals. The replica does not accept replacement writes.

~~~powershell
docker compose start shard3
docker compose ps
~~~

Wait for all four nodes to respond. Shard 3 reads its existing volume.

### Step 7. Compare a hot partition with distributed demand

Restore all services and ensure sector 16 has 120 free places. Leave at least ten free places in each other sector. Avoid manual purchases during the run.

~~~powershell
docker compose exec gateway python scripts/load.py --workers 24 --count 160
docker compose exec gateway python scripts/load.py --workers 24 --count 96
~~~

Hot sends every purchase to sector 16. With 160 attempts and 120 free places, expect 120 successes and 40 HTTP 409 responses. Spread sends ten attempts to each sector. The generator checks every remaining count, refunds accepted orders and compares the final inventory with the initial snapshot.

The second run gives both modes enough inventory to complete all 96 purchases. Compare throughput, median latency and p95. Throughput includes HTTP 409 responses. Latency excludes the time a task waits for a free client slot. Refunds are outside the timed section. Different rejection rates, caching and shared laptop resources limit conclusions about scaling. Repeat the runs before drawing broader conclusions.

### Step 8. Demonstrate the price quorum

The gateway caches the price. Restart it so a new round is required.

~~~powershell
docker compose stop shard0 shard1
docker compose restart gateway
Start-Sleep -Seconds 3
Invoke-RestMethod http://127.0.0.1:8080/api/stats | ConvertTo-Json -Depth 6
~~~

Only voter 2 is available. Shard 3 does not vote. The top-level price should be null even if the remaining voter remembers 15,000 KZT.

~~~powershell
docker compose start shard1
Start-Sleep -Seconds 3
Invoke-RestMethod http://127.0.0.1:8080/api/stats | ConvertTo-Json -Depth 6
docker compose start shard0
docker compose ps
~~~

With voters 1 and 2 available, the gateway can establish the price. Compare their ballot and price fields.

In this single-decree Paxos implementation, each voter records the highest promised ballot and its last accepted proposal. The proposer obtains promises from at least two voters, then carries forward the value attached to the highest accepted ballot among those replies. If none exists, it uses the configured price. Two acceptances establish a decision. Any two majorities intersect. The protocol assumes persistent voter storage, fixed identities and trusted participants. It decides one concert price. It does not replicate orders.

## 4. Stop and resume

~~~powershell
docker compose up -d
docker compose ps
docker compose down
~~~

The first command restores stopped services. The last removes containers and the network while retaining named volumes. Compare the sold and revenue fields of the replica before and after a new startup. Use docker compose up -d --build after changing the code. Follow logs with docker compose logs -f worker shard1. Press Ctrl+C to leave log view.

**Data loss warning.** Running docker compose down -v removes the project's named volumes, including orders, votes, messages and stream positions. Only use it for an intentional full reset. Removing individual volumes can leave the stores inconsistent.

## 5. Code walkthrough and defense questions

### From an HTTP request to SQL

In common.py, Purchase validates the sector, quantity and UUID. Sale also includes a price supplied by the gateway. In gateway.py, buy routes one request to the owner of the sector. A timeout can leave the outcome unknown. Retrying with the original key lets the caller recover the existing order.

In shard.py, check rejects a request sent to the wrong shard. The order ID combines the sector number and UUID. If no order exists, buy performs a conditional update.

~~~sql
UPDATE sectors
SET remaining = remaining - ?, version = version + 1
WHERE id = ? AND remaining >= ?;
~~~

For two tickets in sector 5 the bound parameters are 2, 5 and 2. With one place remaining, the update changes zero rows and the API returns HTTP 409. On success the code inserts the order and record writes the outgoing event.

The db context manager in common.py uses BEGIN IMMEDIATE for writes. SQLite allows one active writer per file. A competing writer waits up to the connection timeout. A successful operation commits. An exception rolls back the entire local transaction, including an inventory change made before an outbox failure. WAL permits readers to continue while a write is in progress. Separate files allow independent writers on different shards.

### Tables and guarantees

| Table | Key and role |
|---|---|
| sectors | id identifies a sector. Capacity is fixed. Remaining places must stay between zero and capacity. Each change increments version. |
| orders | id uniquely identifies an order. The sector column references sectors.id. Quantity, total, status and creation time describe the purchase. |
| outbox | seq orders events within the shard. event_id is unique. payload contains JSON. sent tracks delivery acknowledgement. |
| voter | A single slot stores the promised ballot, accepted ballot and accepted price. |
| sales | One row per order. Only orders with status sold contribute to reported revenue. |
| inventory | Latest reported state of sectors that have emitted events. Untouched sectors have no row yet. |
| events | Unique event IDs, payloads and the local order of processing. |
| offsets | Last applied Redis ID for each stream. |

For each sector, remaining places plus the sum of active ticket quantities must equal capacity. Amounts use whole KZT to avoid floating point rounding. Times use UTC in ISO 8601 format. The by_sector index supports recent-order queries. The partial pending index covers unsent events. Indexes consume storage and add work to writes.

### Events, formats and replay

Version 1 carries v, event_id, type, shard, order, state and at. The order includes its ID, sector, quantity, total, status and creation time. The state includes capacity, remaining places and version. The relay sends JSON in a Redis field named json. The worker parses this field with json.loads. An old consumer can ignore new optional fields. Deploy support for an incompatible version before publishing it. An unknown version currently blocks the affected batch until the problem is corrected.

The relay reads up to 100 pending events by sequence and publishes them with XADD. A crash between publication and the sent update can cause a duplicate. The worker stores the processed event ID, new rows and cursor in one transaction. If it crashes before committing, it reads the batch again. UUID deduplication prevents repeated revenue under at-least-once delivery, assuming intact storage and eventual service recovery.

One relay per shard and a single worker preserve local stream order. Events across shards have no global ordering. The dashboard displays application order in the read model. Adding parallel workers requires coordination over stream ownership and cursors.

### Replication and scaling

The worker copies selected order and inventory data through asynchronous logical replication. The read model supports reporting. It cannot automatically replace a lost primary. Redis AOF persists writes to disk. It does not provide a second server. All containers in the demo share one physical computer.

A popular sector, the single gateway, the broker and the worker can become bottlenecks. The stats endpoint combines parallel requests without a single transactional snapshot across files. A larger deployment would need redundant services, primary backups, lag monitoring and retention policies. Dividing a popular sector into rows could distribute writes further, at the cost of coordinating bookings that span rows.

**Can we change the shard count from four to five?** Sector 9 would move from shard 1 to shard 4 by calculation while its existing data would remain on shard 1. A migration would need a routing map, data transfer, replay of concurrent updates, verification of versions and counts, and a controlled switch to a single new owner.

**Why use local transactions?** Each order belongs to a single sector. A shopping cart spanning multiple sectors would need a reservation protocol with confirmation and compensation on failure.

**Why Redis Streams?** A durable log and explicit cursors allow the worker to recover messages after downtime. A transient notification alone cannot provide that replay.

**Why SQLite?** Separate files make ownership and SQL behavior easy to inspect on one laptop. High write contention within a partition or strict availability requirements would justify stronger database infrastructure and primary replication.

## 6. Match the demonstration to the exam rubric

| Points | Criterion | Evidence |
|---:|---|---|
| 10 | Architecture and foundations | Trace a purchase on the diagram and explain latency and partial failure. |
| 15 | Models, queries and storage | Show foreign keys, checks, WAL, the inspection script and index plan. |
| 5 | Encoding and formats | Match the event UUID in the dashboard and Redis JSON. |
| 10 | Replication and partitioning | Show sector ownership, stop the worker and observe convergence. |
| 15 | Transactions and consistency | Explain the conditional update, rollback, idempotency and price quorum. |
| 10 | Distributed systems | Stop a shard and complete a purchase on another. |
| 15 | Event-driven architecture | Show both event types, the outbox, replay and delivery acknowledgement. |
| 10 | Implementation | Buy, refund, test limits and run concurrent requests. |
| 10 | Technical explanation | Discuss limitations and make a small change during the defense. |

### Possible live changes

- To show five recent orders, change LIMIT 30 to LIMIT 5 in detail in shard.py. Update the Latest 30 label in index.html, rebuild and reload.
- To limit purchases to six tickets, change le=8 in Purchase and the quantity loop in index.html. Update the SQL check for new installations. Existing tables require a migration because CREATE TABLE IF NOT EXISTS leaves them unchanged. Test quantity 7 through Swagger and expect 422.
- Compare four and 24 concurrent clients with 96 requests. Record p95 and completed purchases for each run.

## 7. Git and submission

Run git status and git log -1 --oneline from the repository root. Check that the instructor can access the correct branch. Each participant should contribute, explain the whole system and submit the work in Canvas by the deadline. Follow course rules for AI assistance. The original SectorFlow prototype was developed with AI assistance.

## 8. Troubleshooting

| Symptom | Action |
|---|---|
| No configuration file | Open PowerShell in the directory containing compose.yaml. |
| Cannot connect to Docker | Start Docker Desktop and wait for the Server section in docker version. |
| Port 8080 is allocated | Check docker ps --filter "publish=8080". Stop the conflicting demo if appropriate, or change the host binding to 127.0.0.1:8088:8000 and use port 8088 in the browser. |
| Dashboard shows Disconnected | Open the HTTP address instead of opening index.html directly. Check docker compose ps -a and docker compose logs --tail=50 gateway. |
| Price unavailable | Restore at least two of shards 0, 1 and 2, then refresh stats. |
| Reporting falls behind | Inspect docker compose logs --tail=30 worker redis and start any stopped services. |
| HTTP 409 | Check free places and whether the order key was used with a different quantity. |
| HTTP 422 | Check the sector, quantity and UUID. |
| Connection lost after purchase | Click Retry with the same key before refreshing. The page keeps the pending key in memory. |
| Load test counts differ | Check inventory, competing orders, client count and request count. |

**Closing statement.** Each sector has one inventory owner. Retrying the same purchase does not reserve tickets twice. When 160 buyers competed for 120 places, the service sold 120 and rejected 40. A shard outage affected its own sectors. During a reporting outage, sales continued and the worker caught up after recovery. Reporting lag and concentrated demand remain the main tradeoffs.
