"""名册处：持有订阅承诺、页签栏与可重印纸版，只从本次重评实际核定的声明组装。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from .engine import AssessmentRecord, Verdict
from .model import Claim, Scope, Tristate


@dataclass(frozen=True)
class Subscription:
    """客户的实际订阅承诺；history_only 只能看历史最小证明，不能再领新名册。"""
    subscription_id: str
    claim_codes: FrozenSet[str]
    history_only: bool = False


@dataclass(frozen=True)
class Slot:
    slot_id: str
    carrier: str  # ordinary 普通页签；guarantee 保证页签


@dataclass
class Press:
    """印机：暂时有没有能承载某版保证的页签。"""
    name: str
    slots: List[Slot] = field(default_factory=list)

    def occupy(self, carrier: str) -> Optional[Slot]:
        for slot in self.slots:
            if slot.carrier == carrier:
                self.slots.remove(slot)
                return slot
        return None

    def attach(self, slot: Slot) -> None:
        self.slots.append(slot)


@dataclass(frozen=True)
class LabelAuthorization:
    """初证时保留的标签授权与复核见证（最小必要依据）。"""
    run_id: str
    shift: int
    scope: Scope
    witness_dict: dict
    intended_conclusion: str


@dataclass
class ClaimRegistration:
    """声明在名册处的登记：事先指定可核结论，并记录初证当班是否已有确证。"""
    claim: Claim
    first_shift: int
    proven_at_registration: bool
    authorizations: List[LabelAuthorization] = field(default_factory=list)

    def latest_authorization(self) -> Optional[LabelAuthorization]:
        return self.authorizations[-1] if self.authorizations else None


@dataclass(frozen=True)
class ItemResult:
    code: str
    delivered: bool
    public_reason: str
    witness: Optional[dict] = None
    slot_id: Optional[str] = None

    def public_dict(self) -> dict:
        data = {"code": self.code, "delivered": self.delivered, "reason": self.public_reason}
        if self.witness is not None:
            data["witness"] = self.witness
        if self.slot_id is not None:
            data["slot"] = self.slot_id
        return data


@dataclass(frozen=True)
class OrderResult:
    order_id: str
    shift: int
    delivered: Tuple[ItemResult, ...]
    rejected: Tuple[ItemResult, ...]

    def public_dict(self) -> dict:
        return {
            "order_id": self.order_id,
            "shift": self.shift,
            "delivered": [i.public_dict() for i in self.delivered],
            "rejected": [i.public_dict() for i in self.rejected],
        }


class RosterOffice:
    def __init__(self, press: Press) -> None:
        self.press = press
        self._registrations: Dict[str, ClaimRegistration] = {}
        self._subscriptions: Dict[str, Subscription] = {}
        self._ledger: List[OrderResult] = []

    # -- 事先指定可核结论 ----------------------------------------------------
    def register_claim(self, claim: Claim, shift: int,
                       proven_at_registration: bool) -> ClaimRegistration:
        registration = ClaimRegistration(
            claim=claim,
            first_shift=shift,
            proven_at_registration=proven_at_registration,
        )
        self._registrations[claim.code] = registration
        return registration

    def record_authorization(self, run: AssessmentRecord, shift: int) -> None:
        """初证/重证后，把仍有确证的最小见证登记为标签授权。"""
        for code, verdict in run.verdicts.items():
            registration = self._registrations[code]
            if verdict.state is Tristate.TRUE:
                assert verdict.witness is not None
                registration.authorizations.append(LabelAuthorization(
                    run_id=run.run_id,
                    shift=shift,
                    scope=verdict.scope,
                    witness_dict=verdict.witness.public_dict(),
                    intended_conclusion=verdict.intended_conclusion,
                ))

    def add_subscription(self, subscription: Subscription) -> None:
        self._subscriptions[subscription.subscription_id] = subscription

    # -- 交书 ---------------------------------------------------------------
    def assemble(
        self,
        order_id: str,
        shift: int,
        subscription: Subscription,
        run: AssessmentRecord,
    ) -> OrderResult:
        """只从本次重评实际核定的声明组装能领取的新版名册。"""
        delivered: List[ItemResult] = []
        rejected: List[ItemResult] = []

        if subscription.history_only:
            # 只能看历史最小证明：本批整批不进入新版名册
            for code in sorted(subscription.claim_codes):
                rejected.append(ItemResult(
                    code, False,
                    "订阅仅保留历史最小证明查阅权，不参与当班重印",
                ))
            result = OrderResult(order_id, shift, tuple(delivered), tuple(rejected))
            self._ledger.append(result)
            return result

        for code in sorted(subscription.claim_codes):
            item = self._assess_item(code, shift, run)
            (delivered if item.delivered else rejected).append(item)

        result = OrderResult(order_id, shift, tuple(delivered), tuple(rejected))
        self._ledger.append(result)
        return result

    def _assess_item(self, code: str, shift: int,
                     run: AssessmentRecord) -> ItemResult:
        registration = self._registrations[code]
        claim = registration.claim
        verdict = run.verdicts.get(code)

        # 当班闸门：过去没有确认证据的旧声明，即使现在可补，也不能当班再印
        if not registration.proven_at_registration:
            return ItemResult(
                code, False,
                "该声明初证当班未取得确证，按规定不得在当班重印（证据可补亦不受理）",
            )
        if verdict is None:
            return ItemResult(code, False, "该声明未纳入本次重评，无可核结论")
        if verdict.state is not Tristate.TRUE:
            return ItemResult(code, False, verdict.public_reason)

        # 只能从本次重评实际核定的声明组装，且印机须有匹配页签
        slot = self.press.occupy(claim.carrier)
        if slot is None:
            return ItemResult(
                code, False,
                f"印机当前没有可承载该版（{claim.carrier}）的页签，先前保证不得照作已印交付",
            )
        assert verdict.witness is not None
        return ItemResult(
            code, True,
            "本次重评仍有确证，按最小见证印制新版名册",
            witness=verdict.witness.public_dict(),
            slot_id=slot.slot_id,
        )

    # -- 历史最小证明查阅 ----------------------------------------------------
    def history_view(self, subscription: Subscription) -> Dict[str, dict]:
        """history_only 订阅可看的内容：仅最小见证，不含撤回者与撤回说明。"""
        view: Dict[str, dict] = {}
        for code in sorted(subscription.claim_codes):
            registration = self._registrations.get(code)
            if registration is None:
                continue
            authorization = registration.latest_authorization()
            if authorization is not None:
                view[code] = {
                    "intended_conclusion": authorization.intended_conclusion,
                    "witness": authorization.witness_dict,
                    "term": authorization.scope.term_id,
                    "subjects": sorted(authorization.scope.subjects),
                }
        return view

    def delivery_ledger(self) -> Tuple[OrderResult, ...]:
        return tuple(self._ledger)
