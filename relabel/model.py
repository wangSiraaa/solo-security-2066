"""领域模型：季期对象、处理事件、最小见证，以及全称/存在/比较/组合声明。

三值判断：
- TRUE  有当前可读的、可复核的最小依据；
- FALSE 见到当前可读的反例；
- UNKNOWN 未查全且没有反例/正例——“没看见否定例子”只能得到未知。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, FrozenSet, Mapping, Optional, Tuple


class Tristate(str, Enum):
    TRUE = "proven"          # 仍有确证
    FALSE = "falsified"      # 当前见到反例
    UNKNOWN = "unknown"      # 依据不足，只能转未知


class WitnessKind(str, Enum):
    EXAMPLE = "example"            # 存在式的最小依据：一例即可
    COMPLETE_COVERAGE = "coverage"  # 全称式的最小依据：已查全的对象集


@dataclass(frozen=True)
class Scope:
    """查验覆盖的季期与对象集，重评结论须连同它一起入档。"""
    term_id: str
    subjects: FrozenSet[str]

    @classmethod
    def of(cls, term_id: str, *subjects: str) -> "Scope":
        return cls(term_id, frozenset(subjects))


@dataclass(frozen=True)
class Witness:
    """复核见证：只保留发现一例或已查全的最小必要依据。"""
    kind: WitnessKind
    event_ids: Tuple[str, ...]
    scope: Scope
    basis: str

    def public_dict(self) -> dict:
        return {"kind": self.kind.value, "basis": self.basis,
                "term": self.scope.term_id,
                "subjects": sorted(self.scope.subjects),
                "events": list(self.event_ids)}


@dataclass(frozen=True)
class Event:
    """资料台登记的处理事件：访客在某个季期、某对象上当时可观察到的项目。

    observations 只记录“观察到发生”的项目；negative_checks 记录经过查验确认
    不成立的谓词。未出现于两者的项目视为未检验，不能当作否定证据。
    """
    event_id: str
    term_id: str
    subject: str
    observations: FrozenSet[str]
    measures: Mapping[str, int] = field(default_factory=dict)
    negative_checks: FrozenSet[str] = frozenset()
    verified: bool = True

    def has(self, predicate: str) -> bool:
        return predicate in self.observations

    def checked_absent(self, predicate: str) -> bool:
        return predicate in self.negative_checks


@dataclass
class RuleContext:
    """一次评估中引擎实际可读的事件视图（见 ledger.AccessView）。"""
    term_id: str
    subjects: FrozenSet[str]
    events: Tuple[Event, ...]

    def events_for(self, term_id: str, subject: str) -> Tuple[Event, ...]:
        return tuple(
            e for e in self.events
            if e.term_id == term_id and e.subject == subject and e.verified
        )


# ---------------------------------------------------------------------------
# 声明（规则允许简单的全称、存在、比较以及它们的组合）
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Claim:
    code: str
    description: str
    carrier: str = "ordinary"   # ordinary 普通页签；guarantee 整季保证页签
    rule_version: str = "v1"

    def evaluate(self, ctx: RuleContext) -> Tuple[Tristate, Optional[Witness]]:
        raise NotImplementedError

    def intended_conclusion(self) -> str:
        return f"{self.code}@{self.rule_version}"


@dataclass(frozen=True)
class UniversalClaim(Claim):
    """季期 scope 内全部对象都满足/不满足谓词；必须查全才能确证或否证。"""
    scope: Scope = field(default_factory=lambda: Scope.of(""))
    predicate: str = ""
    negate: bool = False

    def evaluate(self, ctx: RuleContext) -> Tuple[Tristate, Optional[Witness]]:
        if self.scope.term_id != ctx.term_id or not ctx.subjects >= self.scope.subjects:
            return Tristate.UNKNOWN, None
        witness_ids = []
        covered: set = set()
        for subject in sorted(self.scope.subjects):
            rows = ctx.events_for(self.scope.term_id, subject)
            if not rows:
                # 该对象本季没有可读的已验事件：没有查全，不能拿“没看见”当证据
                return Tristate.UNKNOWN, None
            for row in rows:
                witness_ids.append(row.event_id)
                observed = row.has(self.predicate)
                checked_absent = row.checked_absent(self.predicate)
                if self.negate:
                    # 全称否定：观察到谓词发生即反例；未检验项目不构成证据
                    if observed:
                        return Tristate.FALSE, None
                else:
                    # 全称肯定：显式负检验即反例；仅“没观察到”转未知
                    if checked_absent:
                        return Tristate.FALSE, None
                    if not observed:
                        return Tristate.UNKNOWN, None
            covered.add(subject)
        witness = Witness(
            WitnessKind.COMPLETE_COVERAGE,
            tuple(sorted(set(witness_ids))),
            Scope.of(self.scope.term_id, *covered),
            basis=("已查全且未见反例" if self.negate else "已查全且逐例满足"),
        )
        return Tristate.TRUE, witness


@dataclass(frozen=True)
class ExistentialClaim(Claim):
    """季期 scope 内存在一个满足谓词的对象；一例即最小见证。"""
    scope: Scope = field(default_factory=lambda: Scope.of(""))
    predicate: str = ""

    def evaluate(self, ctx: RuleContext) -> Tuple[Tristate, Optional[Witness]]:
        if self.scope.term_id != ctx.term_id or not ctx.subjects >= self.scope.subjects:
            return Tristate.UNKNOWN, None
        checked_absent: set = set()
        for subject in sorted(self.scope.subjects):
            rows = ctx.events_for(self.scope.term_id, subject)
            if not rows:
                return Tristate.UNKNOWN, None
            for row in rows:
                if row.has(self.predicate):
                    witness = Witness(
                        WitnessKind.EXAMPLE,
                        (row.event_id,),
                        Scope.of(self.scope.term_id, subject),
                        basis=f"发现一例：{subject}",
                    )
                    return Tristate.TRUE, witness
                if row.checked_absent(self.predicate):
                    checked_absent.add(subject)
        # 全部对象都有显式负检验才可否证；仅“没观察到”仍转未知
        if checked_absent == set(self.scope.subjects):
            return Tristate.FALSE, None
        return Tristate.UNKNOWN, None


@dataclass(frozen=True)
class CountAtLeastClaim(Claim):
    """季期 scope 内满足谓词的对象至少有 n 个；不足且未查全时为未知。"""
    scope: Scope = field(default_factory=lambda: Scope.of(""))
    predicate: str = ""
    minimum: int = 1

    def evaluate(self, ctx: RuleContext) -> Tuple[Tristate, Optional[Witness]]:
        if self.scope.term_id != ctx.term_id or not ctx.subjects >= self.scope.subjects:
            return Tristate.UNKNOWN, None
        hits: list = []
        for subject in sorted(self.scope.subjects):
            rows = ctx.events_for(self.scope.term_id, subject)
            if not rows:
                continue
            for row in rows:
                if row.has(self.predicate):
                    hits.append(row)
                    break
        if len(hits) >= self.minimum:
            witness = Witness(
                WitnessKind.EXAMPLE,
                tuple(sorted({row.event_id for row in hits[: self.minimum]})),
                Scope.of(self.scope.term_id, *(row.subject for row in hits[: self.minimum])),
                basis=f"已发现 {self.minimum} 例",
            )
            return Tristate.TRUE, witness
        # 未发现足够正例：观察集合不承载显式负检验，一律保守转未知
        return Tristate.UNKNOWN, None


@dataclass(frozen=True)
class NumericComparisonClaim(Claim):
    """简单比较：某对象某项计数 >= 阈值。单对象有已验记录即可判定。"""
    term_id: str = ""
    subject: str = ""
    measure: str = ""
    minimum: int = 1

    def evaluate(self, ctx: RuleContext) -> Tuple[Tristate, Optional[Witness]]:
        rows = ctx.events_for(self.term_id, self.subject)
        if not rows:
            return Tristate.UNKNOWN, None
        total = sum(row.measures.get(self.measure, 0) for row in rows)
        if total >= self.minimum:
            return Tristate.TRUE, Witness(
                WitnessKind.EXAMPLE,
                (rows[0].event_id,),
                Scope.of(self.term_id, self.subject),
                basis=f"{self.measure}={total} >= {self.minimum}",
            )
        return Tristate.FALSE, None


def _kleene_and(values):
    values = list(values)  # 生成器只能消费一次：先物化，避免 any 耗尽后 all 对空集误判
    if any(v is Tristate.FALSE for v in values):
        return Tristate.FALSE
    if all(v is Tristate.TRUE for v in values):
        return Tristate.TRUE
    return Tristate.UNKNOWN


def _kleene_or(values):
    values = list(values)
    if any(v is Tristate.TRUE for v in values):
        return Tristate.TRUE
    if all(v is Tristate.FALSE for v in values):
        return Tristate.FALSE
    return Tristate.UNKNOWN


def _merge_witnesses(parts, scope: Scope) -> Witness:
    kinds = {w.kind for w in parts}
    kind = WitnessKind.EXAMPLE if kinds == {WitnessKind.EXAMPLE} else WitnessKind.COMPLETE_COVERAGE
    ids = tuple(sorted({eid for w in parts for eid in w.event_ids}))
    subjects = frozenset(s for w in parts for s in w.scope.subjects)
    return Witness(kind, ids, Scope.of(scope.term_id, *subjects), basis="组合声明各分支的最小见证合并")


@dataclass(frozen=True)
class AndClaim(Claim):
    parts: Tuple[Claim, ...] = ()
    scope: Scope = field(default_factory=lambda: Scope.of(""))

    def evaluate(self, ctx: RuleContext) -> Tuple[Tristate, Optional[Witness]]:
        results = [part.evaluate(ctx) for part in self.parts]
        state = _kleene_and(v for v, _ in results)
        if state is Tristate.TRUE:
            return state, _merge_witnesses([w for _, w in results if w], self.scope)
        return state, None


@dataclass(frozen=True)
class OrClaim(Claim):
    parts: Tuple[Claim, ...] = ()
    scope: Scope = field(default_factory=lambda: Scope.of(""))

    def evaluate(self, ctx: RuleContext) -> Tuple[Tristate, Optional[Witness]]:
        results = [part.evaluate(ctx) for part in self.parts]
        state = _kleene_or(v for v, _ in results)
        if state is Tristate.TRUE:
            true_witness = next(w for v, w in results if v is Tristate.TRUE)
            return state, true_witness
        return state, None


@dataclass(frozen=True)
class NotClaim(Claim):
    inner: Optional[Claim] = None

    def evaluate(self, ctx: RuleContext) -> Tuple[Tristate, Optional[Witness]]:
        assert self.inner is not None
        value, witness = self.inner.evaluate(ctx)
        if value is Tristate.UNKNOWN:
            return Tristate.UNKNOWN, None
        return (Tristate.FALSE if value is Tristate.TRUE else Tristate.TRUE), witness


# ---------------------------------------------------------------------------
# 规则册：声明按旧版规则解释，规则版本随结论入档
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RuleSpec:
    version: str
    rule_type: str
    detail: dict


class RuleBook:
    def __init__(self) -> None:
        self._specs: Dict[str, RuleSpec] = {}

    def publish(self, version: str, rule_type: str, **detail) -> RuleSpec:
        spec = RuleSpec(version, rule_type, dict(detail))
        self._specs[version] = spec
        return spec

    def get(self, version: str) -> RuleSpec:
        if version not in self._specs:
            raise KeyError(f"未知规则版本：{version}")
        return self._specs[version]

    def versions(self) -> Tuple[str, ...]:
        return tuple(sorted(self._specs))
