# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "databricks-sdk>=0.40",
# ]
# ///
"""Phase 0 check: can a local script reach the creator_scout catalog with credentials from .env?

Run from the repository root:

    uv run --env-file .env scripts/check_databricks.py

It checks three things and exits non-zero if a required check fails:

1. Developer token: the catalog exists with the bronze, silver and gold schemas.
2. MCP service principal: it sees only the gold schema (least privilege).
3. Workspace features: which APIs the plan exposes (informational only).

Queries go through the SQL Statement Execution API, the only SQL path the MCP secret's
`sql:restricted-query` scope allows.
"""

import os
import sys
from collections.abc import Callable, Iterable
from urllib.parse import urlsplit

from databricks.sdk import WorkspaceClient
from databricks.sdk.core import Config
from databricks.sdk.service.sql import StatementParameterListItem, StatementState

REQUIRED_ENV = [
    "DATABRICKS_HOST",
    "DATABRICKS_TOKEN",
    "DATABRICKS_WAREHOUSE_ID",
    "DATABRICKS_CATALOG",
    "MCP_DATABRICKS_CLIENT_ID",
    "MCP_DATABRICKS_CLIENT_SECRET",
]
MEDALLION = {"bronze", "silver", "gold"}

# The MCP secret is scoped to read-only SQL. Phase 1 adds the Vector Search scope.
MCP_OAUTH_SCOPES = ["sql:restricted-query"]

# Parameterized: the catalog name is bound, never formatted into the SQL text.
SCHEMAS_QUERY = (
    "SELECT current_user() AS user, schema_name FROM system.information_schema.schemata "
    "WHERE catalog_name = :catalog AND schema_name <> 'information_schema'"
)

failures: list[str] = []


def report(ok: bool, message: str) -> None:
    print(f"  [{'ok' if ok else 'FAIL'}] {message}")
    if not ok:
        failures.append(message)


def visible_schemas(w: WorkspaceClient, warehouse_id: str, catalog: str) -> set[str]:
    """Print who the query ran as and return the schemas of the catalog it can see."""
    response = w.statement_execution.execute_statement(
        statement=SCHEMAS_QUERY,
        warehouse_id=warehouse_id,
        parameters=[StatementParameterListItem(name="catalog", value=catalog)],
        wait_timeout="30s",
    )
    state = response.status.state if response.status else None
    if state != StatementState.SUCCEEDED:
        error = response.status.error if response.status else None
        raise RuntimeError(f"query ended in state {state}: {error}")
    rows = (response.result.data_array if response.result else None) or []
    if rows:
        print(f"  ran as {rows[0][0]}")
    return {row[1] for row in rows}


def check_developer(w: WorkspaceClient, warehouse_id: str, catalog: str) -> None:
    print("\n1. Developer token")
    schemas = visible_schemas(w, warehouse_id, catalog)
    missing = MEDALLION - schemas
    report(not missing, f"catalog '{catalog}' has schemas {sorted(MEDALLION)}")
    if missing:
        print(f"  missing: {sorted(missing)}")


def check_service_principal(w: WorkspaceClient, warehouse_id: str, catalog: str) -> None:
    print("\n2. MCP service principal")
    schemas = visible_schemas(w, warehouse_id, catalog)
    report("gold" in schemas, "service principal can see 'gold'")
    extra = schemas & {"bronze", "silver"}
    report(not extra, "service principal cannot see 'bronze' or 'silver'")
    if extra:
        print(f"  unexpected access: {sorted(extra)}")


def probe(name: str, call: Callable[[], Iterable[object]]) -> None:
    try:
        next(iter(call()), None)
        print(f"  [available]   {name}")
    except Exception as error:  # any error means "not usable on this plan"
        first_line = str(error).splitlines()[0][:120]
        print(f"  [unavailable] {name}: {first_line}")


def check_features(w: WorkspaceClient) -> None:
    print("\n3. Workspace features (informational)")
    probe("Lakeflow pipelines", lambda: w.pipelines.list_pipelines(max_results=1))
    probe("Jobs", lambda: w.jobs.list(limit=1))
    probe("MLflow experiments", lambda: w.experiments.list_experiments(max_results=1))
    probe("Vector Search", lambda: w.vector_search_endpoints.list_endpoints())
    probe("Model serving", lambda: w.serving_endpoints.list())
    probe("AI/BI dashboards", lambda: w.lakeview.list(page_size=1))


def main() -> int:
    missing = [name for name in REQUIRED_ENV if not os.environ.get(name)]
    if missing:
        print(f"Missing in .env: {', '.join(missing)}")
        return 1

    url = urlsplit(os.environ["DATABRICKS_HOST"].rstrip("/"))
    if url.scheme != "https" or url.path or url.query:
        print(
            "DATABRICKS_HOST must be the workspace root, e.g. https://<workspace>.cloud.databricks.com"
        )
        return 1
    host = f"https://{url.netloc}"
    warehouse_id = os.environ["DATABRICKS_WAREHOUSE_ID"]
    catalog = os.environ["DATABRICKS_CATALOG"]

    # auth_type pins each client to one credential, so the other one in the environment is ignored.
    developer = WorkspaceClient(
        config=Config(host=host, token=os.environ["DATABRICKS_TOKEN"], auth_type="pat")
    )
    mcp = WorkspaceClient(
        config=Config(
            host=host,
            client_id=os.environ["MCP_DATABRICKS_CLIENT_ID"],
            client_secret=os.environ["MCP_DATABRICKS_CLIENT_SECRET"],
            auth_type="oauth-m2m",
            scopes=MCP_OAUTH_SCOPES,
        )
    )

    check_developer(developer, warehouse_id, catalog)
    check_service_principal(mcp, warehouse_id, catalog)
    check_features(developer)

    print()
    if failures:
        print(f"{len(failures)} check(s) failed.")
        return 1
    print("All required checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
