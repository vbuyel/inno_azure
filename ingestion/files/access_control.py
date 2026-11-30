"""Identity access helpers: container-scoped SAS for Azurite and RBAC/ACL policy checks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from azure.core.exceptions import HttpResponseError
from azure.storage.blob import (
    BlobServiceClient,
    ContainerClient,
    ContainerSasPermissions,
    generate_container_sas,
)

AZURITE_ACCOUNT_NAME = "devstoreaccount1"
AZURITE_ACCOUNT_KEY = (
    "Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw=="
)
AZURITE_BLOB_ENDPOINT = "http://127.0.0.1:10000/devstoreaccount1"


@dataclass(frozen=True)
class IdentityProbeResult:
    identity: str
    container: str
    action: str
    allowed: bool
    status_code: int | None
    detail: str


def build_container_client_with_sas(
    container_name: str,
    permissions: ContainerSasPermissions,
    account_name: str = AZURITE_ACCOUNT_NAME,
    account_key: str = AZURITE_ACCOUNT_KEY,
    blob_endpoint: str = AZURITE_BLOB_ENDPOINT,
    ttl_minutes: int = 30,
) -> ContainerClient:
    """Create a ContainerClient authenticated with a scoped SAS token for a specific identity."""
    now = datetime.now(timezone.utc)
    sas_token = generate_container_sas(
        account_name=account_name,
        container_name=container_name,
        account_key=account_key,
        permission=permissions,
        expiry=now + timedelta(minutes=ttl_minutes),
        start=now - timedelta(minutes=5),
    )
    container_url = f"{blob_endpoint}/{container_name}?{sas_token}"
    return ContainerClient.from_container_url(container_url)


def probe_container_access(
    identity_name: str,
    container_client: ContainerClient,
    container_name: str,
    test_blob_name: str,
) -> list[IdentityProbeResult]:
    """Probe read, write, and delete permissions for an identity against a live container."""
    results: list[IdentityProbeResult] = []

    # 1. Probe READ (list + download if present)
    try:
        list(container_client.list_blobs(results_per_page=1))
        results.append(
            IdentityProbeResult(identity_name, container_name, "read_list", True, 200, "OK")
        )
    except HttpResponseError as exc:
        results.append(
            IdentityProbeResult(
                identity_name,
                container_name,
                "read_list",
                False,
                exc.status_code,
                exc.error_code or str(exc),
            )
        )

    # 2. Probe WRITE
    probe_blob = f"__probe/{identity_name}_{test_blob_name}"
    try:
        container_client.upload_blob(name=probe_blob, data=b"probe", overwrite=True)
        results.append(
            IdentityProbeResult(identity_name, container_name, "write", True, 201, "Created")
        )
    except HttpResponseError as exc:
        results.append(
            IdentityProbeResult(
                identity_name,
                container_name,
                "write",
                False,
                exc.status_code,
                exc.error_code or str(exc),
            )
        )

    # 3. Probe DELETE
    try:
        container_client.delete_blob(probe_blob)
        results.append(
            IdentityProbeResult(identity_name, container_name, "delete", True, 202, "Deleted")
        )
    except HttpResponseError as exc:
        results.append(
            IdentityProbeResult(
                identity_name,
                container_name,
                "delete",
                False,
                exc.status_code,
                exc.error_code or str(exc),
            )
        )

    return results


# Azure RBAC role -> allowed actions
RBAC_ROLE_ACTIONS: dict[str, frozenset[str]] = {
    "Storage Blob Data Owner": frozenset({"read", "write", "delete", "manage_acl"}),
    "Storage Blob Data Contributor": frozenset({"read", "write", "delete"}),
    "Storage Blob Data Reader": frozenset({"read"}),
}


def evaluate_rbac_and_acl(
    principal_id: str,
    container: str,
    action: str,
    rbac_assignments: dict[str, dict[str, str]],
    container_acls: dict[str, dict[str, str]],
) -> bool:
    """Evaluate whether principal_id is allowed to perform action via RBAC or POSIX ACL."""
    # 1. Check Azure RBAC assignments (account-wide or container-scoped)
    for assignment in rbac_assignments.values():
        if assignment["principal_id"] != principal_id:
            continue
        scope = assignment["scope"]
        is_account_scope = "/containers/" not in scope
        is_matching_container = scope.endswith(f"/containers/{container}")
        if is_account_scope or is_matching_container:
            allowed_actions = RBAC_ROLE_ACTIONS.get(assignment["role_definition_name"], frozenset())
            if action in allowed_actions:
                return True

    # 2. Fallback to ADLS Gen2 POSIX ACLs (r=read, w=write/delete, x=traverse)
    acl = container_acls.get(container, {})
    perms = acl.get(principal_id) or acl.get("other", "---")
    if action == "read":
        return "r" in perms
    if action in {"write", "delete"}:
        return "w" in perms
    return False
