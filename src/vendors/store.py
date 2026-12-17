"""Read and write vendors/<id>/config.toml."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.books import vendors_dir

_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def _reference(value: str) -> str:
    if value and not value.startswith("op://"):
        raise ValueError("credential must be an op:// reference or empty")
    return value


class PasswordCredential(BaseModel):
    """Portal login. Both values are 1Password references, or empty."""

    name: str = ""
    password: str = ""

    @field_validator("name", "password")
    @classmethod
    def op_reference(cls, value: str) -> str:
        return _reference(value)


class AuthCredential(BaseModel):
    """API credential. Both values are 1Password references, or empty."""

    model_config = ConfigDict(populate_by_name=True)

    auth_key: str = Field(default="", alias="auth-key")
    auth_secret: str = Field(default="", alias="auth-secret")

    @field_validator("auth_key", "auth_secret")
    @classmethod
    def op_reference(cls, value: str) -> str:
        return _reference(value)


class VendorAccount(BaseModel):
    """One party we pay."""

    id: str
    name: str
    category: str
    bank_aliases: list[str] = Field(min_length=1)
    accounts: list[str] = Field(default_factory=list)
    password: PasswordCredential = Field(default_factory=PasswordCredential)
    auth: AuthCredential = Field(default_factory=AuthCredential)


def schema_path() -> Path:
    """Schema shipped with the program."""
    return Path(__file__).resolve().parent / "schema" / "vendor.schema.json"


def install_vendor_schema(root: Path | None = None) -> None:
    """Copy the program schema into the account vendors directory."""
    destination_root = root or vendors_dir()
    destination_root.mkdir(parents=True, exist_ok=True)
    source = schema_path()
    target = destination_root / source.name
    data = source.read_bytes()
    if target.is_file() and target.read_bytes() == data:
        return
    target.write_bytes(data)


def config_path(vendor_id: str, root: Path | None = None) -> Path:
    slug = vendor_id.strip()
    if not _SLUG.fullmatch(slug):
        raise ValueError(f"vendor id must be a lowercase slug: {vendor_id}")
    return (root or vendors_dir()) / slug / "config.toml"


def write_vendor(account: VendorAccount, root: Path | None = None) -> Path:
    """Create or replace one vendor file. Credential fields may be empty."""
    install_vendor_schema(root)
    path = config_path(account.id, root)
    if path.is_file():
        account = _keep_credentials(account, load_vendor(account.id, root))
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "#:schema ../vendor.schema.json",
        "",
        "[vendor]",
        f"id = {_toml(account.id)}",
        f"name = {_toml(account.name)}",
        f"category = {_toml(account.category)}",
        f"bank_aliases = {_toml_list(account.bank_aliases)}",
    ]
    if account.accounts:
        lines.append(f"accounts = {_toml_list(account.accounts)}")
    lines.extend(
        [
            "",
            "[vendor.password]",
            f"name = {_toml(account.password.name)}",
            f"password = {_toml(account.password.password)}",
            "",
            "[vendor.auth]",
            f"auth-key = {_toml(account.auth.auth_key)}",
            f"auth-secret = {_toml(account.auth.auth_secret)}",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def load_vendor(vendor_id: str, root: Path | None = None) -> VendorAccount:
    path = config_path(vendor_id, root)
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    vendor = data.get("vendor")
    if not isinstance(vendor, dict):
        raise ValueError(f"{path}: missing [vendor]")
    legacy = vendor.pop("credential", None)
    if isinstance(legacy, str) and legacy and "password" not in vendor:
        vendor["password"] = {"name": "", "password": legacy}
    return VendorAccount.model_validate(vendor)


def _keep_credentials(incoming: VendorAccount, current: VendorAccount) -> VendorAccount:
    """An empty field does not erase a reference already stored."""
    return incoming.model_copy(
        update={
            "password": PasswordCredential(
                name=_keep(incoming.password.name, current.password.name),
                password=_keep(incoming.password.password, current.password.password),
            ),
            "auth": AuthCredential(
                auth_key=_keep(incoming.auth.auth_key, current.auth.auth_key),
                auth_secret=_keep(incoming.auth.auth_secret, current.auth.auth_secret),
            ),
        }
    )


def _keep(incoming: str, current: str) -> str:
    return current if not incoming and current else incoming


def list_vendors(root: Path | None = None) -> list[str]:
    base = root or vendors_dir()
    if not base.is_dir():
        return []
    return sorted(
        path.parent.name
        for path in base.glob("*/config.toml")
        if _SLUG.fullmatch(path.parent.name)
    )


def _toml(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _toml_list(values: list[str]) -> str:
    return "[" + ", ".join(_toml(value) for value in values) + "]"
