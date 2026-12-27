"""Explicit inference routing and controls for evidence leaving the process."""

from dataclasses import dataclass, field
from fnmatch import fnmatchcase
import json
import re
from urllib.parse import urlsplit

import httpx

from .generation import GenerationError, Generator


SENSITIVE_VALUE = re.compile(
    r"""(?im)(\b(?:password|passwd|api[_-]?key|(?:access[_-]?)?token|(?:client[_-]?)?secret)\s*[:=]\s*["']?)[^\s"',;]+"""
)
BEARER_VALUE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]{12,}=*")
PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL)


def evidence_allowed(item, excluded: tuple[str, ...]) -> bool:
    paths = (item.path, item.old_path, item.new_path)
    return not any(fnmatchcase(path, pattern) for path in paths if path is not None for pattern in excluded)


def redact(value, literals: tuple[str, ...]):
    if isinstance(value, str):
        for literal in literals:
            value = value.replace(literal, "[REDACTED]")
        value = SENSITIVE_VALUE.sub(r"\1[REDACTED]", value)
        value = BEARER_VALUE.sub("Bearer [REDACTED]", value)
        return PRIVATE_KEY.sub("[REDACTED PRIVATE KEY]", value)
    if isinstance(value, dict):
        return {key: redact(item, literals) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(item, literals) for item in value]
    return value


@dataclass(frozen=True)
class BoundedGenerator:
    provider: Generator
    input_bytes: int
    literals: tuple[str, ...] = ()
    external: bool = False

    def generate(self, system_prompt: str, payload: dict) -> tuple[str, dict]:
        if self.external:
            # The packet already contains only the explicitly selected evidence IDs.
            keep = ("id", "kind", "side", "commit", "path", "contents", "parent", "parent_number", "old_path", "new_path")
            minimized = [{key: item[key] for key in keep if item[key] is not None} for item in payload["evidence"]]
            payload = redact({**payload, "tags": list(payload["tags"].items()), "evidence": minimized}, self.literals)
        encoded_size = len(system_prompt.encode()) + len(json.dumps(payload, ensure_ascii=True).encode())
        if encoded_size > self.input_bytes:
            raise GenerationError("The evidence exceeded the configured inference input budget")
        return self.provider.generate(system_prompt, payload)


@dataclass(frozen=True)
class RemoteChat:
    url: str
    model: str
    key: str = field(repr=False)
    output_tokens: int

    def generate(self, system_prompt: str, payload: dict) -> tuple[str, dict]:
        address = urlsplit(self.url)
        if address.scheme != "https" or not address.hostname or address.username or address.password or address.fragment:
            raise GenerationError("External inference requires a server-configured HTTPS endpoint")
        request = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=True)},
            ],
            "max_completion_tokens": self.output_tokens,
            "response_format": {"type": "json_object"},
            "stream": False,
        }
        headers = {"Authorization": f"Bearer {self.key}"}
        try:
            with httpx.Client(timeout=30, follow_redirects=False, trust_env=False) as client:
                with client.stream("POST", self.url, json=request, headers=headers) as response:
                    response.raise_for_status()
                    chunks = bytearray()
                    for chunk in response.iter_bytes(chunk_size=16_384):
                        chunks.extend(chunk)
                        if len(chunks) > 128_000:
                            raise GenerationError("The external model response exceeded the configured limit")
            result = json.loads(chunks)
            return f"external/{result.get('model', self.model)}", json.loads(result["choices"][0]["message"]["content"])
        except (httpx.HTTPError, KeyError, TypeError, ValueError, IndexError) as error:
            raise GenerationError("The external model was unavailable or returned an unreadable response") from error
