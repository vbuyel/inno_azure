-- Fetch last watermark for a table; params: (table_name).
SELECT last_watermark FROM etl_watermarks WHERE table_name = ?
