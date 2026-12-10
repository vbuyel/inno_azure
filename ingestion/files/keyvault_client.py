"""Azure Key Vault & DefaultAzureCredential helpers (supports Azure SDK and local mock)."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
from typing import Any

from azure.core.exceptions import HttpResponseError
from azure.identity import DefaultAzureCredential

try:
    from azure.keyvault.secrets import SecretClient
except ImportError:  # pragma: no cover - fallback when package is not installed
    SecretClient = None  # type: ignore[assignment,misc]

DEFAULT_MOCK_KV_STATE_FILE = "/tmp/mock-az-kv-state.json"

KEY_VAULT_READ_ROLES: frozenset[str] = frozenset(
    {
        "Key Vault Secrets User",
        "Key Vault Secrets Officer",
        "Key Vault Administrator",
    }
)

KEY_VAULT_WRITE_ROLES: frozenset[str] = frozenset(
    {
        "Key Vault Secrets Officer",
        "Key Vault Administrator",
    }
)


@dataclass(frozen=True)
class MockSecret:
    """Minimal secret object matching azure.keyvault.secrets.KeyVaultSecret."""

    name: str
    value: str
    id: str


@dataclass(frozen=True)
class Error403Diagnosis:
    """Structured diagnosis for an Azure HTTP 403 Forbidden / Authorization error."""

    resource_type: str
    principal_id: str
    status_code: int | None
    error_code: str
    root_cause: str
    remediation: str


def build_default_credential(
    managed_identity_client_id: str | None = None,
) -> DefaultAzureCredential:
    """Create DefaultAzureCredential (supports Azure CLI, Managed Identity, and env vars)."""
    if managed_identity_client_id:
        return DefaultAzureCredential(managed_identity_client_id=managed_identity_client_id)
    return DefaultAzureCredential()


class _MockHttpResponse:
    """Minimal response stub so HttpResponseError carries status_code and headers."""

    def __init__(self, status_code: int, reason: str, body: dict[str, Any]) -> None:
        self.status_code = status_code
        self.reason = reason
        self.headers = {"content-type": "application/json"}
        self._body = json.dumps(body).encode("utf-8")

    def text(self, encoding: str = "utf-8") -> str:
        return self._body.decode(encoding)

    def body(self) -> bytes:
        return self._body


def _build_403_error(error_code: str, message: str) -> HttpResponseError:
    resp = _MockHttpResponse(
        status_code=403,
        reason="Forbidden",
        body={"error": {"code": error_code, "message": message}},
    )
    exc = HttpResponseError(message=message, response=resp)
    exc.status_code = 403
    exc.error_code = error_code
    return exc


class MockSecretClient:
    """Local Key Vault SecretClient emulator enforcing Azure RBAC assignments."""

    def __init__(
        self,
        vault_name: str,
        principal_id: str,
        rbac_assignments: dict[str, str] | None = None,
        state_file: str | Path | None = None,
    ) -> None:
        self.vault_name = vault_name
        self.vault_url = f"https://{vault_name}.vault.azure.net/"
        self.principal_id = principal_id
        self.rbac_assignments = rbac_assignments or {}
        self.state_file = Path(
            state_file or os.getenv("MOCK_AZ_KV_STATE_FILE", DEFAULT_MOCK_KV_STATE_FILE)
        )

    def _load_state(self) -> dict[str, Any]:
        if not self.state_file.exists():
            return {"vaults": {}}
        return json.loads(self.state_file.read_text(encoding="utf-8"))

    def _save_state(self, data: dict[str, Any]) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _require_role(self, allowed_roles: frozenset[str], action: str) -> None:
        role = self.rbac_assignments.get(self.principal_id)
        if role not in allowed_roles:
            raise _build_403_error(
                error_code="Forbidden",
                message=(
                    f"(Forbidden) Caller (principal_id={self.principal_id}) is not authorized "
                    f"to perform action '{action}' on vault '{self.vault_name}'. "
                    f"Assigned role: {role or 'None'}. Required: {sorted(allowed_roles)}."
                ),
            )

    def set_secret(self, name: str, value: str) -> MockSecret:
        self._require_role(
            KEY_VAULT_WRITE_ROLES, "Microsoft.KeyVault/vaults/secrets/setSecret/action"
        )
        data = self._load_state()
        vault = data.setdefault("vaults", {}).setdefault(
            self.vault_name,
            {
                "name": self.vault_name,
                "properties": {"enableRbacAuthorization": True, "vaultUri": self.vault_url},
                "secrets": {},
            },
        )
        secret_id = f"{self.vault_url}secrets/{name}/1"
        vault.setdefault("secrets", {})[name] = {
            "id": secret_id,
            "name": name,
            "value": value,
        }
        self._save_state(data)
        return MockSecret(name=name, value=value, id=secret_id)

    def get_secret(self, name: str) -> MockSecret:
        self._require_role(
            KEY_VAULT_READ_ROLES, "Microsoft.KeyVault/vaults/secrets/getSecret/action"
        )
        data = self._load_state()
        vault = data.get("vaults", {}).get(self.vault_name, {})
        secret = vault.get("secrets", {}).get(name)
        if not secret:
            raise HttpResponseError(f"Secret '{name}' not found in vault '{self.vault_name}'.")
        return MockSecret(name=secret["name"], value=secret["value"], id=secret["id"])


def get_secret_client(
    vault_url: str | None = None,
    credential: Any = None,
    *,
    principal_id: str = "11111111-1111-1111-1111-111111111111",
    rbac_assignments: dict[str, str] | None = None,
) -> Any:
    """Return an Azure Key Vault SecretClient or MockSecretClient when running locally."""
    resolved_url = vault_url or os.getenv("AZURE_KEY_VAULT_URL")
    if resolved_url and SecretClient is not None and not os.getenv("AZURE_MOCK_MODE"):
        cred = credential or build_default_credential()
        return SecretClient(vault_url=resolved_url, credential=cred)

    vault_name = os.getenv("AZURE_KEY_VAULT_NAME", "kv-inno-mock")
    if resolved_url and "://" in resolved_url:
        vault_name = resolved_url.split("://", 1)[1].split(".", 1)[0]
    default_rbac = rbac_assignments or {
        "11111111-1111-1111-1111-111111111111": "Key Vault Secrets User",
        "00000000-0000-0000-0000-000000000099": "Key Vault Secrets Officer",
    }
    return MockSecretClient(
        vault_name=vault_name,
        principal_id=principal_id,
        rbac_assignments=default_rbac,
    )


def diagnose_403_error(
    exc: HttpResponseError,
    resource_type: str,
    principal_id: str,
) -> Error403Diagnosis:
    """Analyze an HTTP 403 HttpResponseError and return root cause + remediation."""
    error_code = getattr(exc, "error_code", None) or "Forbidden"
    msg = str(exc)

    if resource_type == "key_vault":
        root_cause = (
            f"HTTP 403 ({error_code}): Principal '{principal_id}' lacks a Key Vault RBAC role "
            "(e.g. 'Key Vault Secrets User') on the target Key Vault scope, or RBAC propagation "
            "has not completed yet."
        )
        remediation = (
            "Assign 'Key Vault Secrets User' (for read) or 'Key Vault Secrets Officer' (for write) "
            "to the Managed Identity principal_id at the Key Vault scope in Terraform."
        )
    else:
        root_cause = (
            f"HTTP 403 ({error_code}): Principal '{principal_id}' lacks 'Storage Blob Data Contributor' "
            "or 'Storage Blob Data Reader' RBAC role (or ADLS Gen2 POSIX ACL permissions) on the "
            "target storage account/container."
        )
        remediation = (
            "Assign 'Storage Blob Data Contributor' at the storage account or container scope "
            "and verify POSIX ACLs (rwx) if Hierarchical Namespace (ADLS Gen2) is enabled."
        )

    return Error403Diagnosis(
        resource_type=resource_type,
        principal_id=principal_id,
        status_code=getattr(exc, "status_code", 403),
        error_code=str(error_code),
        root_cause=f"{root_cause} Raw detail: {msg.splitlines()[0]}",
        remediation=remediation,
    )
