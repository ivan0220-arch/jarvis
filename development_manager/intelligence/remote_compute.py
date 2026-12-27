from __future__ import annotations

import asyncio
import json
import os
import re

from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from development_manager.intelligence.resource_detection import (
    GPUResource, ResourceSnapshot,
)


class RemoteComputeError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class RemoteNodeConfig:
    node_id: str
    base_url: str
    token_env: str = "JARVIS_COMPUTE_TOKEN"

    def __post_init__(self):
        if not isinstance(self.node_id, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", self.node_id
        ):
            raise ValueError("Invalid compute node ID")

        if not isinstance(self.token_env, str) or not re.fullmatch(
            r"[A-Z_][A-Z0-9_]{0,127}", self.token_env
        ):
            raise ValueError("Invalid token environment name")

        url = self.base_url

        if (
            not isinstance(url, str)
            or len(url) > 512
            or any(ord(char) <= 32 or ord(char) >= 127 for char in url)
            or any(char in url for char in "\\?#")
        ):
            raise ValueError("Invalid compute node URL")

        parsed = urlsplit(url)

        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in ("", "/")
            or parsed.netloc.endswith(":")
        ):
            raise ValueError("HTTPS compute node URL required")

        if parsed.port is not None and not 1 <= parsed.port <= 65535:
            raise ValueError("Invalid compute node port")

        object.__setattr__(self, "base_url", url.rstrip("/"))


@dataclass(frozen=True, slots=True)
class RemoteNodeHealth:
    node_id: str
    ready: bool
    resources: ResourceSnapshot | None
    model_ids: tuple[str, ...]


def _parse_resources(data) -> ResourceSnapshot:
    if not isinstance(data, dict):
        raise RemoteComputeError("Invalid remote resources")

    cpus = data.get("logical_cpus")
    total = data.get("ram_total_mb")
    free = data.get("ram_available_mb")
    raw_gpus = data.get("gpus")

    if (
        type(cpus) is not int or cpus <= 0
        or type(total) is not int or total <= 0
        or type(free) is not int or not 0 <= free <= total
        or (raw_gpus is not None and not isinstance(raw_gpus, list))
    ):
        raise RemoteComputeError("Invalid remote resource metrics")

    gpus = None

    if raw_gpus is not None:
        if len(raw_gpus) > 64:
            raise RemoteComputeError("Too many GPUs")

        devices = []
        indexes = set()

        for item in raw_gpus:
            if not isinstance(item, dict):
                raise RemoteComputeError("Invalid GPU information")

            index = item.get("index")
            name = item.get("name")
            memory = item.get("total_vram_mb")
            available = item.get("free_vram_mb")

            if (
                type(index) is not int or index < 0
                or index in indexes
                or not isinstance(name, str)
                or not name.strip() or len(name) > 200
                or type(memory) is not int or memory <= 0
                or type(available) is not int
                or not 0 <= available <= memory
            ):
                raise RemoteComputeError("Invalid remote GPU metrics")

            indexes.add(index)
            devices.append(GPUResource(index, name, memory, available))

        gpus = tuple(sorted(devices, key=lambda gpu: gpu.index))

    return ResourceSnapshot(cpus, total, free, gpus)


def parse_node_health(
    data, expected_node_id: str,
) -> RemoteNodeHealth:
    if not isinstance(data, dict):
        raise RemoteComputeError("Invalid node response")

    if data.get("node_id") != expected_node_id:
        raise RemoteComputeError("Compute node identity mismatch")

    ready = data.get("ready")
    models = data.get("model_ids")
    raw_resources = data.get("resources")

    if type(ready) is not bool:
        raise RemoteComputeError("Invalid node readiness")

    if (
        not isinstance(models, list)
        or len(models) > 256
        or any(
            not isinstance(model, str)
            or not model.strip()
            or len(model) > 200
            for model in models
        )
        or len(set(models)) != len(models)
    ):
        raise RemoteComputeError("Invalid remote model list")

    if ready and raw_resources is None:
        raise RemoteComputeError("Missing remote resources")

    resources = (
        _parse_resources(raw_resources)
        if raw_resources is not None
        else None
    )

    return RemoteNodeHealth(
        expected_node_id,
        ready,
        resources,
        tuple(models),
    )


class RemoteComputeClient:
    MAX_RESPONSE_BYTES = 65536

    def __init__(
        self,
        config: RemoteNodeConfig,
        *,
        timeout: float = 5.0,
        transport=None,
    ):
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not 0 < timeout <= 60
        ):
            raise ValueError("Invalid remote timeout")

        self._config = config
        self._timeout = timeout
        self._transport = transport

    async def check_health(self) -> RemoteNodeHealth:
        token = os.getenv(self._config.token_env, "")

        if not token or any(not 33 <= ord(c) <= 126 for c in token):
            raise RemoteComputeError("Compute node token unavailable")

        try:
            async with asyncio.timeout(self._timeout):
                async with httpx.AsyncClient(
                    timeout=self._timeout,
                    follow_redirects=False,
                    trust_env=False,
                    transport=self._transport,
                ) as client:
                    async with client.stream(
                        "GET",
                        self._config.base_url + "/api/compute/health",
                        headers={
                            "Authorization": f"Bearer {token}",
                            "Accept": "application/json",
                            "Accept-Encoding": "identity",
                        },
                    ) as response:
                        if response.status_code != 200:
                            raise RemoteComputeError(
                                f"Compute node HTTP {response.status_code}"
                            )

                        if response.headers.get("content-encoding", "identity").lower() != "identity":
                            raise RemoteComputeError("Unexpected content encoding")

                        payload = bytearray()

                        async for chunk in response.aiter_bytes(chunk_size=8192):
                            payload.extend(chunk)
                            if len(payload) > self.MAX_RESPONSE_BYTES:
                                raise RemoteComputeError("Node response too large")

                        data = json.loads(payload.decode("utf-8"))

        except (httpx.HTTPError, TimeoutError):
            raise RemoteComputeError("Compute node connection failed") from None

        except (ValueError, UnicodeError):
            raise RemoteComputeError("Invalid compute node response") from None

        return parse_node_health(data, self._config.node_id)
