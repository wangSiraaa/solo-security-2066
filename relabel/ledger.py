"""处理事件台账。

登记只追加；隐去（撤回）不删除记录，只翻转状态并留内部审计说明。
对外的重评理由只描述“当前不可读/已撤回”，不携带是谁隐去了哪条记录。
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Dict, List, Optional, Sequence, Tuple

from .model import Event, RuleContext, Scope


class EventState(str, Enum):
    ACTIVE = "active"        # 当前可读、可作证据
    WITHDRAWN = "withdrawn"  # 被来访者隐去，不能再作证据
    NO_ACCESS = "no_access"  # 旧记录不再授权读取，整批转缺证


@dataclass(frozen=True)
class LedgerAudit:
    sequence: int
    event_id: str
    state: EventState
    actor: Optional[str]
    note: str  # 内部审计字段，禁止进入对外结论


class EventLedger:
    def __init__(self) -> None:
        self._events: Dict[str, Event] = {}
        self._state: Dict[str, EventState] = {}
        self._audit: List[LedgerAudit] = []

    def register(self, event: Event, note: str = "登记处理事件") -> None:
        if event.event_id in self._events:
            raise ValueError(f"事件已登记：{event.event_id}")
        self._events[event.event_id] = event
        self._state[event.event_id] = EventState.ACTIVE
        self._audit.append(LedgerAudit(len(self._audit), event.event_id,
                                       EventState.ACTIVE, None, note))

    def _flip(self, event_id: str, state: EventState, actor: Optional[str], note: str) -> None:
        if event_id not in self._events:
            raise KeyError(f"未知事件：{event_id}")
        self._state[event_id] = state
        self._audit.append(LedgerAudit(len(self._audit), event_id, state, actor, note))

    def withdraw(self, event_id: str, actor: str, note: str) -> None:
        """隐去：记录仍在档但不再可读。actor/note 只进内部审计。"""
        self._flip(event_id, EventState.WITHDRAWN, actor, note)

    def restore(self, event_id: str, actor: str, note: str) -> None:
        """后来重新获准：沿处理事件复查后可再次作为确证来源。"""
        self._flip(event_id, EventState.ACTIVE, actor, note)

    def revoke_batch_access(self, event_ids: Sequence[str], actor: str, note: str) -> None:
        """订阅失效时旧记录不再授权读取，整批转入缺证。"""
        for event_id in event_ids:
            self._flip(event_id, EventState.NO_ACCESS, actor, note)

    def state_of(self, event_id: str) -> EventState:
        return self._state[event_id]

    def is_readable(self, event_id: str) -> bool:
        return self._state.get(event_id) is EventState.ACTIVE

    def readable_events(self, term_id: Optional[str] = None) -> Tuple[Event, ...]:
        rows = tuple(self._events[eid] for eid in self._events
                     if self._state[eid] is EventState.ACTIVE)
        if term_id is not None:
            rows = tuple(e for e in rows if e.term_id == term_id)
        return rows

    def event(self, event_id: str) -> Event:
        return self._events[event_id]

    def events_in_scope(self, scope: Scope) -> Tuple[Event, ...]:
        """内部审计用：返回范围内全部事件（含已撤回/未授权），不经过读取授权。"""
        return tuple(
            e for e in self._events.values()
            if e.term_id == scope.term_id and e.subject in scope.subjects
        )

    def internal_audit(self) -> Tuple[LedgerAudit, ...]:
        """仅供资料台内部审计；名册对外输出不得调用。"""
        return tuple(self._audit)


class AccessView:
    """一次重评实际可访问的处理事件视图，按登记顺序逐次复查。"""

    def __init__(self, ledger: EventLedger, scope: Scope) -> None:
        self.ledger = ledger
        self.scope = scope

    def _visible(self) -> Tuple[Event, ...]:
        return tuple(
            e for e in self.ledger.readable_events(self.scope.term_id)
            if e.subject in self.scope.subjects
        )

    def build_context(self) -> RuleContext:
        return RuleContext(
            term_id=self.scope.term_id,
            subjects=self.scope.subjects,
            events=self._visible(),
        )

    def readable_event_ids(self) -> Tuple[str, ...]:
        return tuple(e.event_id for e in self._visible())

    def covered_subjects(self) -> frozenset:
        return frozenset({e.subject for e in self._visible()})
