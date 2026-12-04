"""Gemini adapter with a separate system instruction and bounded responses."""
import json
import logging
import math
import re
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from http.client import HTTPException
from socket import gaierror
from time import monotonic, sleep
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from .errors import (
    ModelAccessDenied, ModelAuthenticationError, ModelInvalidJSON, ModelInvalidResponse, ModelInvalidSchema,
    ModelNetworkError, ModelNotFound, ModelRateLimited, ModelRequestRejected, ModelSchemaRejected,
    AssistantError, ModelServiceUnavailable, ModelTimeout, ModelUnavailable,
)
from ..gemini_api import DEFAULT_MODEL, ENDPOINT  # noqa: F401  DEFAULT_MODEL은 다른 모듈이 여기서 가져다 쓴다
from .prompts import UNTRUSTED_DATA

_ENDPOINT = ENDPOINT
_MAX_RESPONSE = 128 * 1024
MAX_503_RETRIES = 2
DEFAULT_REQUEST_BUDGET = 12
WEB_MODEL_TIMEOUT = 30
# 대화형 호출은 보통 1~5초에 끝난다. 응답이 15초 넘게 멈추면 끊고 한 번 다시 보낸다(2026-11-30 운영에서 30초 멈춤 뒤 504).
# 긴 JSON을 만드는 맞춤 노드 생성(startup_nodes)만 WEB_MODEL_TIMEOUT을 그대로 쓴다.
INTERACTIVE_TIMEOUT = 15
MAX_TIMEOUT_RETRIES = 1
WEB_REQUEST_BUDGET = 90
WEB_MEMORY_BUDGET = 12
TIMEOUT_MESSAGE = "AI 응답 시간이 초과됐어요. 잠시 후 같은 질문을 다시 보내 주세요."
_LOGGER = logging.getLogger(__name__)
_NON_TEXT_MODEL = re.compile(r"-(?:live|audio|tts|image|embedding|robotics|transcribe|omni|nano-banana)(?:-|$)")
_AUTH_REASONS = {"API_KEY_INVALID", "API_KEY_EXPIRED", "API_KEY_NOT_FOUND"}
_ERROR_CODES = _AUTH_REASONS | {
    "API_KEY_SERVICE_BLOCKED", "API_KEY_HTTP_REFERRER_BLOCKED", "API_KEY_IP_ADDRESS_BLOCKED",
    "FREE_TIER_VERIFICATION_REQUIRED", "SERVICE_DISABLED", "BILLING_DISABLED",
    "UNAUTHENTICATED", "PERMISSION_DENIED", "INVALID_ARGUMENT", "NOT_FOUND",
    "RESOURCE_EXHAUSTED", "UNAVAILABLE", "DEADLINE_EXCEEDED", "INTERNAL",
}
_BLOCK_REASONS = {"SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT", "OTHER", "IMAGE_SAFETY", "MODEL_ARMOR"}
_FINISH_REASONS = _BLOCK_REASONS | {"MAX_TOKENS", "RECITATION", "SPII", "LANGUAGE"}
_SCHEMA_PATH = re.compile(r"\bresponse[_ ]?(?:json[_ ]?)?schema\b", re.I)
_SCHEMA_FIELD = re.compile(
    r"\bgeneration_?config\.(response_?(?:json_?)?schema)"
    r"((?:\.[A-Za-z_$][\w$]*|\[[A-Za-z_][\w]*\]|\[[0-9]{1,4}\])*)", re.I | re.ASCII,
)
_SCHEMA_ATTRIBUTES = {
    re.sub(r"([A-Z])", r"_\1", name).lower(): name for name in (
        "properties", "items", "required", "enum", "type", "nullable", "format", "title", "description",
        "additionalProperties", "patternProperties", "minLength", "maxLength", "minItems", "maxItems",
        "minProperties", "maxProperties", "uniqueItems", "minimum", "maximum", "pattern", "default",
        "anyOf", "oneOf", "allOf", "propertyOrdering", "prefixItems", "$ref", "$defs", "$id", "$anchor",
    )
}
_SCHEMA_ATTRIBUTE_ALIASES = {**_SCHEMA_ATTRIBUTES, **{name.lower(): name for name in _SCHEMA_ATTRIBUTES.values()}}
_UNKNOWN_ATTRIBUTE = re.compile(r'Unknown name ["\']([\w$]+)["\']', re.I | re.ASCII)
_SCHEMA_ISSUES = {
    "empty_value": re.compile(r"\b(?:cannot\s+be\s+empty|must\s+(?:be\s+non[- ]?empty|not\s+be\s+empty))\b", re.I),
    "missing_required": re.compile(r"\b(?:field\s+is\s+required|missing\s+required)\b", re.I),
    "invalid_type": re.compile(r"\b(?:only\s+allowed\s+for|invalid\s+type|expected\s+type)\b", re.I),
    "schema_too_complex": re.compile(r"\b(?:too\s+(?:complex|many\s+states)|complexity\s+limit)\b", re.I),
}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # One transport attempt must never turn into another request outside its budget.
        return None


urlopen = build_opener(_NoRedirect()).open


class LanguageModel(Protocol):
    def generate(self, instruction: str, data: dict, schema: dict) -> dict: ...


@dataclass
class _RequestMetrics:
    started: float
    request_id: str = field(default_factory=lambda: uuid4().hex)
    model: str = "-"
    upstream_status: int | None = None
    calls: int = 0
    attempts: int = 0
    upstream_seconds: float = 0
    backoff_seconds: float = 0
    local_phases: dict[str, float] = field(default_factory=dict)


_METRICS: ContextVar[_RequestMetrics | None] = ContextVar("gemini_metrics", default=None)
_STAGE = ContextVar("gemini_stage", default="generation")


def _ms(seconds: float) -> int:
    return round(seconds * 1000)


def _log(stage: str, line: str, *args):
    # Uvicorn's default config has no root handler for application loggers.
    logger = _LOGGER if _LOGGER.hasHandlers() else logging.getLogger("uvicorn.error")
    metrics = _METRICS.get()
    logger.info("gemini request_id=%s model=%s stage=%s " + line,
                metrics.request_id if metrics else "-", metrics.model if metrics else "-", stage, *args)


def model_validation(stage: str, valid: bool):
    metrics = _METRICS.get()
    _log(stage, "phase=schema_validation valid=%s upstream_status=%s",
         "true" if valid else "false", metrics.upstream_status if metrics else None)


@contextmanager
def model_request(stage: str, *, log_empty: bool = False):
    """Share timing and retry budget across model calls in one assistant operation."""
    if _METRICS.get() is not None:
        yield _METRICS.get().request_id
        return
    metrics = _RequestMetrics(started=monotonic())
    token = _METRICS.set(metrics)
    error_code = "none"
    try:
        yield metrics.request_id
    except AssistantError as error:
        error_code = error.code
        raise
    except Exception:
        error_code = "internal_error"
        raise
    finally:
        elapsed = monotonic() - metrics.started
        if log_empty or metrics.calls or "draft_render" in metrics.local_phases:
            for phase, duration in metrics.local_phases.items():
                _log(stage, "phase=%s elapsed_ms=%d", phase, _ms(duration))
            _log(
                stage, "elapsed_ms=%d local_ms=%d upstream_ms=%d backoff_ms=%d calls=%d attempts=%d error=%s",
                _ms(elapsed), _ms(max(0, elapsed - metrics.upstream_seconds - metrics.backoff_seconds)),
                _ms(metrics.upstream_seconds), _ms(metrics.backoff_seconds), metrics.calls, metrics.attempts, error_code,
            )
        _METRICS.reset(token)


@contextmanager
def model_phase(phase: str):
    metrics = _METRICS.get()
    if metrics is None:
        yield
        return
    started = monotonic()
    try:
        yield
    finally:
        metrics.local_phases[phase] = metrics.local_phases.get(phase, 0) + monotonic() - started


def generate_for(model: LanguageModel, stage: str, instruction: str, data: dict, schema: dict) -> dict:
    token = _STAGE.set(stage)
    try:
        return model.generate(instruction, data, schema)
    finally:
        _STAGE.reset(token)


class RoutedModel:
    """Choose a provider model by operation without making a classification call."""

    def __init__(self, default: LanguageModel, consultation: LanguageModel, extraction: LanguageModel):
        self.default = default
        self.consultation = consultation
        self.extraction = extraction

    def generate(self, instruction: str, data: dict, schema: dict) -> dict:
        stage = _STAGE.get()
        if stage in {"consultation", "consultation_with_memory", "startup_quests", "opportunity_analysis", "startup_application"}:
            model = self.consultation
        elif stage in {"memory", "startup_fields", "field_matching", "search_query"}:
            model = self.extraction
        else:
            model = self.default
        return model.generate(instruction, data, schema)


def _safe_schema_field(path: str, request_schema: dict) -> str | None:
    match = _SCHEMA_FIELD.search(path)
    if not match:
        return None
    root = "responseJsonSchema" if "json" in match[1].lower() else "responseSchema"
    field_path = f"generationConfig.{root}"
    node = request_schema
    previous = None
    for token in re.findall(r"[^.\[\]]+", match[2])[:12]:
        if previous == "properties":
            # Only echo property names declared by the application in this request.
            if token not in node.get("properties", {}):
                break
            field_path += f".{token}"
            node = node["properties"][token]
            previous = None
        elif token.isascii() and token.isdecimal() and previous in ("enum", "required", "anyOf", "oneOf", "allOf", "prefixItems"):
            items = node.get(previous)
            index = int(token)
            if not isinstance(items, list) or index >= len(items):
                break
            field_path += f"[{index}]"
            node = items[index] if isinstance(items[index], dict) else {}
            previous = None
        elif attribute := _SCHEMA_ATTRIBUTE_ALIASES.get(token.lower()):
            field_path += f".{attribute}"
            previous = attribute
            if attribute == "items":
                node = node.get(attribute, {})
        else:
            break
    return field_path


def _schema_diagnostic(path: str, message: str, request_schema: dict) -> str | None:
    safe_path = _safe_schema_field(path, request_schema)
    if safe_path is None:
        return None
    diagnostic = [f"schema_path={safe_path}"]
    unknown = _UNKNOWN_ATTRIBUTE.search(message)
    if unknown:
        diagnostic.append("schema_issue=unsupported_attribute")
        attribute = _SCHEMA_ATTRIBUTE_ALIASES.get(unknown[1].lower())
        if attribute:
            diagnostic.append(f"unsupported_attribute={attribute}")
    else:
        for issue, pattern in _SCHEMA_ISSUES.items():
            if pattern.search(message):
                diagnostic.append(f"schema_issue={issue}")
                break
    return " ".join(diagnostic)


def _error_details(error: HTTPError, request_body: bytes | None) -> tuple[str | None, bool, tuple[str, ...]]:
    # Never put the provider's free text, values, or arbitrary field names into diagnostics.
    if error.fp is None:
        return None, False, ()
    try:
        with error:
            raw = error.read(8193)
        if len(raw) > 8192:
            return None, False, ()
        body = json.loads(raw)["error"]
        status = body.get("status")
        reason = status if isinstance(status, str) and status in _ERROR_CODES else None
        schema = False
        diagnostics = []
        request_schema = {}
        if error.code == 400 and request_body:
            config = json.loads(request_body).get("generationConfig", {})
            request_schema = config.get("responseSchema") or config.get("responseJsonSchema") or {}
        for detail in body.get("details") or []:
            if isinstance(detail, dict):
                code = detail.get("reason")
                if isinstance(code, str) and code in _ERROR_CODES and reason not in _AUTH_REASONS:
                    reason = code
                for violation in detail.get("fieldViolations") or []:
                    path = violation.get("field") if isinstance(violation, dict) else None
                    if isinstance(path, str) and _SCHEMA_PATH.search(path):
                        schema = True
                        description = violation.get("description")
                        diagnostics.append(_schema_diagnostic(path, description if isinstance(description, str) else "",
                                                              request_schema))
        # Some INVALID_ARGUMENT responses only include the field in the provider message.
        message = body.get("message")
        if isinstance(message, str) and _SCHEMA_PATH.search(message):
            schema = True
            diagnostics.extend(_schema_diagnostic(line, line, request_schema) for line in message.splitlines())
        return reason, schema, tuple(dict.fromkeys(item for item in diagnostics if item))[:4]
    except (OSError, HTTPException, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return None, False, ()


def _http_failure(error: HTTPError, operation: str, request_body: bytes | None) -> ModelUnavailable:
    status = error.code
    reason, schema, diagnostics = _error_details(error, request_body)
    context = {"upstream_status": status, "operation": operation, "reason": reason}
    if status == 401 or reason in _AUTH_REASONS:
        return ModelAuthenticationError("Gemini API 인증을 확인해 주세요.", **context)
    if status == 403:
        return ModelAccessDenied("Gemini 프로젝트 또는 모델에 접근할 수 없어요.", **context)
    if status == 404:
        return ModelNotFound("지정한 Gemini 모델 또는 API 경로를 찾을 수 없어요.", **context)
    if status == 429:
        return ModelRateLimited("AI 요청이 많아요. 잠시 후 다시 시도해 주세요.", **context)
    if status in (408, 504):
        return ModelTimeout(TIMEOUT_MESSAGE, **context)
    if status == 503:
        return ModelServiceUnavailable("AI 서비스가 일시적으로 응답하지 않아요. 잠시 후 다시 시도해 주세요.", **context)
    if status == 400 and schema:
        return ModelSchemaRejected("Gemini가 구조화 응답 스키마를 받아들이지 않았어요.",
                                   schema_diagnostics=diagnostics, **context)
    if 400 <= status < 500:
        return ModelRequestRejected("Gemini가 요청을 받아들이지 않았어요.", **context)
    return ModelUnavailable("AI 응답을 만들 수 없어요.", **context)


def _network_reason(error) -> str | None:
    if isinstance(error, PermissionError):
        return "network_permission"
    if isinstance(error, gaierror):
        return "dns_resolution"
    if isinstance(error, ConnectionRefusedError):
        return "connection_refused"
    return None


class GeminiModel:
    def __init__(
        self, api_key: str, model: str, timeout: float = 8, *,
        request_budget: float = DEFAULT_REQUEST_BUDGET,
        memory_budget: float | None = None,
        max_503_retries: int = MAX_503_RETRIES,
        before_request: Callable[[str, int], None] | None = None,
    ):
        if not api_key or not re.fullmatch(r"gemini-[A-Za-z0-9.-]+", model):
            raise ValueError("Gemini 모델과 인증 설정이 필요합니다.")
        if max_503_retries not in range(MAX_503_RETRIES + 1):
            raise ValueError("Gemini 503 재시도는 0~2회로 설정해 주세요.")
        if not (math.isfinite(timeout) and timeout > 0 and math.isfinite(request_budget) and request_budget > 0):
            raise ValueError("Gemini 시간 제한은 양수여야 합니다.")
        if memory_budget is not None and not (math.isfinite(memory_budget) and 0 < memory_budget < request_budget):
            raise ValueError("Gemini 기억 추출 예산은 전체 예산보다 작아야 합니다.")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.request_budget = request_budget
        self.memory_budget = memory_budget
        self.max_503_retries = max_503_retries
        self.before_request = before_request

    def _request(self, operation: str, body: bytes | None = None, *, retry: int = 0,
                 deadline: float | None = None) -> tuple[dict, int]:
        generate = body is not None
        stage = _STAGE.get() if generate else operation
        metrics = _METRICS.get()
        metrics.model = self.model
        metrics.upstream_status = None
        if deadline is None:
            deadline = metrics.started + self.request_budget
        wait = 2 ** (retry - 1) if retry else 0
        if deadline - monotonic() <= wait:
            raise self._budget_timeout(stage, operation)
        url = f"{_ENDPOINT}/{self.model}" + (":generateContent" if generate else "")
        if operation == "models.list":
            url = f"{_ENDPOINT}?pageSize=200&fields=models(name,supportedGenerationMethods),nextPageToken"
        request = Request(
            url, data=body,
            headers={"Content-Type": "application/json"} if generate else {},
            method="POST" if generate else "GET",
        )
        request.add_unredirected_header("x-goog-api-key", self.api_key)
        if wait:
            waiting = monotonic()
            sleep(wait)
            metrics.backoff_seconds += monotonic() - waiting
        limit = self.timeout if not generate or stage == "startup_nodes" else min(self.timeout, INTERACTIVE_TIMEOUT)
        timeout = min(limit, deadline - monotonic())
        if timeout <= 0:
            raise self._budget_timeout(stage, operation)
        if self.before_request is not None:
            self.before_request(operation, retry)
        metrics.attempts += 1
        transport_started = monotonic()
        status = None
        phase = "upstream_open"
        try:
            with urlopen(request, timeout=timeout) as response:
                status = getattr(response, "status", 200)
                metrics.upstream_status = status
                self._log_transport(stage, phase, transport_started, metrics, retry, body, timeout, status)
                phase, transport_started = "upstream_read", monotonic()
                if transport_started < deadline:
                    raw = response.read(_MAX_RESPONSE + 1)
                else:
                    raw = b""
        except HTTPError as error:
            failure = _http_failure(error, operation, body)
        except TimeoutError:
            failure = ModelTimeout(TIMEOUT_MESSAGE, upstream_status=status, operation=operation, reason="socket_timeout")
        except URLError as error:
            if isinstance(error.reason, TimeoutError):
                failure = ModelTimeout(TIMEOUT_MESSAGE, operation=operation, reason="socket_timeout")
            else:
                failure = ModelNetworkError("AI 서비스에 연결할 수 없어요. 잠시 후 다시 시도해 주세요.",
                                            operation=operation, reason=_network_reason(error.reason))
        except (OSError, HTTPException) as error:
            failure = ModelNetworkError("AI 서비스 연결이 끊겼어요. 잠시 후 다시 시도해 주세요.",
                                        upstream_status=status, operation=operation, reason=_network_reason(error))
        else:
            failure = None
        self._log_transport(stage, phase, transport_started, metrics, retry, body, timeout, status, failure)
        if failure:
            failure.phase = phase
            if isinstance(failure, ModelSchemaRejected):
                for detail in failure.schema_diagnostics or ("schema_diagnostics=unavailable",):
                    _log(stage, "phase=upstream_schema %s", detail)
            raise failure from None
        if monotonic() >= deadline:
            raise self._budget_timeout(stage, operation, status)

        with model_phase("http_decode"):
            try:
                payload = self._decode(raw, status, operation)
            except ModelInvalidResponse as error:
                error.phase = "http_decode"
                _log(stage, "phase=http_decode upstream_status=%d parsed=false reason=%s", status, error.reason)
                raise
            _log(stage, "phase=http_decode upstream_status=%d parsed=true", status)
            return payload, status

    @staticmethod
    def _budget_timeout(stage, operation, status=None):
        _log(stage, "phase=budget timeout_ms=0 error=model_timeout")
        return ModelTimeout(TIMEOUT_MESSAGE, upstream_status=status, operation=operation,
                            reason="request_budget", phase="budget")

    @staticmethod
    def _log_transport(stage, phase, started, metrics, retry, body, timeout, status, error=None):
        duration = monotonic() - started
        metrics.upstream_seconds += duration
        if isinstance(error, ModelTimeout):
            error_type = "upstream_timeout" if error.upstream_status in (408, 504) else "socket_timeout"
        else:
            error_type = error.code if error else "none"
        _log(
            stage, "phase=%s elapsed_ms=%d attempt=%d retry=%d request_bytes=%d timeout_ms=%d "
            "error=%s type=%s upstream_status=%s reason=%s message=%r request_type=%s",
            phase, _ms(duration), metrics.attempts, retry, len(body or b""), _ms(timeout),
            error.code if error else "none", error_type, error.upstream_status if error else status,
            error.reason if error else None, str(error) if error else "",
            ("text" if stage == "probe" else "structured") if body is not None else "metadata",
        )

    @staticmethod
    def _decode(raw, status, operation):
        context = {"upstream_status": status, "operation": operation}
        if len(raw) > _MAX_RESPONSE:
            raise ModelInvalidResponse("AI 응답이 허용 크기를 초과했어요.", reason="response_size", **context)
        try:
            payload = json.loads(raw)
        except (ValueError, RecursionError):
            raise ModelInvalidJSON("Gemini HTTP 응답을 JSON으로 해석할 수 없어요.",
                                   reason="response_json", **context) from None
        if not isinstance(payload, dict):
            raise ModelInvalidResponse("알 수 없는 Gemini 응답 구조예요.", reason="response_shape", **context)
        return payload

    @model_request("model_metadata")
    def check_access(self) -> bool:
        """Check metadata visibility and whether the model advertises generateContent."""
        _METRICS.get().calls += 1
        payload, status = self._request("models.get")
        methods = payload.get("supportedGenerationMethods")
        if payload.get("name") != f"models/{self.model}" or not isinstance(methods, list):
            raise ModelInvalidResponse("모델 메타데이터를 확인할 수 없어요.",
                                       upstream_status=status, operation="models.get", reason="model_metadata")
        return "generateContent" in methods

    @model_request("model_metadata")
    def list_alternatives(self) -> tuple[list[str], bool]:
        """Read one page of model metadata without generating or selecting a replacement."""
        _METRICS.get().calls += 1
        payload, status = self._request("models.list")
        entries = payload.get("models", [])
        if not isinstance(entries, list):
            raise ModelInvalidResponse("Gemini 모델 목록을 해석할 수 없어요.",
                                       upstream_status=status, operation="models.list", reason="model_metadata")
        alternatives = set()
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            name, methods = entry.get("name"), entry.get("supportedGenerationMethods")
            if not isinstance(name, str) or not re.fullmatch(r"models/gemini-[a-z0-9.-]+", name):
                continue
            model_id = name.removeprefix("models/")
            if (model_id != self.model and not _NON_TEXT_MODEL.search(model_id)
                    and isinstance(methods, list) and "generateContent" in methods):
                alternatives.add(model_id)
        return sorted(alternatives), bool(payload.get("nextPageToken"))

    def _generate(self, body: dict) -> tuple[dict, int]:
        # Only retry the provider request. The assistant owns a single later state commit.
        metrics = _METRICS.get()
        metrics.calls += 1
        metrics.model = self.model
        stage = _STAGE.get()
        deadline = metrics.started + self.request_budget
        max_retries = self.max_503_retries
        if stage == "memory" and self.memory_budget is not None:
            deadline = min(deadline, monotonic() + self.memory_budget)
            max_retries = 0
        with model_phase("request_encode"):
            body = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        retry = timeouts = 0
        while True:
            try:
                return self._request("generateContent", body, retry=retry, deadline=deadline)
            except ModelTimeout as error:
                # 응답이 멈춘 경우에만, 남은 예산이 있을 때 기다림 없이 한 번 다시 보낸다
                if (error.reason != "socket_timeout" or max_retries == 0 or timeouts == MAX_TIMEOUT_RETRIES
                        or deadline - monotonic() <= 1):
                    raise
                timeouts += 1
                _log(stage, "phase=timeout_retry attempt=%d", timeouts)
            except ModelServiceUnavailable as error:
                if error.upstream_status != 503 or retry == max_retries:
                    error.retries_taken = retry
                    raise
                delay = 2 ** retry
                if deadline - monotonic() <= delay:
                    error.retries_taken = retry
                    _log(stage, "phase=budget timeout_ms=0 error=%s", error.code)
                    raise
                retry += 1

    @model_request("probe")
    def probe_text(self) -> str:
        """Make a plain generation request with a fixed, non-personal prompt."""
        token = _STAGE.set("probe")
        started = monotonic()
        try:
            payload, status = self._generate({
                "contents": [{"role": "user", "parts": [{"text": "Reply with only the word OK."}]}],
                "generationConfig": {"maxOutputTokens": 128},
            })
            with model_phase("candidate_decode"):
                try:
                    answer = _candidate_text(payload, status)[0]
                except ModelInvalidResponse as error:
                    error.phase = "candidate_decode"
                    raise
                _log("probe", "phase=candidate_decode valid=true")
                return answer
        finally:
            _log("probe", "phase=generation request_type=text elapsed_ms=%d", _ms(monotonic() - started))
            _STAGE.reset(token)

    @model_request("generation")
    def generate(self, instruction: str, data: dict, schema: dict) -> dict:
        started = monotonic()
        error = None
        status = None
        try:
            with model_phase("request_encode"):
                data_json = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
            body = {
                "systemInstruction": {"parts": [{"text": f"{instruction}\n\n{UNTRUSTED_DATA}"}]},
                "contents": [{"role": "user", "parts": [{"text": data_json}]}],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "responseSchema": schema,
                    "maxOutputTokens": 8192 if _STAGE.get() == "startup_nodes" else 2048,
                    "temperature": 0.2,
                },
            }
            config = body["generationConfig"]
            if self.model in {"gemini-3.5-flash-lite", "gemini-3.8-flash"}:
                config.pop("temperature")
            if self.model == "gemini-3.8-flash":
                config.update(thinkingConfig={"thinkingLevel": "low"}, maxOutputTokens=4096)
            payload, status = self._generate(body)
            with model_phase("candidate_decode"):
                return self._result(payload, status)
        except ModelUnavailable as failure:
            error = failure
            raise
        finally:
            _log(_STAGE.get(), "phase=generation request_type=structured elapsed_ms=%d upstream_status=%s "
                 "error=%s reason=%s message=%r",
                 _ms(monotonic() - started), error.upstream_status if error else status,
                 error.code if error else "none", error.reason if error else None, str(error) if error else "")

    @staticmethod
    def _result(payload: dict, status: int) -> dict:
        usage = payload.get("usageMetadata")
        if isinstance(usage, dict):
            counts = [usage.get(name) for name in ("promptTokenCount", "candidatesTokenCount", "thoughtsTokenCount")]
            if any(type(count) is int and count >= 0 for count in counts):
                _log(_STAGE.get(), "phase=usage prompt_tokens=%d output_tokens=%d thinking_tokens=%d",
                     *(count if type(count) is int and count >= 0 else 0 for count in counts))
        context = {"upstream_status": status, "operation": "generateContent"}
        try:
            text, finish_reason = _candidate_text(payload, status)
        except ModelInvalidResponse as error:
            error.phase = "candidate_decode"
            raise
        try:
            result = json.loads(text)
        except (ValueError, RecursionError):
            _log(_STAGE.get(), "phase=candidate_json parsed=false")
            raise ModelInvalidJSON("Gemini 답변 텍스트를 JSON으로 해석할 수 없어요.",
                                   reason=finish_reason or "candidate_json", phase="candidate_json", **context) from None
        _log(_STAGE.get(), "phase=candidate_json parsed=true")
        if finish_reason:
            raise ModelInvalidResponse("Gemini가 응답 생성을 완료하지 못했어요.",
                                       reason=finish_reason, phase="candidate_decode", **context)
        if not isinstance(result, dict):
            model_validation(_STAGE.get(), False)
            raise ModelInvalidSchema("Gemini 답변은 JSON 객체여야 해요.", reason="candidate_json_shape",
                                     phase="schema_validation", **context)
        return result


def _candidate_text(payload: dict, status: int) -> tuple[str, str | None]:
    context = {"upstream_status": status, "operation": "generateContent"}
    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        feedback = payload.get("promptFeedback")
        reason = feedback.get("blockReason") if isinstance(feedback, dict) else None
        raise ModelInvalidResponse("Gemini가 답변 후보를 반환하지 않았어요.",
                                   reason=reason if isinstance(reason, str) and reason in _BLOCK_REASONS
                                   else "missing_candidate", **context)
    candidate = candidates[0]
    finish_reason = candidate.get("finishReason") if isinstance(candidate, dict) else None
    if not isinstance(finish_reason, str) or finish_reason not in _FINISH_REASONS:
        finish_reason = None
    try:
        parts = candidate["content"]["parts"]
        text = "".join(part.get("text", "") for part in parts if not part.get("thought"))
    except (KeyError, TypeError, AttributeError):
        text = ""
    if not text.strip():
        raise ModelInvalidResponse("Gemini 답변 후보에 텍스트가 없어요.",
                                   reason=finish_reason or "candidate_shape", **context)
    return text, finish_reason
