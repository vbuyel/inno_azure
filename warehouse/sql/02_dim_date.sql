-- ============================================================================
-- Azure Synapse Dedicated SQL Pool: Date Dimension (dwh.dim_date)
-- Design: REPLICATE + CLUSTERED INDEX on date_key (YYYYMMDD) for zero-movement
--         broadcast joins with fact tables.
-- ============================================================================

IF OBJECT_ID(N'dwh.dim_date', N'U') IS NULL
CREATE TABLE dwh.dim_date (
    date_key          INT             NOT NULL,
    full_date         DATE            NOT NULL,
    day_of_week       TINYINT         NOT NULL,
    day_name          NVARCHAR(16)    NOT NULL,
    day_of_month      TINYINT         NOT NULL,
    day_of_year       SMALLINT        NOT NULL,
    week_of_year      TINYINT         NOT NULL,
    month_num         TINYINT         NOT NULL,
    month_name        NVARCHAR(16)    NOT NULL,
    quarter_num       TINYINT         NOT NULL,
    year_num          SMALLINT        NOT NULL,
    is_weekend        BIT             NOT NULL,
    CONSTRAINT PK_dim_date PRIMARY KEY NONCLUSTERED (date_key) NOT ENFORCED
)
WITH (
    DISTRIBUTION = REPLICATE,
    CLUSTERED INDEX (date_key)
);
