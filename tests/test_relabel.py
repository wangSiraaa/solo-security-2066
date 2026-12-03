"""标签重评的标准库单元测试：python3 -m unittest -v"""
import json
import unittest

from relabel import (
    AndClaim,
    CountAtLeastClaim,
    Event,
    EventLedger,
    EventState,
    ExistentialClaim,
    NotClaim,
    NumericComparisonClaim,
    OrClaim,
    Press,
    ReassessmentEngine,
    RosterOffice,
    RuleBook,
    Scope,
    Slot,
    Subscription,
    Tristate,
    UniversalClaim,
)
from relabel.model import RuleContext, WitnessKind

TERM = "2026Q4"
A, B = "visitor-A", "visitor-B"
SEASON = Scope.of(TERM, A, B)


def make_engine(events):
    ledger = EventLedger()
    for event in events:
        ledger.register(event)
    book = RuleBook()
    book.publish("v1", "rules")
    return ReassessmentEngine(ledger, book), ledger


def context(events, subjects=(A, B)):
    return RuleContext(TERM, frozenset(subjects), tuple(events))


class ClaimLogicTests(unittest.TestCase):
    def test_universal_absence_requires_full_coverage(self):
        claim = UniversalClaim("G", "无人领珍本", scope=SEASON,
                               predicate="took_rare_book", negate=True)
        full = [
            Event("e1", TERM, A, frozenset({"did_not_take"})),
            Event("e2", TERM, B, frozenset({"did_not_take"})),
        ]
        state, witness = claim.evaluate(context(full))
        self.assertIs(state, Tristate.TRUE)
        self.assertEqual(witness.kind, WitnessKind.COMPLETE_COVERAGE)

        # 缺一个对象：没看见反例也不能确证“整季无负例”
        partial = [full[0]]
        state, witness = claim.evaluate(context(partial))
        self.assertIs(state, Tristate.UNKNOWN)
        self.assertIsNone(witness)

    def test_universal_falsified_by_counterexample(self):
        claim = UniversalClaim("G", "无人领珍本", scope=SEASON,
                               predicate="took_rare_book", negate=True)
        events = [
            Event("e1", TERM, A, frozenset({"did_not_take"})),
            Event("e2", TERM, B, frozenset({"took_rare_book"})),
        ]
        state, witness = claim.evaluate(context(events))
        self.assertIs(state, Tristate.FALSE)
        self.assertIsNone(witness)

    def test_universal_affirmative_needs_observation_not_silence(self):
        claim = UniversalClaim("U", "人人都参加外班", scope=SEASON,
                               predicate="external_class")
        # 已查全但 B 的事件未检验该谓词：沉默不是反例，转未知
        silent = [
            Event("e1", TERM, A, frozenset({"external_class"})),
            Event("e2", TERM, B, frozenset({"internal_class"})),
        ]
        state, _ = claim.evaluate(context(silent))
        self.assertIs(state, Tristate.UNKNOWN)

        # 显式负检验才构成反例
        checked = [
            Event("e1", TERM, A, frozenset({"external_class"})),
            Event("e2", TERM, B, frozenset(),
                  negative_checks=frozenset({"external_class"})),
        ]
        state, _ = claim.evaluate(context(checked))
        self.assertIs(state, Tristate.FALSE)

        proven = [
            Event("e1", TERM, A, frozenset({"external_class"})),
            Event("e2", TERM, B, frozenset({"external_class"})),
        ]
        state, witness = claim.evaluate(context(proven))
        self.assertIs(state, Tristate.TRUE)
        self.assertEqual(witness.kind, WitnessKind.COMPLETE_COVERAGE)

    def test_existential_keeps_single_example_witness(self):
        claim = ExistentialClaim("C", "有外班活动", scope=SEASON,
                                 predicate="external_class")
        state, witness = claim.evaluate(context([
            Event("e1", TERM, A, frozenset({"external_class"})),
        ]))
        self.assertIs(state, Tristate.TRUE)
        self.assertEqual(witness.kind, WitnessKind.EXAMPLE)
        self.assertEqual(witness.event_ids, ("e1",))

        state, _ = claim.evaluate(context([
            Event("e2", TERM, A, frozenset({"other"})),
        ]))
        self.assertIs(state, Tristate.UNKNOWN)

    def test_existential_falsified_only_by_explicit_negative_checks(self):
        claim = ExistentialClaim("C", "有领珍本", scope=SEASON,
                                 predicate="took_rare_book")
        # 全部对象都有显式负检验，查全后才能否证
        explicitly_checked = [
            Event("e1", TERM, A, frozenset(), negative_checks=frozenset({"took_rare_book"})),
            Event("e2", TERM, B, frozenset(), negative_checks=frozenset({"took_rare_book"})),
        ]
        state, _ = claim.evaluate(context(explicitly_checked))
        self.assertIs(state, Tristate.FALSE)

        # 仅一个对象有负检验、另一个未覆盖：转未知
        partial = explicitly_checked[:1]
        state, _ = claim.evaluate(context(partial))
        self.assertIs(state, Tristate.UNKNOWN)

    def test_count_at_least_unknown_when_not_fully_covered(self):
        claim = CountAtLeastClaim("N", "外班至少两例", scope=SEASON,
                                  predicate="external_class", minimum=2)
        one_hit = [Event("e1", TERM, A, frozenset({"external_class"}))]
        state, _ = claim.evaluate(context(one_hit))
        self.assertIs(state, Tristate.UNKNOWN)

        # 即使对象已查全，观察集合没见到正例也不等于否证，仍转未知
        full_miss = [
            Event("e1", TERM, A, frozenset()),
            Event("e2", TERM, B, frozenset()),
        ]
        state, _ = claim.evaluate(context(full_miss))
        self.assertIs(state, Tristate.UNKNOWN)

    def test_numeric_comparison_uses_measures(self):
        claim = NumericComparisonClaim("M", "A 来访不少于 2 次",
                                       term_id=TERM, subject=A,
                                       measure="visits", minimum=2)
        state, witness = claim.evaluate(context([
            Event("e1", TERM, A, frozenset(), measures={"visits": 2}),
        ]))
        self.assertIs(state, Tristate.TRUE)
        self.assertEqual(witness.event_ids, ("e1",))

        state, _ = claim.evaluate(context([
            Event("e2", TERM, A, frozenset(), measures={"visits": 1}),
        ]))
        self.assertIs(state, Tristate.FALSE)
        state, _ = claim.evaluate(context([]))
        self.assertIs(state, Tristate.UNKNOWN)

    def test_combinations_follow_kleene_logic(self):
        known = ExistentialClaim("C1", "x", scope=SEASON, predicate="p")
        unknown = ExistentialClaim("C2", "y", scope=SEASON, predicate="q")
        and_claim = AndClaim("AND", "且", parts=(known, unknown), scope=SEASON)
        or_claim = OrClaim("OR", "或", parts=(known, unknown), scope=SEASON)
        not_claim = NotClaim("NOT", "非", inner=unknown)
        rows = [Event("e1", TERM, A, frozenset({"p"}))]

        state, witness = and_claim.evaluate(context(rows))
        self.assertIs(state, Tristate.UNKNOWN)
        self.assertIsNone(witness)
        state, witness = or_claim.evaluate(context(rows))
        self.assertIs(state, Tristate.TRUE)
        self.assertEqual(witness.event_ids, ("e1",))
        state, _ = not_claim.evaluate(context(rows))
        self.assertIs(state, Tristate.UNKNOWN)


class ReassessmentFlowTests(unittest.TestCase):
    def setUp(self):
        self.events = [
            Event("event-A", TERM, A, frozenset({"external_class", "did_not_take"})),
            Event("event-B", TERM, B, frozenset({"internal_class", "did_not_take"})),
        ]
        self.engine, self.ledger = make_engine(self.events)
        self.guarantee = UniversalClaim(
            "G1", "本季无人领珍本", carrier="guarantee",
            scope=SEASON, predicate="took_rare_book", negate=True)
        self.ext = ExistentialClaim(
            "C1", "有外班活动", scope=SEASON, predicate="external_class")

    def test_withdraw_coverage_claim_flips_to_unknown_but_surviving_stays_proven(self):
        run1 = self.engine.reassess("run-1", SEASON, [self.guarantee, self.ext])
        self.assertEqual(run1.verdicts["G1"].state, Tristate.TRUE)
        self.assertEqual(run1.verdicts["C1"].state, Tristate.TRUE)

        self.ledger.withdraw("event-B", actor="来访者", note="隐去内班活动")
        run2 = self.engine.reassess("run-2", SEASON, [self.guarantee, self.ext])
        self.assertEqual(run2.verdicts["G1"].state, Tristate.UNKNOWN)
        self.assertEqual(run2.verdicts["C1"].state, Tristate.TRUE)

        # 恢复后沿处理事件复查，重新获准的确证可再次成立
        self.ledger.restore("event-B", actor="复核员", note="重新获准")
        run3 = self.engine.reassess("run-3", SEASON, [self.guarantee])
        self.assertEqual(run3.verdicts["G1"].state, Tristate.TRUE)

    def test_batch_revocation_moves_whole_batch_to_unknown(self):
        self.ledger.revoke_batch_access(["event-A", "event-B"],
                                        actor="订阅系统", note="授权撤销")
        run = self.engine.reassess("run-x", SEASON, [self.guarantee, self.ext])
        self.assertTrue(all(v.state is Tristate.UNKNOWN for v in run.verdicts.values()))
        self.assertEqual(
            self.engine.inaccessible_event_ids(SEASON),
            {"event-A": EventState.NO_ACCESS, "event-B": EventState.NO_ACCESS},
        )

    def test_public_output_never_discloses_who_withdrew_what(self):
        self.ledger.withdraw("event-B", actor="来访者本人", note="隐去内班活动记录")
        run = self.engine.reassess("run-y", SEASON, [self.guarantee])
        blob = json.dumps(run.public_dict(), ensure_ascii=False)
        for secret in ("event-B", "来访者", "隐去"):
            self.assertNotIn(secret, blob)
        # 内部审计仍保留 actor/note
        audit = self.ledger.internal_audit()
        self.assertEqual(audit[-1].actor, "来访者本人")

    def test_scope_is_archived_with_verdict(self):
        run = self.engine.reassess("run-z", SEASON, [self.ext])
        payload = run.public_dict()
        self.assertEqual(payload["term"], TERM)
        self.assertEqual(payload["subjects"], [A, B])
        self.assertEqual(payload["readable_events"], ["event-A", "event-B"])


class RosterOfficeTests(unittest.TestCase):
    def setUp(self):
        self.events = [
            Event("event-A", TERM, A, frozenset({"external_class", "did_not_take"})),
            Event("event-B", TERM, B, frozenset({"internal_class", "did_not_take"})),
        ]
        self.engine, self.ledger = make_engine(self.events)
        self.guarantee = UniversalClaim(
            "G1", "本季无人领珍本", carrier="guarantee",
            scope=SEASON, predicate="took_rare_book", negate=True)
        self.ext = ExistentialClaim(
            "C1", "有外班活动", scope=SEASON, predicate="external_class")
        self.late = ExistentialClaim(
            "L1", "当班无据的旧声明", scope=SEASON,
            predicate="late_supplementary_material")

    def _office(self):
        press = Press("印机", [Slot("s1", "ordinary"), Slot("s2", "guarantee")])
        office = RosterOffice(press)
        office.register_claim(self.guarantee, 1, True)
        office.register_claim(self.ext, 1, True)
        office.register_claim(self.late, 1, False)
        return office, press

    def test_partial_continuation_delivers_surviving_claim(self):
        office, _ = self._office()
        run1 = self.engine.reassess("run-1", SEASON,
                                    [self.guarantee, self.ext, self.late])
        office.record_authorization(run1, 1)

        self.ledger.withdraw("event-B", actor="来访者", note="隐去")
        run2 = self.engine.reassess("run-2", SEASON,
                                    [self.guarantee, self.ext, self.late])
        order = Subscription("o1", frozenset({"G1", "C1"}))
        result = office.assemble("o1", 2, order, run2)
        self.assertEqual({i.code for i in result.delivered}, {"C1"})
        self.assertEqual({i.code for i in result.rejected}, {"G1"})

    def test_missing_guarantee_slot_blocks_delivery_even_when_proven(self):
        office, press = self._office()
        run = self.engine.reassess("run-1", SEASON,
                                   [self.guarantee, self.ext, self.late])
        office.record_authorization(run, 1)
        press.slots = [s for s in press.slots if s.carrier != "guarantee"]
        order = Subscription("o2", frozenset({"G1", "C1"}))
        result = office.assemble("o2", 1, order, run)
        self.assertEqual({i.code for i in result.delivered}, {"C1"})
        self.assertIn("页签", result.rejected[0].public_reason)

    def test_claim_without_evidence_at_first_shift_can_never_reprint(self):
        office, _ = self._office()
        self.ledger.register(Event("e-late", TERM, A,
                                   frozenset({"late_supplementary_material"})))
        run = self.engine.reassess("run-late", SEASON,
                                   [self.guarantee, self.ext, self.late])
        self.assertEqual(run.verdicts["L1"].state, Tristate.TRUE)
        order = Subscription("o3", frozenset({"L1"}))
        result = office.assemble("o3", 2, order, run)
        self.assertFalse(result.delivered)
        self.assertIn("不得在当班重印", result.rejected[0].public_reason)

    def test_history_only_subscription_reads_minimal_witness_but_gets_no_roster(self):
        office, _ = self._office()
        run1 = self.engine.reassess("run-1", SEASON,
                                    [self.guarantee, self.ext, self.late])
        office.record_authorization(run1, 1)
        self.ledger.revoke_batch_access(["event-A", "event-B"],
                                        actor="系统", note="失权")
        run2 = self.engine.reassess("run-2", SEASON,
                                    [self.guarantee, self.ext, self.late])
        sub = Subscription("o4", frozenset({"G1", "C1"}), history_only=True)
        result = office.assemble("o4", 2, sub, run2)
        self.assertFalse(result.delivered)
        history = office.history_view(sub)
        self.assertEqual(set(history), {"G1", "C1"})
        self.assertEqual(history["G1"]["witness"]["kind"], "coverage")
        blob = json.dumps(history, ensure_ascii=False)
        self.assertNotIn("系统", blob)


if __name__ == "__main__":
    unittest.main()
