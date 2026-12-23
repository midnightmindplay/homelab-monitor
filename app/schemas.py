"""Pydantic request and response models."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


ConnectionType = Literal[
    "ssh",
    "https",
    "http",
    "proxmox",
    "rdp",
    "vnc",
    "smb",
    "ping",
    "other",
]


class ConnectionMethod(BaseModel):
    type: str = Field(min_length=1, max_length=40)
    target: str = Field(min_length=1, max_length=500)
    label: str | None = Field(default=None, max_length=80)
    poll_interval_seconds: int = Field(default=60, ge=1, le=86400)

    @field_validator("target")
    @classmethod
    def strip_target(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("target is required")
        return stripped

    @field_validator("label")
    @classmethod
    def strip_label(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @field_validator("type")
    @classmethod
    def normalize_type(cls, value: str) -> str:
        stripped = value.strip().lower()
        if not stripped:
            raise ValueError("type is required")
        return stripped


class HostWrite(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    location: str = Field(default="", max_length=1000)
    device_type: str = Field(default="", max_length=80)
    model: str = Field(default="", max_length=120)
    ip_or_hostname: str = Field(min_length=1, max_length=255)
    tags: list[str] = Field(default_factory=list)
    connection_methods: list[ConnectionMethod] = Field(default_factory=list)

    @field_validator("name", "location", "device_type", "model", "ip_or_hostname")
    @classmethod
    def strip_fields(cls, value: str) -> str:
        return value.strip()

    @field_validator("name", "ip_or_hostname")
    @classmethod
    def require_text(cls, value: str) -> str:
        if not value:
            raise ValueError("must not be empty")
        return value

    @field_validator("tags")
    @classmethod
    def clean_tags(cls, tags: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for tag in tags:
            item = tag.strip()
            key = item.lower()
            if item and key not in seen:
                cleaned.append(item)
                seen.add(key)
        return cleaned


class CheckSample(BaseModel):
    status: str
    latency_ms: float | None = None
    detail: str | None = None
    checked_at: str


class MethodCheckRead(BaseModel):
    type: str
    target: str
    label: str | None = None
    poll_interval_seconds: int = 60
    last_status: str = "unknown"
    last_checked_at: str | None = None
    last_latency_ms: float | None = None
    last_check_detail: str | None = None
    recent_checks: list[CheckSample] = Field(default_factory=list)


class HostRead(HostWrite):
    id: int
    location_id: int | None = None
    source_node: str = ""
    source_id: str = ""
    icon: str = ""
    last_status: str = "unknown"
    last_checked_at: str | None = None
    last_latency_ms: float | None = None
    last_check_detail: str | None = None
    recent_checks: list[CheckSample] = Field(default_factory=list)
    method_checks: list[MethodCheckRead] = Field(default_factory=list)
    created_at: str
    updated_at: str


DiscoverCategory = Literal[
    "switch",
    "access_point",
    "firewall",
    "computer",
    "vm",
    "phone",
    "iot",
    "other",
]


class DiscoverRequest(BaseModel):
    location: str = Field(min_length=1, max_length=1000)
    device_types: list[DiscoverCategory] = Field(min_length=1)
    use_controller: bool = False
    integration: str = Field(default="", max_length=40)
    networks: list[str] = Field(default_factory=list)

    @field_validator("integration")
    @classmethod
    def strip_integration(cls, value: str) -> str:
        return value.strip()

    @field_validator("location")
    @classmethod
    def strip_location(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be empty")
        return stripped

    @field_validator("networks")
    @classmethod
    def strip_networks(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in value:
            text = str(item or "").strip()
            if text and text not in cleaned:
                cleaned.append(text)
        return cleaned

    @field_validator("device_types")
    @classmethod
    def unique_device_types(cls, value: list[DiscoverCategory]) -> list[DiscoverCategory]:
        unique: list[DiscoverCategory] = []
        for item in value:
            if item not in unique:
                unique.append(item)
        if not unique:
            raise ValueError("select at least one device type")
        return unique


class DiscoverListedDevice(BaseModel):
    name: str
    ip_or_hostname: str
    location: str = ""
    device_type: str = ""
    model: str = ""
    source_node: str = ""
    source_id: str = ""
    category: str = ""
    tags: list[str] = Field(default_factory=list)
    connection_methods: list[ConnectionMethod] = Field(default_factory=list)
    added: bool = False
    in_inventory: bool = False


class DiscoverResult(BaseModel):
    scanned: int
    found: int
    added: list[HostRead] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list)
    listed: list[DiscoverListedDevice] = Field(default_factory=list)
    warning: str = ""


class DiscoverImportDevice(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    location: str = Field(min_length=1, max_length=1000)
    device_type: str = Field(min_length=1, max_length=80)
    model: str = Field(default="", max_length=120)
    ip_or_hostname: str = Field(min_length=1, max_length=255)
    tags: list[str] = Field(default_factory=list)
    connection_methods: list[ConnectionMethod] = Field(default_factory=list)
    source_node: str = Field(default="", max_length=120)
    source_id: str = Field(default="", max_length=80)
    category: str = Field(default="", max_length=40)

    @field_validator("name", "location", "device_type", "model", "ip_or_hostname", "source_node", "source_id", "category")
    @classmethod
    def strip_import_fields(cls, value: str) -> str:
        return value.strip()


class DiscoverImportRequest(BaseModel):
    devices: list[DiscoverImportDevice] = Field(min_length=1)


class DiscoverImportResult(BaseModel):
    added: list[HostRead] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list)


class ControllerSettingsWrite(BaseModel):
    url: str = Field(default="https://192.168.1.1", max_length=255)
    username: str = Field(default="", max_length=120)
    password: str = Field(default="", max_length=255)
    api_key: str = Field(default="", max_length=255)
    site: str = Field(default="", max_length=120)

    @field_validator("url", "username", "site")
    @classmethod
    def strip_optional(cls, value: str) -> str:
        return value.strip()


class ControllerSettingsRead(BaseModel):
    url: str
    username: str
    site: str
    has_api_key: bool
    has_password: bool
    configured: bool


class ControllerTestResult(BaseModel):
    ok: bool
    url: str
    devices: int
    clients: int
    sample: list[dict[str, Any]]


class DiscoverySettingsWrite(BaseModel):
    vendor: str = Field(min_length=1, max_length=40)
    fields: dict[str, str] = Field(default_factory=dict)

    @field_validator("vendor")
    @classmethod
    def strip_vendor(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("vendor is required")
        return stripped


class TcpPingRequest(BaseModel):
    target: str | None = Field(default=None, max_length=500)

    @field_validator("target")
    @classmethod
    def strip_target(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class CheckResult(BaseModel):
    host_id: int
    status: str
    latency_ms: float | None = None
    detail: str
    checked_at: str | None = None


class CatalogOption(BaseModel):
    id: int
    kind: str
    name: str
    group_name: str = ""
    parent_id: int | None = None
    path: str = ""
    created_at: str


class CatalogWrite(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    group: str = Field(default="", max_length=120)
    parent_id: int | None = None

    @field_validator("name", "group")
    @classmethod
    def strip_name(cls, value: str) -> str:
        return value.strip()

    @field_validator("name")
    @classmethod
    def require_name(cls, value: str) -> str:
        if not value:
            raise ValueError("name is required")
        return value


class CatalogReorder(BaseModel):
    ids: list[int] = Field(min_length=1)
    group: str = Field(default="", max_length=120)
    parent_id: int | None = None
    siblings_only: bool = False


class CatalogParentUpdate(BaseModel):
    parent_id: int | None = None
    name: str | None = Field(default=None, max_length=120)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("name is required")
        return stripped


class HostReorder(BaseModel):
    ids: list[int] = Field(min_length=1)
    location: str = Field(min_length=1, max_length=1000)


class CatalogGroupUpdate(BaseModel):
    group: str | None = Field(default=None, max_length=120)
    name: str | None = Field(default=None, max_length=80)

    @field_validator("group", "name")
    @classmethod
    def strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("value is required")
        return stripped


class CatalogNameUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("name is required")
        return stripped


class CatalogResponse(BaseModel):
    locations: list[CatalogOption]
    device_type_groups: list[CatalogOption]
    device_types: list[CatalogOption]


class MetaResponse(BaseModel):
    locations: list[str]
    device_types: list[str]
    tags: list[str]
    connection_types: list[str]


class AuthStatus(BaseModel):
    setup_required: bool
    authenticated: bool
    username: str | None = None
    role: str | None = None
    view_config: dict[str, Any] = Field(default_factory=dict)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=200)


class SetupRequest(BaseModel):
    username: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=200)


class ForgotPasswordRequest(BaseModel):
    username: str = Field(min_length=1, max_length=40)
    recovery_code: str = Field(min_length=1, max_length=40)
    new_password: str = Field(min_length=1, max_length=200)


class CreateUserRequest(BaseModel):
    username: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=200)
    role: str = Field(default="view", max_length=20)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=1, max_length=200)


class AdminPasswordRequest(BaseModel):
    new_password: str = Field(min_length=1, max_length=200)


class ViewConfigRequest(BaseModel):
    view_config: dict[str, Any] = Field(default_factory=dict)


class UserRead(BaseModel):
    id: int
    username: str
    role: str
    view_config: dict[str, Any] = Field(default_factory=dict)
    created_at: str
    updated_at: str


class AuthResult(BaseModel):
    username: str
    role: str | None = None
    recovery_code: str | None = None
    view_config: dict[str, Any] = Field(default_factory=dict)


def host_to_write_dict(host: HostWrite) -> dict[str, Any]:
    return host.model_dump()
