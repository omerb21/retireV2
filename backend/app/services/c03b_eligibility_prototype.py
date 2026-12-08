"""ISOLATED prototype, no API, persistence, financial rule or production wiring.

The future trusted server adapter must classify scope and derive complete
manifests from server-owned facts, not accept them from an API payload.
The injected provider must resolve current source, rule authority and evidence
atomically in the same consistency boundary as the eventual financial use.
This module cannot establish that authority by itself.
"""
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Protocol
import re


class Scope(Enum):
    INDEPENDENT = "independent"
    C03B = "c03b"
    UNKNOWN = "unknown"


class Review(Enum):
    UNREVIEWED = "unreviewed"
    UNRESOLVED = "unresolved"
    VERIFIED = "verified"


@dataclass(frozen=True)
class Binding:
    client_id: int
    product_id: str
    component_id: str
    active_source_id: str
    data_version: int
    balance_fingerprint: str


@dataclass(frozen=True)
class Rule:
    rule_id: str
    version: str


@dataclass(frozen=True)
class Proof:
    binding: Binding
    rule: Rule
    evidence_id: str
    valid_from: datetime
    valid_until: datetime
    revoked: bool = False


@dataclass(frozen=True)
class ActiveReview:
    binding: Binding
    state: Review
    approved_rule: Rule | None
    proof: Proof | None


class EvidenceProvider(Protocol):
    def __call__(self, client_id: int, product_id: str, component_id: str) -> ActiveReview | None: ...


@dataclass(frozen=True)
class RecordedUse:
    """Provenance captured at calculation time, not inferred on later reads."""
    evidence_id: str
    rule: Rule
    used_at: datetime


@dataclass(frozen=True)
class Dependency:
    binding: Binding
    recorded_use: RecordedUse | None = None


@dataclass(frozen=True)
class Manifest:
    client_id: int
    scope: Scope
    complete: bool
    dependencies: tuple[Dependency, ...] = ()
    saved_result: bool = False


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _aware(value):
    return isinstance(value, datetime) and value.utcoffset() is not None


def _valid_binding(binding):
    return (isinstance(binding, Binding) and type(binding.client_id) is int and binding.client_id > 0
            and type(binding.data_version) is int and binding.data_version > 0
            and all(_text(v) for v in (binding.product_id, binding.component_id, binding.active_source_id))
            and isinstance(binding.balance_fingerprint, str)
            and re.fullmatch(r"[0-9a-f]{64}", binding.balance_fingerprint) is not None)


def assess(manifest: Manifest, provider: EvidenceProvider, *, now: datetime) -> Decision:
    """Fail closed for affected or unknown scope; independent operations pass.

    No discrepancy, absence of warning, manual edit or replay can grant proof.
    Saved results require the actual recorded evidence and rule at computation,
    plus revalidation against current authority. Historical display is outside
    this gate; it is not permission to use an old result professionally.
    """
    def deny(reason):
        return Decision(False, reason)

    if (not isinstance(manifest, Manifest) or manifest.complete is not True
            or type(manifest.client_id) is not int or manifest.client_id <= 0
            or not isinstance(manifest.dependencies, tuple)
            or type(manifest.saved_result) is not bool):
        return deny("INCOMPLETE_MANIFEST")
    if manifest.scope is Scope.INDEPENDENT:
        return Decision(True, "INDEPENDENT") if not manifest.dependencies else deny("SCOPE_CONFLICT")
    if manifest.scope is not Scope.C03B or not manifest.dependencies:
        return deny("UNKNOWN_SCOPE_OR_DEPENDENCIES")
    if not _aware(now):
        return deny("INVALID_CLOCK")
    for dependency in manifest.dependencies:
        try:
            if not isinstance(dependency, Dependency):
                return deny("INVALID_DEPENDENCY")
            binding = dependency.binding
            if not _valid_binding(binding) or binding.client_id != manifest.client_id:
                return deny("INVALID_DEPENDENCY")
            review = provider(binding.client_id, binding.product_id, binding.component_id)
            if review is None:
                return deny("NO_EVIDENCE")
            if not isinstance(review, ActiveReview) or review.binding != binding:
                return deny("STALE_OR_MISMATCHED_SOURCE")
            if review.state is Review.UNRESOLVED:
                return deny("UNRESOLVED_AMBIGUITY")
            if review.state is not Review.VERIFIED:
                return deny("NOT_VERIFIED")
            proof, rule = review.proof, review.approved_rule
            if not isinstance(rule, Rule) or not _text(rule.rule_id) or not _text(rule.version):
                return deny("NO_APPROVED_RULE")
            if not isinstance(proof, Proof) or not _text(proof.evidence_id):
                return deny("NO_POSITIVE_PROOF")
            if proof.binding != binding or proof.rule != rule:
                return deny("PROOF_MISMATCH")
            if (proof.revoked is not False or not _aware(proof.valid_from) or not _aware(proof.valid_until)
                    or not proof.valid_from <= now < proof.valid_until):
                return deny("PROOF_NOT_CURRENT")
            if manifest.saved_result:
                used = dependency.recorded_use
                if (not isinstance(used, RecordedUse) or used.evidence_id != proof.evidence_id
                        or used.rule != rule or not _aware(used.used_at)
                        or not proof.valid_from <= used.used_at <= now):
                    return deny("SAVED_RESULT_REQUIRES_REVALIDATION")
        except Exception:
            # Provider unavailable, malformed or unable to establish authority.
            return deny("EVIDENCE_PROVIDER_FAILURE")
    return Decision(True, "VERIFIED_ALL_DEPENDENCIES")
