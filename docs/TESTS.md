# Протокол проверки SectorFlow

16 декабря 2026. Локальные процессы Linux, Python 3.12, пакеты requirements.txt, Redis 6.2.14 с AOF, Chromium. Полный прогон в отдельной папке с пустыми базами. Docker CLI в среде отсутствовал. Compose YAML проверен структурно. Сборка образа, Redis 7.4 в контейнере, GitHub Actions и команды Windows требуют проверки в целевой среде.

## Фактический вывод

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

Один прогон, 24 одновременных клиента, по 160 попыток в каждом режиме. Тест выполняет возвраты после измерения. Время и производительность зависят от среды. Обе проверки не доказывают готовность системы к промышленной нагрузке.

## Повтор локальной проверки без Docker

Дополнительный вариант для Linux. Нужны Python 3.12 и установленный redis-server. Используйте пустой каталог данных и свободные порты 6379, 8080, 8100–8103. Не подключайте внешний или общий Redis. Все команды выполняются из корня проекта в одном терминале.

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

quorum.py нужно запускать до первого запроса к stats или buy и до открытия страницы, пока у шлюза нет цены. failures.py временно приостанавливает собственные локальные процессы по PID из data, поэтому применяйте только со свежим dev.py и выделенным Redis в той же среде. Для Docker используйте сценарии из руководства. Браузерная проверка проведена отдельно через Playwright — сектор 6, два билета, появление заказа, возврат, отсутствие горизонтальной прокрутки при ширине 375 px. После запуска вручную верните все билеты перед тестами отказов.

Для остановки локальной проверки в том же терминале выполните следующие команды.

~~~bash
kill -INT "$runner"
redis-cli -p 6379 shutdown
~~~
