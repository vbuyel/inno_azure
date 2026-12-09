"""Azure Synapse Dedicated SQL Pool DDL scripts and local mock validator."""

from warehouse.ddl_loader import DDL_ROOT, list_ddl_scripts, load_ddl

__all__ = ["DDL_ROOT", "list_ddl_scripts", "load_ddl"]
