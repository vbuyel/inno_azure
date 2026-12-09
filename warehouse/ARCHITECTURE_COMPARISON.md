# Сравнение архитектур: Локальный DWH (SQLite Mock) vs Azure Synapse Dedicated SQL Pool vs Microsoft Fabric Warehouse

Документ сопоставляет локальную mock-реализацию хранилища данных в этом репозитории (`warehouse/`) с промышленными облачными DWH-архитектурами Microsoft — **Azure Synapse Analytics (Dedicated SQL Pool)** и **Microsoft Fabric Data Warehouse**.

---

## 1. Сводная архитектурная матрица

| Критерий | Локальный DWH (SQLite Mock) | Azure Synapse Dedicated SQL Pool | Microsoft Fabric Warehouse |
| :--- | :--- | :--- | :--- |
| **Модель вычислений** | Один процесс (embedded, single-node) | MPP (Massively Parallel Processing), 60 фиксированных дистрибуций, Control + Compute узлы | Serverless распределённый движок (Polaris) с полным разделением Compute и Storage |
| **Формат хранения** | Локальный файл B-Tree (row-store, страницы 4 KB) | Проприетарное колоночное хранение **Clustered Columnstore Index (CCI)** на Azure Storage | Открытый формат **Delta Lake (Parquet)** в **OneLake** с оптимизацией **V-Order** |
| **Распределение данных** | Нет (единый файл) | Явное в DDL: `HASH(col)`, `REPLICATE`, `ROUND_ROBIN` | Автоматическое (не требует `DISTRIBUTION` в DDL) |
| **Индексация** | B-Tree и покрывающие (covering) составные индексы | `CLUSTERED COLUMNSTORE INDEX` (по умолчанию), `HEAP` для staging, `CLUSTERED`/`NONCLUSTERED INDEX` для точечных чтений | Автоматическая (Delta Parquet min/max статистики, V-Order, data skipping; ручные B-Tree индексы не требуются) |
| **Партиционирование** | Не поддерживается нативно | Явное `PARTITION (col RANGE RIGHT FOR VALUES (...))` — важно избегать пере-партиционирования (<1M строк на rowgroup) | Автоматическое управление файлами Delta + Compaction / `VORDER` |
| **Ограничения (PK/FK)** | `PRIMARY KEY`, `FOREIGN KEY` (опционально) | `PRIMARY KEY NONCLUSTERED NOT ENFORCED`; **`FOREIGN KEY` не поддерживается** | `PRIMARY KEY` / `FOREIGN KEY` / `UNIQUE` поддерживаются в режиме `NOT ENFORCED` (для оптимизатора и BI-моделей) |
| **Статистика оптимизатора** | `ANALYZE` (`sqlite_stat1`) | `AUTO_CREATE_STATISTICS` + ручные `CREATE STATISTICS` на ключах join/filter | Полностью автоматическое создание и обновление статистик |
| **План выполнения** | `EXPLAIN QUERY PLAN` (`SCAN`, `SEARCH`, `USING COVERING INDEX`, `USE TEMP B-TREE`) | `EXPLAIN` (XML/текст): DMS-операции (`BroadcastMove`, `ShuffleMove`, `PartitionMove`) — главный источник узких мест | Distributed Query Plan (Polaris): сканирование Parquet-файлов, predicate pushdown, shuffle между serverless-воркерами |
| **SCD Type 1 / Type 2** | Python/SQLite `UPDATE` + `INSERT` | T-SQL `MERGE` (SCD1) и 2-шаговый `UPDATE` (expire) + `INSERT` (SCD2) или CTAS | T-SQL `MERGE` (в GA/preview) или 2-шаговый `UPDATE` + `INSERT` поверх ACID-транзакций Delta |
| **Интеграция с Lakehouse** | Нет (требует отдельной загрузки) | Через PolyBase / `COPY INTO` / External Tables (дублирование данных из ADLS в SQL Pool) | **Нативная (Zero-Copy)**: таблицы Warehouse хранятся в OneLake как Delta и сразу читаются из Spark, Power BI (Direct Lake) и Lakehouse |
| **Масштабирование и пауза** | Ограничено CPU/RAM локальной машины | Ручное/скриптовое изменение DWU (`DW100c`–`DW30000c`) с перераспределением; есть Pause/Resume | Автоматическое эластичное масштабирование в рамках Fabric Capacity (F-SKU), мгновенный старт |
| **Стоимость** | Бесплатно (локально) | Почасовая оплата DWU (пока не на паузе) + хранилище TBs | Единая модель Fabric Capacity Units (CU) + OneLake storage (как ADLS Gen2) |

---

## 2. Почему оптимизация в локальном DWH отличается от Synapse и Fabric

### Локальный SQLite Mock (`warehouse/benchmark.py`)
- SQLite — **строковое (row-store)** хранилище. Без индексов аналитический запрос по `dwh__fact_orders` выполняет полный `SCAN dwh__fact_orders`, а `GROUP BY` / `ORDER BY` строят `USE TEMP B-TREE`.
- Добавление покрывающих составных B-Tree индексов из [08_indexes.sql](sql/08_indexes.sql) переводит запросы в `SEARCH ... USING COVERING INDEX` и ускоряет агрегации в несколько раз, так как SQLite читает только нужные колонки прямо из индекса.
- **Ограничение:** эти замеры валидируют корректность логики и демонстрируют поведение B-Tree, но **не переносятся 1-в-1** на колоночные облачные MPP-движки.

### Azure Synapse Dedicated SQL Pool (`warehouse/sql/*.sql`)
- Главные рычаги производительности — не B-Tree индексы, а **архитектура распределения и колоночные сегменты**:
  1. **Устранение Data Movement (DMS):** `dwh.fact_orders` распределён по `HASH(customer_id)`, а малые справочники (`dim_date`, `dim_customer`, `dim_product`) используют `REPLICATE`. Это позволяет выполнять Star Join локально на каждом из 60 узлов без `ShuffleMove`.
  2. **Качество Rowgroups в CCI:** сжатие Columnstore максимально эффективно при ~1 048 576 строках на rowgroup на каждую дистрибуцию (итого ≥60M строк в таблице; поэтому для `stg.*` используется `HEAP` + `ROUND_ROBIN`).
  3. **Partition Pruning:** помесячное `RANGE RIGHT` партиционирование `dwh.fact_orders` по `order_date_key` отсекает ненужные партиции при фильтрации по датам.
  4. **Статистика ([07_views_and_stats.sql](sql/07_views_and_stats.sql)):** актуальные `CREATE STATISTICS` критичны, чтобы оптимизатор не выбрал `BroadcastMove` на большой таблице.

### Microsoft Fabric Data Warehouse
- Убирает большую часть ручного тюнинга Synapse:
  - **Не нужно выбирать `DISTRIBUTION`** (`HASH`/`REPLICATE`/`ROUND_ROBIN`) — Polaris динамически распределяет задачи чтения Parquet-файлов между воркерами.
  - **Нет деградации CCI delta-store** и ручного `ALTER INDEX REBUILD` — данные лежат в Delta Parquet с V-Order, оптимизированном под аналитическое чтение и Power BI **Direct Lake**.
  - **Cross-Database Queries без ETL:** можно делать `JOIN` между таблицами Warehouse и таблицами Lakehouse (созданными PySpark в `processing/`) в одном T-SQL запросе поверх OneLake.

---

## 3. Маппинг текущего проекта (`inno_azure`) на облачные платформы

| Компонент в репозитории | Локальный Mock | Azure Synapse Dedicated SQL Pool | Microsoft Fabric |
| :--- | :--- | :--- | :--- |
| `processing/` (PySpark + Delta) | Локальный Spark 3.5 + Delta Lake | Synapse Spark Pool / Azure Databricks -> ADLS Gen2 | Fabric Spark Notebook -> OneLake Lakehouse |
| `warehouse/sql/00..06` (DDL) | Транспиляция в SQLite (`mock_validator.py`) | Прямое выполнение T-SQL DDL как есть | Убрать блок `WITH (DISTRIBUTION=..., CCI, PARTITION=...)`; сохранить схемы `stg`/`dwh`/`mart` и `NOT ENFORCED` ключи |
| `warehouse/sql/etl/scd1_*.sql` | `warehouse/scd.py` (`apply_scd1_dim_product`) | `MERGE INTO dwh.dim_product` | T-SQL `MERGE` или `UPDATE` + `INSERT` |
| `warehouse/sql/etl/scd2_*.sql` | `warehouse/scd.py` (`apply_scd2_dim_customer`) | 2-шаговый `UPDATE` (expire) + `INSERT` | Тот же 2-шаговый T-SQL `UPDATE` + `INSERT` |
| `warehouse/sql/analytics/*.sql` | SQLite 3.x (поддерживает CTE и оконные функции) | Прямое выполнение T-SQL без изменений | Прямое выполнение T-SQL без изменений |
| `warehouse/sql/08_indexes.sql` | B-Tree индексы + `ANALYZE` | Опциональные `NONCLUSTERED INDEX` для точечных запросов | Не требуются (заменяются Delta V-Order и автоматическим data skipping) |

---

## 4. Рекомендации по выбору архитектуры

1. **Локальный DWH (SQLite Mock):** идеален для CI/CD, юнит-тестов DDL/SCD/аналитических запросов и разработки без облачной подписки (`AGENTS.md`).
2. **Azure Synapse Dedicated SQL Pool:** оправдан для существующих enterprise-инсталляций Azure с предсказуемой высокой нагрузкой, строгим контролем DWU и уже внедрённой инфраструктурой ADF + ADLS Gen2.
3. **Microsoft Fabric Warehouse:** предпочтителен для новых проектов (greenfield) на стеке Azure, где важны единый формат Delta/OneLake между Spark (`processing/`) и SQL DWH (`warehouse/`), отсутствие ручного тюнинга дистрибуций и режим Direct Lake для Power BI.
