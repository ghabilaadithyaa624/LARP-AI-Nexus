"""Loopback-only Ollama inference gateway with strict remote/cloud model rejection."""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx

_CLOUD_TAG_RE = re.compile(r"(?:^|[:/@-])cloud(?:$|[:/@-])", re.IGNORECASE)
_VISION_NAME_RE = re.compile(
    r"(?:^|[:/_-])(vl|llava|moondream|bakllava|minicpm-v)(?:$|[:/_-])",
    re.IGNORECASE,
)
_EMBED_NAME_RE = re.compile(
    r"(?:^|[:/_-])(embed|nomic-embed|bge|mxbai-embed|all-minilm|snowflake-arctic-embed)(?:$|[:/_-])",
    re.IGNORECASE,
)
_THINKING_NAME_RE = re.compile(
    r"(?:^|[:/_-])(deepseek-r1|qwq|qwen3|r1)(?:$|[:/_-])",
    re.IGNORECASE,
)


class OllamaGatewayError(Exception):
    """Typed gateway error carrying HTTP-style status and retryability metadata."""

    def __init__(
        self,
        message: str,
        *,
        status: int = 502,
        retryable: bool = False,
        error_code: str = "ollama_error",
    ) -> None:
        super().__init__(message)
        self.status = int(status)
        self.retryable = bool(retryable)
        self.error_code = error_code


class InferenceCancelledError(OllamaGatewayError):
    """Raised when an inference request is cancelled via cancel_event or emergency stop."""

    def __init__(self, message: str = "Inference cancelled.") -> None:
        super().__init__(
            message,
            status=499,
            retryable=False,
            error_code="inference_cancelled",
        )


@dataclass(frozen=True)
class LicenseAssessment:
    license_name: str
    license_class: str
    commercial_authorized: bool


def classify_license(raw_license: str | None) -> LicenseAssessment:
    """Deterministically classify a model license string without relying on an LLM."""
    text = (raw_license or "").strip()
    if not text:
        return LicenseAssessment("UNKNOWN", "UNKNOWN", False)

    lowered = text.casefold()
    if any(
        tok in lowered
        for tok in (
            "non-commercial",
            "noncommercial",
            "for research only",
            "research license agreement",
            "cc-by-nc",
        )
    ):
        first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "Research-Only")
        return LicenseAssessment(first_line[:120], "NON_COMMERCIAL_RESEARCH", False)

    if "apache license" in lowered and "2.0" in lowered or "apache-2.0" in lowered:
        return LicenseAssessment("Apache-2.0", "COMMERCIAL_OPEN", True)

    if "mit license" in lowered or (
        "permission is hereby granted, free of charge" in lowered and "copyright" in lowered
    ):
        return LicenseAssessment("MIT", "COMMERCIAL_OPEN", True)

    if "bsd" in lowered and ("redistribution and use in source and binary forms" in lowered or "clause" in lowered):
        return LicenseAssessment("BSD", "COMMERCIAL_OPEN", True)

    if "llama" in lowered and "community license" in lowered:
        first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "Llama Community License")
        return LicenseAssessment(first_line[:120], "CONDITIONAL_COMMERCIAL", False)

    if "gemma" in lowered and ("terms of use" in lowered or "prohibited use" in lowered):
        return LicenseAssessment("Gemma Terms of Use", "CONDITIONAL_COMMERCIAL", False)

    if "qwen" in lowered and ("license" in lowered or "tongyi" in lowered):
        first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "Qwen License")
        return LicenseAssessment(first_line[:120], "CONDITIONAL_COMMERCIAL", False)

    first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "Custom License")
    return LicenseAssessment(first_line[:120], "UNKNOWN", False)


def remote_ollama_model(name: str, metadata: dict[str, Any] | None = None) -> bool:
    """Return True if the model tag or metadata points to a cloud/remote Ollama model."""
    meta = metadata or {}
    if _CLOUD_TAG_RE.search(name or ""):
        return True
    details = meta.get("details") if isinstance(meta.get("details"), dict) else {}
    return bool(
        meta.get("remote_host")
        or meta.get("remote_model")
        or details.get("remote_host")
        or details.get("remote_model")
        or meta.get("remote")
    )


def ollama_endpoint(settings: dict[str, Any] | None = None) -> str:
    """Resolve and validate the strict loopback Ollama endpoint (http://127.0.0.1:{port})."""
    raw_port = (settings or {}).get("ollama_port", 11434)
    try:
        port = int(raw_port)
    except (TypeError, ValueError) as exc:
        raise OllamaGatewayError(
            f"Invalid ollama_port '{raw_port}'.",
            status=422,
            retryable=False,
            error_code="invalid_port",
        ) from exc
    if port < 1 or port > 65535:
        raise OllamaGatewayError(
            f"ollama_port {port} out of valid range 1..65535.",
            status=422,
            retryable=False,
            error_code="invalid_port",
        )
    endpoint = f"http://127.0.0.1:{port}"
    parsed = httpx.URL(endpoint)
    if parsed.host != "127.0.0.1" or parsed.scheme != "http":
        raise OllamaGatewayError("Only loopback http://127.0.0.1 Ollama endpoints are permitted.", status=403)
    return endpoint


def _extract_max_context(show_data: dict[str, Any]) -> int:
    model_info = show_data.get("model_info")
    if isinstance(model_info, dict):
        for key, value in model_info.items():
            if isinstance(key, str) and key.endswith(".context_length"):
                try:
                    ctx = int(value)
                    if ctx > 0:
                        return ctx
                except (TypeError, ValueError):
                    continue
    params = str(show_data.get("parameters") or "")
    match = re.search(r"\bnum_ctx\s+(\d+)\b", params)
    if match:
        return max(512, int(match.group(1)))
    return 4096


def _extract_capabilities(
    model_name: str,
    family: str,
    show_data: dict[str, Any],
) -> list[str]:
    raw_caps = show_data.get("capabilities")
    caps: list[str] = []
    if isinstance(raw_caps, list):
        for item in raw_caps:
            if isinstance(item, str) and item.strip() and item.strip() not in caps:
                caps.append(item.strip().lower())

    model_info = show_data.get("model_info") if isinstance(show_data.get("model_info"), dict) else {}
    template = str(show_data.get("template") or "").lower()
    lower_name = model_name.lower()
    lower_family = family.lower()

    is_embedding = (
        "embedding" in caps
        or bool(_EMBED_NAME_RE.search(lower_name))
        or lower_family in {"nomic-bert", "bert", "bge"}
    )
    if is_embedding and "embedding" not in caps:
        caps.append("embedding")

    is_vision = (
        "vision" in caps
        or bool(show_data.get("projector_info"))
        or any(isinstance(k, str) and "vision." in k for k in model_info)
        or bool(_VISION_NAME_RE.search(lower_name))
    )
    if is_vision and "vision" not in caps:
        caps.append("vision")

    is_thinking = (
        "thinking" in caps
        or bool(_THINKING_NAME_RE.search(lower_name))
        or lower_family == "qwen3"
    )
    if is_thinking and "thinking" not in caps:
        caps.append("thinking")

    has_tools = (
        "tools" in caps
        or "<tool_call>" in template
        or ".tools" in template
        or "tool_calls" in template
    )
    if has_tools and not is_embedding and "tools" not in caps:
        caps.append("tools")

    if not is_embedding and "completion" not in caps:
        caps.append("completion")

    return caps


class OllamaGateway:
    """Async loopback-only client for local Ollama discovery, inference, and embeddings."""

    def __init__(self, http: httpx.AsyncClient, vault: Any | None = None) -> None:
        self.http = http
        self.vault = vault

    def _reject_if_remote(self, model_name: str, metadata: dict[str, Any] | None = None) -> None:
        if not model_name or not isinstance(model_name, str):
            raise OllamaGatewayError(
                "Model name must be a non-empty string.",
                status=422,
                retryable=False,
                error_code="invalid_model_name",
            )
        if remote_ollama_model(model_name, metadata):
            raise OllamaGatewayError(
                f"Rejected remote/cloud Ollama model '{model_name}'. Only local models are permitted.",
                status=403,
                retryable=False,
                error_code="remote_model_rejected",
            )

    async def discover_models(self, settings: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Query local Ollama /api/tags and /api/show and return normalized local model records."""
        endpoint = ollama_endpoint(settings)
        try:
            tags_resp = await self.http.get(f"{endpoint}/api/tags", timeout=8.0)
        except httpx.TimeoutException as exc:
            raise OllamaGatewayError(
                "Timed out querying local Ollama /api/tags.",
                status=504,
                retryable=True,
                error_code="ollama_timeout",
            ) from exc
        except httpx.RequestError as exc:
            raise OllamaGatewayError(
                f"Local Ollama service unreachable at {endpoint}: {exc}",
                status=503,
                retryable=True,
                error_code="ollama_offline",
            ) from exc

        if tags_resp.status_code >= 400:
            raise OllamaGatewayError(
                f"Ollama /api/tags failed with status {tags_resp.status_code}.",
                status=tags_resp.status_code,
                retryable=tags_resp.status_code >= 500,
            )

        payload = tags_resp.json()
        raw_models = payload.get("models") if isinstance(payload, dict) else []
        if not isinstance(raw_models, list):
            return []

        discovered: list[dict[str, Any]] = []
        for entry in raw_models:
            if not isinstance(entry, dict):
                continue
            model_name = str(entry.get("name") or entry.get("model") or "").strip()
            if not model_name or remote_ollama_model(model_name, entry):
                continue

            show_data: dict[str, Any] = {}
            try:
                show_resp = await self.http.post(
                    f"{endpoint}/api/show",
                    json={"model": model_name},
                    timeout=8.0,
                )
                if show_resp.status_code == 200:
                    parsed_show = show_resp.json()
                    if isinstance(parsed_show, dict):
                        show_data = parsed_show
            except (httpx.RequestError, ValueError):
                show_data = {}

            if remote_ollama_model(model_name, show_data):
                continue

            tag_details = entry.get("details") if isinstance(entry.get("details"), dict) else {}
            show_details = show_data.get("details") if isinstance(show_data.get("details"), dict) else {}
            details = {**tag_details, **show_details}

            family = str(details.get("family") or "").strip()
            parameter_size = str(details.get("parameter_size") or "").strip()
            quantization = str(
                details.get("quantization_level") or details.get("quantization") or ""
            ).strip()
            disk_bytes = int(entry.get("size") or 0)
            max_context_tokens = _extract_max_context(show_data)
            capabilities = _extract_capabilities(model_name, family, show_data)
            license_raw = str(show_data.get("license") or "")
            lic = classify_license(license_raw)

            is_embedding = "embedding" in capabilities
            is_vision = "vision" in capabilities
            is_thinking = "thinking" in capabilities
            promoted_set = {
                str(m).strip().lower()
                for m in ((settings or {}).get("promoted_experimental_models") or [])
            }
            is_experimental = (
                "larp-engineer" in model_name.lower()
                and model_name.lower() not in promoted_set
            )

            discovered.append(
                {
                    "provider": "ollama",
                    "model_name": model_name,
                    "family": family,
                    "parameter_size": parameter_size,
                    "quantization": quantization,
                    "disk_bytes": disk_bytes,
                    "max_context_tokens": max_context_tokens,
                    "capabilities": capabilities,
                    "license_name": lic.license_name,
                    "license_class": lic.license_class,
                    "license_raw": license_raw[:500],
                    "commercial_authorized": lic.commercial_authorized,
                    "is_embedding": is_embedding,
                    "is_vision": is_vision,
                    "is_thinking": is_thinking,
                    "is_experimental": is_experimental,
                    "digest": str(entry.get("digest") or ""),
                }
            )
        return discovered

    async def ollama_status(self, settings: dict[str, Any] | None = None) -> dict[str, Any]:
        """Query Ollama /api/ps to inspect online status and currently resident models."""
        endpoint = ollama_endpoint(settings)
        try:
            resp = await self.http.get(f"{endpoint}/api/ps", timeout=2.5)
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            return {"online": False, "active": [], "endpoint": endpoint, "error": str(exc)}

        if resp.status_code >= 400:
            return {
                "online": False,
                "active": [],
                "endpoint": endpoint,
                "error": f"HTTP {resp.status_code}",
            }

        try:
            data = resp.json()
        except ValueError:
            return {"online": True, "active": [], "endpoint": endpoint}

        models = data.get("models") if isinstance(data, dict) else []
        active: list[dict[str, Any]] = []
        if isinstance(models, list):
            for item in models:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or item.get("model") or "").strip()
                if not name:
                    continue
                active.append(
                    {
                        "name": name,
                        "size": int(item.get("size") or 0),
                        "size_vram": int(item.get("size_vram") or 0),
                        "expires_at": str(item.get("expires_at") or ""),
                        "digest": str(item.get("digest") or ""),
                        "details": item.get("details") if isinstance(item.get("details"), dict) else {},
                    }
                )
        return {"online": True, "active": active, "endpoint": endpoint}

    async def unload_model(
        self, model_name: str, settings: dict[str, Any] | None = None
    ) -> bool:
        """Request immediate unload of a resident Ollama model via keep_alive=0."""
        self._reject_if_remote(model_name)
        endpoint = ollama_endpoint(settings)
        for path, payload in (
            (
                "/api/generate",
                {"model": model_name, "prompt": "", "keep_alive": 0, "stream": False},
            ),
            (
                "/api/chat",
                {"model": model_name, "messages": [], "keep_alive": 0, "stream": False},
            ),
        ):
            try:
                resp = await self.http.post(f"{endpoint}{path}", json=payload, timeout=5.0)
                if resp.status_code == 200:
                    return True
            except (httpx.TimeoutException, httpx.RequestError):
                return False
        return False

    async def chat_once(
        self,
        model: str,
        settings: dict[str, Any] | None,
        messages: list[dict[str, Any]],
        system: str = "",
        temperature: float = 0.2,
        max_tokens: int = 1024,
        num_ctx: int = 4096,
        num_gpu: int | None = None,
        think: bool | None = None,
        keep_alive: str = "90s",
        response_format: str | dict[str, Any] | None = None,
        timeout_seconds: float = 120.0,
        cancel_event: asyncio.Event | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """Execute a single non-streaming /api/chat completion with cancellation and metrics."""
        self._reject_if_remote(model)
        if cancel_event is not None and cancel_event.is_set():
            raise InferenceCancelledError("Inference cancelled before dispatch.")

        endpoint = ollama_endpoint(settings)
        payload_messages: list[dict[str, Any]] = []
        if system.strip():
            payload_messages.append({"role": "system", "content": system})
        for msg in messages:
            if isinstance(msg, dict):
                payload_messages.append({"role": msg.get("role", "user"), "content": msg.get("content", "")})

        options: dict[str, Any] = {
            "num_ctx": int(num_ctx),
            "num_predict": int(max_tokens),
            "temperature": float(temperature),
        }
        if num_gpu is not None:
            options["num_gpu"] = int(num_gpu)

        payload: dict[str, Any] = {
            "model": model,
            "messages": payload_messages,
            "stream": False,
            "keep_alive": keep_alive,
            "options": options,
        }
        if think is not None:
            payload["think"] = bool(think)
        if response_format is not None:
            payload["format"] = response_format

        timeout = httpx.Timeout(timeout_seconds, connect=5.0)
        started = time.monotonic()

        async def _send() -> httpx.Response:
            return await self.http.post(f"{endpoint}/api/chat", json=payload, timeout=timeout)

        try:
            if cancel_event is None:
                resp = await _send()
            else:
                post_task = asyncio.create_task(_send())
                cancel_task = asyncio.create_task(cancel_event.wait())
                done, pending = await asyncio.wait(
                    {post_task, cancel_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()
                    try:
                        await task
                    except BaseException:
                        pass
                if cancel_task in done and cancel_event.is_set():
                    raise InferenceCancelledError("Inference cancelled while waiting for Ollama response.")
                resp = post_task.result()
        except InferenceCancelledError:
            raise
        except httpx.TimeoutException as exc:
            raise OllamaGatewayError(
                f"Ollama /api/chat timed out after {timeout_seconds}s for {model}.",
                status=504,
                retryable=True,
                error_code="chat_timeout",
            ) from exc
        except httpx.RequestError as exc:
            raise OllamaGatewayError(
                f"Ollama /api/chat connection failed: {exc}",
                status=503,
                retryable=True,
                error_code="ollama_offline",
            ) from exc

        elapsed_ms = (time.monotonic() - started) * 1000.0
        try:
            data = resp.json()
        except ValueError as exc:
            raise OllamaGatewayError(
                f"Ollama returned invalid JSON (HTTP {resp.status_code}).",
                status=502,
                retryable=resp.status_code >= 500,
            ) from exc

        if resp.status_code >= 400 or (isinstance(data, dict) and data.get("error")):
            err_msg = str(
                (data.get("error") if isinstance(data, dict) else None)
                or f"Ollama HTTP {resp.status_code}"
            )
            low = err_msg.casefold()
            is_oom = any(tok in low for tok in ("memory", "vram", "cuda", "out of memory", "allocate"))
            retryable = resp.status_code >= 500 or is_oom
            status = 503 if is_oom else (404 if resp.status_code == 404 else resp.status_code or 502)
            raise OllamaGatewayError(
                err_msg,
                status=status,
                retryable=retryable,
                error_code="insufficient_memory" if is_oom else "ollama_api_error",
            )

        message_obj = data.get("message") if isinstance(data.get("message"), dict) else {}
        text = str(message_obj.get("content") or data.get("response") or "")
        thinking_raw = str(message_obj.get("thinking") or "")

        prompt_eval_count = int(data.get("prompt_eval_count") or 0)
        eval_count = int(data.get("eval_count") or 0)
        eval_duration_ns = int(data.get("eval_duration") or 0)
        total_duration_ns = int(data.get("total_duration") or 0)

        latency_ms = round(
            (total_duration_ns / 1_000_000.0) if total_duration_ns > 0 else elapsed_ms,
            2,
        )
        if eval_count > 0 and eval_duration_ns > 0:
            tokens_per_sec = round(eval_count / (eval_duration_ns / 1_000_000_000.0), 2)
        elif eval_count > 0 and latency_ms > 0:
            tokens_per_sec = round(eval_count / max(latency_ms / 1000.0, 0.001), 2)
        else:
            tokens_per_sec = 0.0

        done_reason = str(
            data.get("done_reason") or ("stop" if data.get("done") else "unknown")
        )
        metrics: dict[str, Any] = {
            "model": model,
            "prompt_eval_count": prompt_eval_count,
            "eval_count": eval_count,
            "tokens_per_sec": tokens_per_sec,
            "latency_ms": latency_ms,
            "done_reason": done_reason,
            "thinking_present": bool(thinking_raw.strip()),
        }
        return text, metrics

    async def embed_texts(
        self,
        model: str,
        settings: dict[str, Any] | None,
        texts: list[str],
        *,
        force_cpu: bool = True,
    ) -> list[list[float]]:
        """Compute embedding vectors via /api/embed with /api/embeddings fallback."""
        self._reject_if_remote(model)
        if not texts:
            return []

        endpoint = ollama_endpoint(settings)
        options = {"num_gpu": 0} if force_cpu else {}
        payload: dict[str, Any] = {
            "model": model,
            "input": texts,
            "keep_alive": "60s",
        }
        if options:
            payload["options"] = options

        try:
            resp = await self.http.post(f"{endpoint}/api/embed", json=payload, timeout=30.0)
            if resp.status_code == 200:
                data = resp.json()
                embeddings = data.get("embeddings") if isinstance(data, dict) else None
                if isinstance(embeddings, list) and len(embeddings) == len(texts):
                    return [[float(x) for x in vec] for vec in embeddings]
            if resp.status_code not in (404, 405):
                err = ""
                try:
                    err = str(resp.json().get("error") or "")
                except ValueError:
                    err = f"HTTP {resp.status_code}"
                raise OllamaGatewayError(
                    f"Ollama /api/embed failed for {model}: {err}",
                    status=resp.status_code,
                    retryable=resp.status_code >= 500,
                )
        except httpx.TimeoutException as exc:
            raise OllamaGatewayError("Timed out calling Ollama /api/embed.", status=504, retryable=True) from exc
        except httpx.RequestError as exc:
            raise OllamaGatewayError(f"Ollama /api/embed unreachable: {exc}", status=503, retryable=True) from exc

        # Fallback to legacy /api/embeddings endpoint per text.
        vectors: list[list[float]] = []
        for text in texts:
            legacy_payload: dict[str, Any] = {"model": model, "prompt": text, "keep_alive": "60s"}
            if options:
                legacy_payload["options"] = options
            try:
                legacy_resp = await self.http.post(
                    f"{endpoint}/api/embeddings",
                    json=legacy_payload,
                    timeout=20.0,
                )
            except httpx.RequestError as exc:
                raise OllamaGatewayError(f"Ollama /api/embeddings unreachable: {exc}", status=503, retryable=True) from exc
            if legacy_resp.status_code >= 400:
                raise OllamaGatewayError(
                    f"Ollama /api/embeddings failed with HTTP {legacy_resp.status_code}.",
                    status=legacy_resp.status_code,
                    retryable=legacy_resp.status_code >= 500,
                )
            data = legacy_resp.json()
            vec = data.get("embedding") if isinstance(data, dict) else None
            if not isinstance(vec, list):
                raise OllamaGatewayError("Malformed embedding vector from Ollama.", status=502)
            vectors.append([float(x) for x in vec])
        return vectors
