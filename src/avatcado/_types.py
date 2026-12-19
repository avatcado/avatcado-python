from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional, Tuple, Union

from avatcado._errors import ResponseError
from avatcado._wire import WireResponse, optional, required

if sys.version_info >= (3, 10):
    from typing import TypeGuard
else:
    from typing_extensions import TypeGuard


@dataclass
class Company:
    name: str = field(repr=False)
    address: Optional[str] = field(repr=False)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> Company:
        return cls(
            name=required(data, "name", "Company"),
            address=optional(data, "address"),
        )


@dataclass
class VatValidationResult:
    valid: bool
    vat_number: str = field(repr=False)
    country_code: str
    company: Optional[Company]
    consultation_number: Optional[str] = field(repr=False)
    requested_at: str

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> VatValidationResult:
        company_data = optional(data, "company", dict)
        company = Company.from_dict(company_data) if company_data is not None else None
        return cls(
            valid=required(data, "valid", "VatValidationResult", bool),
            vat_number=required(data, "vat_number", "VatValidationResult"),
            country_code=required(data, "country_code", "VatValidationResult"),
            company=company,
            consultation_number=optional(data, "consultation_number"),
            requested_at=required(data, "requested_at", "VatValidationResult"),
        )


# How a served validation result was obtained. Widened in 0.6.0: the narrower alias made
# ``meta.source_status == "fallback"`` a non-overlapping comparison under mypy --strict.
SourceStatus = Literal["live", "cached", "unavailable", "degraded", "fallback"]


@dataclass
class ResponseMeta:
    """Top-level ``meta`` of a successful response.

    Only ``request_id`` is guaranteed on every response. On a 200 from ``vat.validate()``
    the current API always sends ``source``, ``source_status``, ``cached`` and ``stale``;
    ``cached_at`` is present exactly when ``cached`` is true. ``mode`` is ``"test"`` with a
    test API key, ``request_duration_ms`` accompanies validate/batch responses and ``count``
    only ``rates.list()``. The batch envelope and the rates endpoints never carry the source
    fields (per-item batch metadata lives on :class:`BatchItemMeta`). Every field except
    ``request_id`` is ``None`` when the server omits it, e.g. on older API versions.

    ``source`` names the registry that produced the served data: ``vies``, ``hmrc``, ``bfs``,
    ``brreg``, ``abr``, a national registry (``anaf``, ``ares``, ``dgfip``, ``fssr``, ``furs``,
    ``kbo``, ``porezna``, ``prh``, ``rik``, ``vid``) when ``source_status`` is ``"fallback"``,
    or ``test`` in test mode. It is a free-form string rather than an enum: new registries
    appear without an SDK release. It is declared last to keep the positional
    parameter order of earlier releases.
    """

    request_id: str = field(repr=False)
    cached: Optional[bool] = None
    cached_at: Optional[str] = None
    stale: Optional[bool] = None
    source_status: Optional[SourceStatus] = None
    mode: Optional[Literal["test"]] = None
    request_duration_ms: Optional[int] = None
    count: Optional[int] = None
    source: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ResponseMeta:
        return cls(
            request_id=required(data, "request_id", "ResponseMeta"),
            cached=optional(data, "cached", bool),
            cached_at=optional(data, "cached_at"),
            stale=optional(data, "stale", bool),
            source_status=optional(data, "source_status"),
            mode=optional(data, "mode"),
            request_duration_ms=optional(data, "request_duration_ms", int),
            count=optional(data, "count", int),
            source=optional(data, "source"),
        )


# How an EORI answer was obtained: a fresh check, a cache hit, or (``unavailable``) the most
# recent stored answer served while the register was down.
EoriSourceStatus = Literal["live", "cached", "unavailable"]


@dataclass
class EoriValidationResult:
    """Result of ``eori.validate()``.

    ``company`` is ``None`` when the number is not valid, and ``None`` for a valid number whose
    holder did not consent to publication, which is common. ``eori_number`` is the normalized
    number that was checked: a Greek number sent with ``EL`` comes back with ``GR``.
    """

    valid: bool
    eori_number: str = field(repr=False)
    country_code: str
    company: Optional[Company]
    requested_at: str

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> EoriValidationResult:
        company_data = optional(data, "company", dict)
        company = Company.from_dict(company_data) if company_data is not None else None
        return cls(
            valid=required(data, "valid", "EoriValidationResult", bool),
            eori_number=required(data, "eori_number", "EoriValidationResult"),
            country_code=required(data, "country_code", "EoriValidationResult"),
            company=company,
            requested_at=required(data, "requested_at", "EoriValidationResult"),
        )


@dataclass
class EoriResponseMeta:
    """``meta`` of a successful ``eori.validate()`` response.

    ``source`` names the register that answered: ``ec_eos`` (the European Commission's EORI
    validation service, for EU and XI numbers), ``hmrc`` (GB numbers), or ``test`` in test
    mode. Every field except ``request_id`` is ``None`` when the server omits it.
    """

    request_id: str = field(repr=False)
    source: Optional[str] = None
    source_status: Optional[EoriSourceStatus] = None
    cached: Optional[bool] = None
    stale: Optional[bool] = None
    cached_at: Optional[str] = None
    mode: Optional[Literal["test"]] = None
    request_duration_ms: Optional[int] = None

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> EoriResponseMeta:
        return cls(
            request_id=required(data, "request_id", "EoriResponseMeta"),
            source=optional(data, "source"),
            source_status=optional(data, "source_status"),
            cached=optional(data, "cached", bool),
            stale=optional(data, "stale", bool),
            cached_at=optional(data, "cached_at"),
            mode=optional(data, "mode"),
            request_duration_ms=optional(data, "request_duration_ms", int),
        )


@dataclass
class RateLimitInfo:
    limit: Optional[int]
    remaining: Optional[int]
    reset: Optional[str]
    retry_after: Optional[float]
    burst_limit: Optional[int]
    burst_remaining: Optional[int]


@dataclass
class ValidateResponse(WireResponse):
    data: VatValidationResult
    meta: ResponseMeta
    rate_limit: RateLimitInfo


@dataclass
class EoriValidateResponse(WireResponse):
    data: EoriValidationResult
    meta: EoriResponseMeta
    rate_limit: RateLimitInfo


@dataclass
class BatchItemMeta:
    """Per-item metadata for a successful batch entry.

    The current API always sends ``source``, ``source_status``, ``cached`` and ``stale`` on
    each successful item, and ``cached_at`` exactly when ``cached`` is true. Items never carry
    ``request_id`` or ``mode``; those live on the batch envelope. All fields default to
    ``None`` so an empty ``meta`` (older API versions, or ``batch.completed`` webhook rows
    recorded before the field existed) still parses. See :class:`ResponseMeta` for the
    meaning of ``source``; it is declared last to keep the earlier positional order.
    """

    cached: Optional[bool] = None
    cached_at: Optional[str] = None
    stale: Optional[bool] = None
    source_status: Optional[SourceStatus] = None
    source: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> BatchItemMeta:
        return cls(
            cached=optional(data, "cached", bool),
            cached_at=optional(data, "cached_at"),
            stale=optional(data, "stale", bool),
            source_status=optional(data, "source_status"),
            source=optional(data, "source"),
        )


@dataclass
class BatchErrorDetail:
    """Error for a single failed item in a batch validation.

    ``vat_number`` is the normalized VAT number of the failed item. It is populated from
    the item's ``error.vat_number`` and, for older API responses, from the deprecated
    ``meta.vat_number``. It is ``None`` only when an instance is constructed manually.
    """

    code: str
    message: str = field(repr=False)
    vat_number: Optional[str] = field(default=None, repr=False)


@dataclass
class BatchErrorMeta:
    """Per-item metadata for a failed batch entry.

    .. deprecated:: 0.5.0
        ``vat_number`` is deprecated in favour of ``BatchErrorDetail.vat_number``
        (``item.error.vat_number``). It remains populated for backward compatibility and
        will be removed in a future major version.
    """

    vat_number: str = field(repr=False)


@dataclass
class BatchResultSuccess:
    data: VatValidationResult
    meta: BatchItemMeta

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> BatchResultSuccess:
        raw_meta = data.get("meta")
        meta_data: Dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
        return cls(
            data=VatValidationResult.from_dict(required(data, "data", "BatchResultSuccess", dict)),
            meta=BatchItemMeta.from_dict(meta_data),
        )


@dataclass
class BatchResultError:
    error: BatchErrorDetail
    meta: BatchErrorMeta

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> BatchResultError:
        error_data = required(data, "error", "BatchResultError", dict)
        raw_meta = data.get("meta")
        meta_data: Dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
        # Newer API versions echo the normalized VAT number inside ``error``; older
        # responses only carry it in the (now deprecated) ``meta`` object.
        error_vat: Optional[str] = optional(error_data, "vat_number")
        meta_vat: Optional[str] = optional(meta_data, "vat_number")
        if error_vat is not None:
            vat_number: str = error_vat
        else:
            vat_number = required(meta_data, "vat_number", "BatchErrorMeta")
        return cls(
            error=BatchErrorDetail(
                code=required(error_data, "code", "BatchErrorDetail"),
                message=required(error_data, "message", "BatchErrorDetail"),
                vat_number=vat_number,
            ),
            meta=BatchErrorMeta(vat_number=meta_vat if meta_vat is not None else vat_number),
        )


BatchResult = Union[BatchResultSuccess, BatchResultError]


def is_batch_success(item: BatchResult) -> TypeGuard[BatchResultSuccess]:
    """Type guard to check if a batch result item is a success."""
    return isinstance(item, BatchResultSuccess)


@dataclass
class BatchSummary:
    total: int
    succeeded: int
    failed: int

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> BatchSummary:
        return cls(
            total=required(data, "total", "BatchSummary", int),
            succeeded=required(data, "succeeded", "BatchSummary", int),
            failed=required(data, "failed", "BatchSummary", int),
        )


def parse_batch(data: Dict[str, Any]) -> Tuple[List[BatchResult], BatchSummary]:
    """The worker and synchronous route send the same item and summary shapes."""
    results: List[BatchResult] = []
    for item in required(data, "results", "Batch", list):
        if not isinstance(item, dict) or ("data" in item) == ("error" in item):
            raise ResponseError("Expected one outcome per batch item", code="parse_error")
        if "data" in item:
            results.append(BatchResultSuccess.from_dict(item))
        else:
            results.append(BatchResultError.from_dict(item))
    summary = BatchSummary.from_dict(required(data, "summary", "Batch", dict))
    succeeded = sum(is_batch_success(item) for item in results)
    if (summary.total, summary.succeeded, summary.failed) != (
        len(results),
        succeeded,
        len(results) - succeeded,
    ):
        raise ResponseError("Inconsistent batch summary", code="parse_error")
    return results, summary


@dataclass
class BatchValidateResponse(WireResponse):
    results: List[BatchResult]
    summary: BatchSummary
    meta: ResponseMeta
    rate_limit: RateLimitInfo


@dataclass
class OtherRate:
    rate: float
    type: str


@dataclass
class VatRate:
    country_code: str
    country_name: str
    currency: str
    standard_rate: float
    other_rates: List[OtherRate]
    updated_at: str

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> VatRate:
        other_rates = [
            OtherRate(
                rate=required(r, "rate", "OtherRate", float),
                type=required(r, "type", "OtherRate"),
            )
            for r in required(data, "other_rates", "VatRate", list)
        ]
        return cls(
            country_code=required(data, "country_code", "VatRate"),
            country_name=required(data, "country_name", "VatRate"),
            currency=required(data, "currency", "VatRate"),
            standard_rate=required(data, "standard_rate", "VatRate", float),
            other_rates=other_rates,
            updated_at=required(data, "updated_at", "VatRate"),
        )


@dataclass
class ListRatesResponse(WireResponse):
    data: List[VatRate]
    meta: ResponseMeta
    rate_limit: RateLimitInfo


@dataclass
class GetRateResponse(WireResponse):
    data: VatRate
    meta: ResponseMeta
    rate_limit: RateLimitInfo


@dataclass
class AsyncValidateData:
    request_id: str = field(repr=False)
    status: str
    vat_number: str = field(repr=False)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> AsyncValidateData:
        status = required(data, "status", "AsyncValidateData")
        if status != "pending":
            raise ResponseError("Unexpected async validation status", code="parse_error")
        return cls(
            request_id=required(data, "request_id", "AsyncValidateData"),
            status=status,
            vat_number=required(data, "vat_number", "AsyncValidateData"),
        )


@dataclass
class AsyncMeta:
    request_id: str = field(repr=False)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> AsyncMeta:
        return cls(
            request_id=required(data, "request_id", "AsyncMeta"),
        )


@dataclass
class AsyncValidateResponse(WireResponse):
    data: AsyncValidateData
    meta: AsyncMeta
    rate_limit: RateLimitInfo


@dataclass
class AsyncBatchRejectedItem:
    vat_number: str = field(repr=False)
    error_code: str
    error_message: str = field(repr=False)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> AsyncBatchRejectedItem:
        error_data = required(data, "error", "AsyncBatchRejectedItem", dict)
        return cls(
            vat_number=required(data, "vat_number", "AsyncBatchRejectedItem"),
            error_code=required(error_data, "code", "AsyncBatchRejectedItem.error"),
            error_message=required(error_data, "message", "AsyncBatchRejectedItem.error"),
        )


@dataclass
class AsyncBatchData:
    batch_id: Optional[str] = field(repr=False)
    status: str
    total: int
    accepted: int
    rejected: List[AsyncBatchRejectedItem]

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> AsyncBatchData:
        rejected_raw = required(data, "rejected", "AsyncBatchData", list)
        if "batch_id" not in data:
            raise ResponseError(
                "Missing required field 'batch_id' in async batch", code="parse_error"
            )
        batch = cls(
            batch_id=optional(data, "batch_id"),
            status=required(data, "status", "AsyncBatchData"),
            total=required(data, "total", "AsyncBatchData", int),
            accepted=required(data, "accepted", "AsyncBatchData", int),
            rejected=[AsyncBatchRejectedItem.from_dict(r) for r in rejected_raw],
        )
        if batch.total == 0 or batch.total != batch.accepted + len(batch.rejected):
            raise ResponseError("Inconsistent async batch", code="parse_error")
        if batch.accepted:
            if batch.status != "pending" or not (batch.batch_id and batch.batch_id.strip()):
                raise ResponseError("Expected a pending batch with an ID", code="parse_error")
        elif batch.status != "completed" or batch.batch_id is not None:
            raise ResponseError("Expected a completed batch without an ID", code="parse_error")
        return batch


@dataclass
class AsyncBatchValidateResponse(WireResponse):
    data: AsyncBatchData
    meta: AsyncMeta
    rate_limit: RateLimitInfo
