"""Server configuration for the public/demo application."""

from dataclasses import dataclass, field
import hashlib
import hmac
import os

from pydantic import BaseModel, ConfigDict, Field, SecretStr, TypeAdapter, model_validator
from typing import Literal

from .ingestion import DEFAULT_FILE_TYPES, Policy


class CatalogEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    path: str
    refs: tuple[str, ...] = Field(min_length=1, max_length=32)
    classification: Literal["public", "demo"] = "demo"
    file_types: tuple[str, ...] = DEFAULT_FILE_TYPES
    excluded_paths: tuple[str, ...] = ()
    history_limit: int = Field(default=100, ge=1, le=500)
    file_bytes: int = Field(default=256 * 1024, ge=1, le=1024 * 1024)
    tree_limit: int = Field(default=10_000, ge=1, le=50_000)
    external_inference: bool = False

    def policy(self) -> Policy:
        return Policy(self.refs, self.file_types, self.excluded_paths, self.history_limit, self.file_bytes, self.tree_limit)


class InferenceSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    local_model: str | None = None
    external_url: str | None = None
    external_model: str | None = None
    external_key: SecretStr | None = None
    input_bytes: int = Field(default=24_000, ge=2_000, le=64_000)
    output_tokens: int = Field(default=800, ge=32, le=2_000)

    @model_validator(mode="after")
    def complete_external_config(self):
        if any((self.external_url, self.external_model, self.external_key)) and not all(
            (self.external_url, self.external_model, self.external_key)
        ):
            raise ValueError("External inference requires URL, model, and credential")
        return self


@dataclass(frozen=True)
class ServiceSettings:
    token_hashes: dict[str, bytes] = field(repr=False)
    operators: frozenset[str]
    catalog: dict[str, CatalogEntry]
    inference: InferenceSettings = field(default_factory=InferenceSettings)
    requests_per_minute: int = 90

    @classmethod
    def from_environment(cls):
        return cls.from_tokens(
            TypeAdapter(dict[str, SecretStr]).validate_json(os.environ.get("INTELLIREPO_API_TOKENS", "{}")),
            frozenset(os.environ.get("INTELLIREPO_OPERATORS", "").split()),
            TypeAdapter(dict[str, CatalogEntry]).validate_json(os.environ.get("INTELLIREPO_CATALOG", "{}")),
            InferenceSettings.model_validate_json(os.environ.get("INTELLIREPO_INFERENCE", "{}")),
            int(os.environ.get("INTELLIREPO_REQUESTS_PER_MINUTE", "90")),
        )

    @classmethod
    def from_tokens(cls, tokens, operators, catalog, inference=None, requests_per_minute=90):
        from re import fullmatch

        digests = {}
        for principal, value in tokens.items():
            token = value.get_secret_value() if isinstance(value, SecretStr) else value
            if not fullmatch(r"[A-Za-z0-9._-]{1,64}", principal) or not fullmatch(r"[A-Za-z0-9_-]{32,256}", token):
                raise ValueError("Use named accounts and distinct URL-safe bearer tokens of at least 32 characters")
            digests[principal] = hashlib.sha256(token.encode()).digest()
        if len(set(digests.values())) != len(digests) or not operators <= digests.keys():
            raise ValueError("Operator accounts must be configured and every token must be distinct")
        if not 1 <= requests_per_minute <= 10_000:
            raise ValueError("Request quota must be between 1 and 10000 per minute")
        return cls(digests, frozenset(operators), catalog, inference or InferenceSettings(), requests_per_minute)

    def identify(self, token: str) -> str | None:
        digest = hashlib.sha256(token.encode()).digest()
        authenticated = None
        for principal, expected in self.token_hashes.items():
            if hmac.compare_digest(digest, expected):
                authenticated = principal
        return authenticated
