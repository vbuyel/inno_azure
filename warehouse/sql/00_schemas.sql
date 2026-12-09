-- ============================================================================
-- Azure Synapse Dedicated SQL Pool: Database Schemas
-- Layers:
--   stg  - Landing / Staging tables (HEAP, ROUND_ROBIN)
--   dwh  - Conformed Star Schema dimensions & facts
--   mart - Business-level Gold data marts aligned with Delta Gold layer
-- ============================================================================

IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = N'stg')
    EXEC(N'CREATE SCHEMA [stg]');

IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = N'dwh')
    EXEC(N'CREATE SCHEMA [dwh]');

IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = N'mart')
    EXEC(N'CREATE SCHEMA [mart]');
