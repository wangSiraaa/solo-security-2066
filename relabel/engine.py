"""标签重评引擎。

入口是一次重评：给定旧版规则册、处理事件台账、查验范围和一组事先指定的
可核结论，逐条沿当前可访问的处理事件复查。对外只说“仍有确证/被反例否证/
依据不足转未知”，无权说明是谁隐去了哪条记录。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional, Sequence, Tuple

from .ledger import AccessView, EventLedger, EventState
from .model import (
    Claim,
    RuleBook,
    Scope,
    Tristate,
    Witness,
)


@dataclass(frozen=True)
class Verdict:
    code: str
    state: Tristate
    rule_version: str
    scope: Scope
    witness: Optional[Witness]
    public_reason: str
    intended_conclusion: str

    def public_dict(self) -> dict:
        data = {
            "code": self.code,
            "state": self.state.value,
            "rule_version": self.rule_version,
            "term": self.scope.term_id,
            "subjects": sorted(self.scope.subjects),
            "reason": self.public_reason,
            "intended_conclusion": self.intended_conclusion,
        }
        if self.witness is not None:
            data["witness"] = self.witness.public_dict()
        return data


@dataclass
class AssessmentRecord:
    """一次重评的入档结果：覆盖的季期、对象与逐条声明结论。"""
    run_id: str
    scope: Scope
    readable_event_ids: Tuple[str, ...]
    verdicts: Dict[str, Verdict] = field(default_factory=dict)

    def public_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "term": self.scope.term_id,
            "subjects": sorted(self.scope.subjects),
            "readable_events": list(self.readable_event_ids),
            "verdicts": {code: v.public_dict() for code, v in self.verdicts.items()},
        }


class ReassessmentEngine:
    def __init__(self, ledger: EventLedger, rule_book: RuleBook) -> None:
        self.ledger = ledger
        self.rule_book = rule_book

    def reassess(
        self,
        run_id: str,
        scope: Scope,
        claims: Sequence[Claim],
    ) -> AssessmentRecord:
        view = AccessView(self.ledger, scope)
        ctx = view.build_context()
        record = AssessmentRecord(
            run_id=run_id,
            scope=scope,
            readable_event_ids=view.readable_event_ids(),
        )
        for claim in claims:
            self.rule_book.get(claim.rule_version)  # 旧版规则必须可查，否则拒绝重评
            raw_state, witness = claim.evaluate(ctx)
            record.verdicts[claim.code] = self._verdict(claim, scope, raw_state, witness)
        return record

    @staticmethod
    def _verdict(claim: Claim, scope: Scope,
                 raw_state: Tristate, witness: Optional[Witness]) -> Verdict:
        if raw_state is Tristate.TRUE:
            reason = "当前可读处理事件足以支持，最小见证随结论入档"
        elif raw_state is Tristate.FALSE:
            reason = "当前可读处理事件中存在反例，原标签不成立"
        else:
            # 对外统一说法：不区分“撤回”还是“未授权读取”，也不点名任何人
            reason = "当前可访问的处理事件未查全，依据不足，转未知"
        return Verdict(
            code=claim.code,
            state=raw_state,
            rule_version=claim.rule_version,
            scope=scope,
            witness=witness,
            public_reason=reason,
            intended_conclusion=claim.intended_conclusion(),
        )

    def inaccessible_event_ids(self, scope: Scope) -> Dict[str, EventState]:
        """内部审计辅助：范围内当前不可读的事件及状态（不进对外结论）。"""
        return {
            event.event_id: self.ledger.state_of(event.event_id)
            for event in self.ledger.events_in_scope(scope)
            if not self.ledger.is_readable(event.event_id)
        }
