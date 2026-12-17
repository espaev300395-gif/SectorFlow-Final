# SectorFlow · Partitioning

Демонстрационная продажа билетов на Almaty Open Air. Один концерт, 16 секторов, 4 физических шарда, отдельные потоки Redis и асинхронная проекция. Денежных операций нет. Только локальный стенд без авторизации.

## Быстрый старт на Windows

1. Скачайте репозиторий или клонируйте его. Запустите Docker Desktop в режиме Linux containers и дождитесь готовности движка.
2. Откройте папку с compose.yaml. В адресной строке проводника наберите powershell и нажмите Enter.
3. Запустите по очереди.

~~~powershell
docker compose config --quiet
docker compose up -d --build
docker compose ps
Start-Process http://127.0.0.1:8080
~~~

Дождитесь 4/4 узлов и цены. [Интерфейс](http://127.0.0.1:8080) · [Swagger](http://127.0.0.1:8080/docs) · [Узлы](http://127.0.0.1:8080/api/stats) · [Реплика](http://127.0.0.1:8080/api/replica).

~~~powershell
docker compose exec gateway python tests/smoke.py
docker compose exec gateway python scripts/load.py
docker compose down
~~~

Тесты создают заказы и оформляют возвраты. Для исходных цифр запускайте их при свободных секторах, без параллельных ручных изменений. История остаётся в томах. Подробнее в [инструкции к защите](docs/GUIDE_RU.md) и [протоколе проверки](docs/TESTS.md).

![Схема системы](docs/architecture.png)

## Карта репозитория

- gateway.py — публичное API, выбор узла, инициатор голосования.
- shard.py — один владелец записи на раздел, HTTP, транзакции, голосующий узел, доставка Outbox.
- common.py — модели, соединения, транзакции. schema.sql — схема каждого шарда.
- worker.py и replica.sql — чтение четырёх потоков и обновление проекции.
- index.html — автономный интерфейс без CDN. Dockerfile и compose.yaml — запуск семи контейнеров.
- tests, scripts, .github/workflows — проверки, нагрузка, просмотр SQL и автоматизация.
- docs/architecture.dot — редактируемая схема Graphviz. docs/architecture.png — готовая иллюстрация.

## Происхождение проекта

В основе проекта лежит первая рабочая версия SectorFlow, подготовленная с помощью ИИ.
