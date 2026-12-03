"""合成案端到端演示：从原登记进入重评和真交书。

设定（本季 = 2026Q4，全部来访对象 = {外班A, 内班B}）：
- 已验外班活动 A（event-A）：A 未领珍本，且发生外班活动；
- 已验内班活动 B（event-B）：B 未领珍本，且发生内班活动；
两个记录合起来覆盖本季全部来访，原名册“本季无人领珍本”的保证由此确立。
"""
from __future__ import annotations

import json
from typing import List

from relabel import (
    CountAtLeastClaim,
    Event,
    EventLedger,
    ExistentialClaim,
    Press,
    ReassessmentEngine,
    RosterOffice,
    RuleBook,
    Scope,
    Slot,
    Subscription,
    UniversalClaim,
    Tristate,
)

TERM = "2026Q4"
SUBJECT_A = "visitor-A"
SUBJECT_B = "visitor-B"
SEASON = Scope.of(TERM, SUBJECT_A, SUBJECT_B)


def line(title: str) -> None:
    print("\n" + "=" * 72)
    print(title)
    print("=" * 72)


def show(record) -> None:
    print(json.dumps(record.public_dict(), ensure_ascii=False, indent=2, sort_keys=True))


def states(record) -> List[tuple]:
    return [(code, v.state.value) for code, v in sorted(record.verdicts.items())]


def main() -> None:
    # ---- 资料台：原登记（处理事件只追加） --------------------------------
    ledger = EventLedger()
    ledger.register(Event("event-A", TERM, SUBJECT_A,
                          frozenset({"external_class", "did_not_take_rare_book"})))
    ledger.register(Event("event-B", TERM, SUBJECT_B,
                          frozenset({"internal_class", "did_not_take_rare_book"})))

    rule_book = RuleBook()
    rule_book.publish("v1", "universal_absence",
                      predicate="took_rare_book", negate=True)
    rule_book.publish("v1", "existential", predicate="external_class")
    rule_book.publish("v1", "existential", predicate="internal_class")
    rule_book.publish("v1", "count_at_least", predicate="external_class", minimum=1)
    engine = ReassessmentEngine(ledger, rule_book)

    guarantee_no_rare = UniversalClaim(
        "G1", "本季无人领珍本", carrier="guarantee",
        scope=SEASON, predicate="took_rare_book", negate=True,
    )
    ext_activity = ExistentialClaim(
        "C1", "本季有已验的外班活动",
        scope=SEASON, predicate="external_class",
    )
    int_activity = ExistentialClaim(
        "C2", "本季有已验的内班活动",
        scope=SEASON, predicate="internal_class",
    )
    # 另一条有资格仍可领用的普通声明（比较型：外班活动至少一例）
    ext_count = CountAtLeastClaim(
        "C3", "本季外班活动至少一例",
        scope=SEASON, predicate="external_class", minimum=1,
    )
    # 初证当班没有确认证据的旧声明（现在可补也当班不得再印）
    late_claim = ExistentialClaim(
        "L1", "初证当班无据、事后才出现材料的旧声明",
        scope=SEASON, predicate="late_supplementary_material",
    )
    claims = [guarantee_no_rare, ext_activity, int_activity, ext_count, late_claim]

    # ---- 名册处：事先指定可核结论与当班闸门 ------------------------------
    press = Press("资料台印机", [Slot("slot-ordinary-1", "ordinary"),
                                Slot("slot-ordinary-2", "ordinary"),
                                Slot("slot-guarantee-1", "guarantee")])
    office = RosterOffice(press)
    for claim in claims:
        office.register_claim(claim, shift=1,
                              proven_at_registration=claim.code != "L1")

    line("第一步｜初证（shift 1）：两条记录覆盖全季，整季保证确立")
    run1 = engine.reassess("run-1", SEASON, claims)
    show(run1)
    office.record_authorization(run1, shift=1)
    assert states(run1) == [
        ("C1", "proven"), ("C2", "proven"), ("C3", "proven"),
        ("G1", "proven"), ("L1", "unknown"),
    ]
    assert run1.verdicts["G1"].witness.kind.value == "coverage"

    # ---- 订单一：不改正单，退件后继续授课（隔离缺陷项，其余照交） --------
    line("第二步｜撤回 B：A 没领仍可公示；整季保证改未证（不改正单）")
    ledger.withdraw("event-B", actor="来访者本人（内部审计，不对外）",
                    note="隐去其内班活动记录")
    run2 = engine.reassess("run-2", SEASON, claims)
    show(run2)
    assert states(run2) == [
        ("C1", "proven"), ("C2", "unknown"), ("C3", "proven"),
        ("G1", "unknown"), ("L1", "unknown"),
    ]
    # 对外理由不得点名撤回者，也不得披露撤回了哪条记录
    assert "event-B" not in json.dumps(run2.public_dict(), ensure_ascii=False)
    assert "来访者" not in json.dumps(run2.public_dict(), ensure_ascii=False)
    office.record_authorization(run2, shift=2)

    order_one = Subscription("order-1", frozenset({"G1", "C1"}))
    office.add_subscription(order_one)
    result1 = office.assemble("order-1", shift=2, subscription=order_one, run=run2)
    print("\n退件后继续授课：缺陷项隔离，合格项仍交付——")
    print(json.dumps(result1.public_dict(), ensure_ascii=False, indent=2, sort_keys=True))
    delivered = {i.code for i in result1.delivered}
    rejected = {i.code for i in result1.rejected}
    assert delivered == {"C1"} and rejected == {"G1"}

    # ---- 订单二：新材料重新变获准 + 保证页签暂时缺失 ----------------------
    line("第三步｜恢复 B：保证重新获准，但印机暂无保证页签，不得照作已印")
    ledger.restore("event-B", actor="资料台复核员（内部审计，不对外）",
                   note="重新获准读取，沿处理事件复查")
    run3 = engine.reassess("run-3", SEASON, claims)
    assert run3.verdicts["G1"].state is Tristate.TRUE
    office.record_authorization(run3, shift=3)

    # 新材料重新变获准：L1 的材料在本季出现（新事件），但初证当班无据 → 仍不得当班再印
    ledger.register(Event("event-late", TERM, SUBJECT_A,
                          frozenset({"late_supplementary_material"})))
    run4 = engine.reassess("run-4", SEASON, claims)
    assert run4.verdicts["L1"].state is Tristate.TRUE  # 现在确有确证
    # 拆掉唯一的保证页签，模拟“暂时没有能承载该版保证的页签”
    press.slots = [s for s in press.slots if s.carrier != "guarantee"]

    order_two = Subscription("order-2", frozenset({"G1", "C3", "L1"}))
    office.add_subscription(order_two)
    result2 = office.assemble("order-2", shift=3, subscription=order_two, run=run4)
    print(json.dumps(result2.public_dict(), ensure_ascii=False, indent=2, sort_keys=True))
    assert {i.code for i in result2.delivered} == {"C3"}
    reasons = {i.code: i.public_reason for i in result2.rejected}
    assert "页签" in reasons["G1"] and "不得在当班重印" in reasons["L1"]

    # ---- 订单三：整批失去读取授权，只能看历史最小证明 --------------------
    line("第四步｜旧记录不再授权读取：整批转缺证；历史最小证明仍可查")
    ledger.revoke_batch_access(["event-A", "event-B", "event-late"],
                               actor="订阅系统（内部审计，不对外）",
                               note="订阅到期，读取授权撤销")
    run5 = engine.reassess("run-5", SEASON, claims)
    show(run5)
    assert all(v.state is Tristate.UNKNOWN for v in run5.verdicts.values())

    order_three = Subscription("order-3", frozenset({"G1", "C1"}), history_only=True)
    office.add_subscription(order_three)
    result3 = office.assemble("order-3", shift=4, subscription=order_three, run=run5)
    history = office.history_view(order_three)
    print("\n只能看历史最小证明（无撤回者信息）——")
    print(json.dumps({"order": result3.public_dict(), "history_view": history},
                     ensure_ascii=False, indent=2, sort_keys=True))
    assert not result3.delivered
    assert set(history) == {"G1", "C1"}
    assert all("actor" not in json.dumps(v, ensure_ascii=False) for v in history.values())

    line("结论")
    print("初证：", states(run1))
    print("撤回B：", states(run2))
    print("恢复B：", states(run3))
    print("补新材料：", states(run4))
    print("整批失权：", states(run5))
    print("\n三笔订单交付台账：")
    for order in office.delivery_ledger():
        print(" -", order.order_id,
              "交付", [i.code for i in order.delivered],
              "退件", [i.code for i in order.rejected])


if __name__ == "__main__":
    main()
