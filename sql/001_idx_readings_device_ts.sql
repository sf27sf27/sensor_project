-- Composite index used by GET /readings/latest (see LATEST_PER_DEVICE_SQL in
-- lib/server/query.py). Without it, that endpoint scans the whole readings table.
-- CONCURRENTLY builds it without blocking sensor writes; run it outside a transaction.
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_readings_device_ts
    ON sensor_project.readings (device_id, ts_utc DESC);
