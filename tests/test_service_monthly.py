"""《服务月报》规则测试：每个用例对应题面中的一条硬约束。"""

import unittest

from service_monthly import (
    AnonymizationAgreement,
    CaseKey,
    ChargeScope,
    ClaimScope,
    EditorialOffice,
    EvidenceKind,
    IntakeOffice,
    IssueMode,
    Manuscript,
    OrderRef,
    PrintingOffice,
    Reply,
    RunKind,
    StationId,
)
from service_monthly.errors import (
    AnonymizationActiveError,
    ConsentRequiredError,
    NoReservedSlotError,
    NoSuchCaseError,
    NotServedError,
    ReplyNotApplicableError,
    ScopeMismatchError,
    SplitPermissionRequiredError,
)

WED = "2026-12-02T18:00"       # 周三夜开机
THU_DEADLINE = "2026-12-03T18:00"  # 周四下班前
THU_RUN = "2026-12-03T20:00"    # 周四加印


def make_case(intake: IntakeOffice, charge_id="C1", station_name="南站", order_no="O-100"):
    order = OrderRef(order_no, "2026-W48")
    station = StationId(station_name)
    scope_a = ChargeScope(ClaimScope.NOT_NOTIFIED_BY_DEADLINE)
    charge = intake.intake_charge(
        charge_id, order, station, scope_a,
        headline="南站没有在周三前通知顾客",
    )
    return order, station, charge, CaseKey.of(order, station)


def make_office(slots_main=2, slots_add=2):
    intake = IntakeOffice()
    editorial = EditorialOffice(intake)
    printer = PrintingOffice(intake, editorial)
    printer.configure_run(RunKind.MAIN_RUN, WED, slots_main)
    printer.configure_run(RunKind.ADD_PRINT, THU_RUN, slots_add)
    return intake, editorial, printer


class ReplyScopeTests(unittest.TestCase):
    def setUp(self):
        self.intake = IntakeOffice()
        self.editorial = EditorialOffice(self.intake)
        self.order, self.station, self.charge_a, self.key = make_case(self.intake)
        # 乙是另一项指控（同一案卷，不同范围）。
        self.charge_b = self.intake.intake_charge(
            "C2", self.order, self.station,
            ChargeScope(ClaimScope.NEVER_NOTIFIED),
            headline="南站从未通知", quoted=True,
        )
        self.intake.serve_inquiry("Q-A", "C1", "2026-12-01T09:00", THU_DEADLINE)
        self.intake.serve_inquiry("Q-B", "C2", "2026-12-01T09:00", THU_DEADLINE)

    def test_backdated_notice_rebuts_never_but_not_deadline_claim(self):
        reply = Reply(
            "R1", self.order, self.station,
            ChargeScope(ClaimScope.NEVER_NOTIFIED),
            EvidenceKind.BACKDATED_NOTICE,
            "南站事后补开通知单一张", signed=True, received_at="2026-12-03T10:00",
        )
        self.intake.receive_reply(reply)

        sheet_a = self.editorial.build_fact_sheet("C1")
        self.assertFalse(sheet_a.rebutted)
        self.assertEqual(len(sheet_a.applicable_replies), 0)
        self.assertEqual(len(sheet_a.open_explanations), 3)

        sheet_b = self.editorial.build_fact_sheet("C2")
        self.assertTrue(sheet_b.rebutted)
        self.assertEqual(sheet_b.open_explanations, ())
        self.assertTrue(sheet_b.applicable_replies[0].applies)

    def test_renaming_or_quoting_does_not_change_scope(self):
        # 把标题改成乙的措辞、加上引号，范围仍然是甲。
        ms = Manuscript(
            "M1", "C1", self.key,
            ChargeScope(ClaimScope.NOT_NOTIFIED_BY_DEADLINE),
            title="南站“从未通知”", uses_quotes=True,
        )
        self.editorial.submit_manuscript(ms)
        self.editorial.approve_manuscript("M1")
        reply = Reply(
            "R1", self.order, self.station,
            ChargeScope(ClaimScope.NEVER_NOTIFIED),
            EvidenceKind.BACKDATED_NOTICE, "补开通知单",
            signed=True, received_at="2026-12-03T10:00",
        )
        self.intake.receive_reply(reply)
        with self.assertRaises(ScopeMismatchError):
            self.editorial.attach_reply("M1", "R1")

    def test_timely_record_rebuts_both_claims(self):
        reply = Reply(
            "R2", self.order, self.station,
            ChargeScope(ClaimScope.NOT_NOTIFIED_BY_DEADLINE),
            EvidenceKind.TIMELY_NOTICE_RECORD, "系统留有周三前通知回执",
            signed=True, received_at="2026-12-02T15:00",
        )
        self.intake.receive_reply(reply)
        self.assertTrue(self.editorial.build_fact_sheet("C1").rebutted)
        # 该回话只答甲；乙另有其质询，不能自动抵扣。
        sheet_b = self.editorial.build_fact_sheet("C2")
        self.assertFalse(sheet_b.rebutted)

    def test_unsigned_reply_rejected(self):
        reply = Reply(
            "R3", self.order, self.station,
            ChargeScope(ClaimScope.NEVER_NOTIFIED),
            EvidenceKind.BARE_DENIAL, "口头否认",
            signed=False, received_at="2026-12-03T10:00",
        )
        with self.assertRaises(ReplyNotApplicableError):
            self.intake.receive_reply(reply)

    def test_reply_without_served_inquiry_has_no_right_of_reply(self):
        other_order = OrderRef("O-200", "2026-W48")
        self.intake.intake_charge(
            "C9", other_order, self.station,
            ChargeScope(ClaimScope.NEVER_NOTIFIED),
        )
        reply = Reply(
            "R9", other_order, self.station,
            ChargeScope(ClaimScope.NEVER_NOTIFIED),
            EvidenceKind.BACKDATED_NOTICE, "补单",
            signed=True, received_at="2026-12-03T10:00",
        )
        with self.assertRaises(NotServedError):
            self.intake.receive_reply(reply)


class ConsentAndAnonymizationTests(unittest.TestCase):
    def test_name_requires_consent(self):
        intake, editorial, _ = make_office()
        _, _, _, key = make_case(intake)
        with self.assertRaises(ConsentRequiredError):
            editorial.authorize_name_publication(key)
        intake.record_name_consent(key, granted=True)
        self.assertEqual(editorial.render_station(key), "南站")

    def test_active_anonymization_blocks_name_even_if_approved(self):
        intake, editorial, printer = make_office()
        order, station, charge, key = make_case(intake)
        intake.record_name_consent(key, granted=True)
        intake.record_anonymization(AnonymizationAgreement(key=key, active=True))
        intake.serve_inquiry("Q1", "C1", "2026-12-01", THU_DEADLINE)
        with self.assertRaises(AnonymizationActiveError):
            editorial.authorize_name_publication(key)
        self.assertEqual(editorial.render_station(key), "某服务站")

        ms = Manuscript("M1", "C1", key, charge.scope, "甲稿", False)
        editorial.submit_manuscript(ms)
        editorial.approve_manuscript("M1")
        printer.choose_split(key, True, True)
        items = printer.print_main("M1", "第48期")
        self.assertEqual(items[0].station_label, "某服务站")
        for row in printer.reader_view(key):
            self.assertNotIn("南站", row["station"])


class CrossStationTests(unittest.TestCase):
    def test_same_order_number_other_station_is_a_different_case(self):
        intake, editorial, printer = make_office()
        order, station, charge_a, key_nan = make_case(intake)
        north = StationId("北站")
        key_north = CaseKey.of(order, north)
        # 另一家分站的同名订单质询。
        intake.intake_charge("C-N", order, north,
                             ChargeScope(ClaimScope.NOT_NOTIFIED_BY_DEADLINE))
        intake.serve_inquiry("Q-N", "C-N", "2026-12-01", THU_DEADLINE)
        north_reply = Reply(
            "RN", order, north,
            ChargeScope(ClaimScope.NOT_NOTIFIED_BY_DEADLINE),
            EvidenceKind.TIMELY_NOTICE_RECORD, "北站的回执",
            signed=True, received_at="2026-12-03T11:00",
        )
        intake.receive_reply(north_reply)
        # 北站的回话不得扣到南站案卷。
        sheet = editorial.build_fact_sheet("C1")
        self.assertEqual(sheet.applicable_replies, ())
        with self.assertRaises(NoSuchCaseError):
            printer.lookup_issue(key_north)  # 北站从未开版，查无此期
        # 南站案卷也看不到北站的条目。
        intake.serve_inquiry("Q1", "C1", "2026-12-01", THU_DEADLINE)
        self.assertEqual(
            [a for a in editorial.build_fact_sheet("C1").applicable_replies],
            [],
        )


class SimultaneousModeTests(unittest.TestCase):
    def _approved(self, intake, editorial):
        order, station, charge, key = make_case(intake)
        intake.record_name_consent(key, granted=True)
        intake.serve_inquiry("Q1", "C1", "2026-12-01", THU_DEADLINE)
        ms = Manuscript("M1", "C1", key, charge.scope, "甲稿", False)
        editorial.submit_manuscript(ms)
        editorial.approve_manuscript("M1")
        return order, station, key, ms

    def test_charge_and_reply_printed_together_when_reply_arrives_first(self):
        intake, editorial, printer = make_office()
        order, station, key, ms = self._approved(intake, editorial)
        intake.receive_reply(Reply(
            "R1", order, station, ms.scope,
            EvidenceKind.TIMELY_NOTICE_RECORD, "周三前回执",
            signed=True, received_at="2026-12-02T15:00",
        ))
        printer.choose_simultaneous(key)
        items = printer.print_main("M1", "第48期")
        kinds = [i.kind for i in items]
        self.assertEqual(kinds, ["指控", "回应"])
        view = printer.reader_view(key)
        self.assertEqual(len(view), 2)
        self.assertEqual({r["issue"] for r in view}, {"第48期"})

    def test_wait_for_reply_loses_wednesday_slot_but_keeps_joint_treatment(self):
        # 加印三格：一格预留给另一户的待答项，两格承载本案顺延的双方陈述。
        intake, editorial, printer = make_office(slots_main=1, slots_add=3)
        order, station, key, ms = self._approved(intake, editorial)
        printer.choose_simultaneous(key)
        # 周三回话未到：刊物选择等回话，顺延名额先占住，另一户可占用周三格。
        self.assertEqual(printer.print_main("M1", "第48期"), [])
        other = OrderRef("O-777", "2026-W48")
        other_station = StationId("西站")
        other_key = CaseKey.of(other, other_station)
        intake.intake_charge("C7", other, other_station,
                             ChargeScope(ClaimScope.NEVER_NOTIFIED))
        intake.record_name_consent(other_key, granted=True)
        intake.serve_inquiry("Q7", "C7", "2026-12-01", THU_DEADLINE)
        other_ms = Manuscript("M7", "C7", other_key,
                              ChargeScope(ClaimScope.NEVER_NOTIFIED), "紧急更正", False)
        editorial.submit_manuscript(other_ms)
        editorial.approve_manuscript("M7")
        printer.choose_split(other_key, True, True)
        urgent = printer.print_main("M7", "第48期")
        self.assertEqual(len(urgent), 1)

        # 周四下班前反驳到达，加印时双方陈述仍在同一期同一处。
        intake.receive_reply(Reply(
            "R1", order, station, ms.scope,
            EvidenceKind.TIMELY_NOTICE_RECORD, "周三前回执",
            signed=True, received_at="2026-12-03T17:30",
        ))
        add_items = printer.print_add_print("第48期")
        self.assertEqual([i.kind for i in add_items], ["指控", "回应"])
        self.assertTrue(all(i.issue_label == "第48期" for i in add_items))
        self.assertEqual(printer.open_debts(key), ())


class SplitModeTests(unittest.TestCase):
    def _approved(self, intake, editorial):
        order, station, charge, key = make_case(intake)
        intake.record_name_consent(key, granted=True)
        intake.serve_inquiry("Q1", "C1", "2026-12-01", THU_DEADLINE)
        ms = Manuscript("M1", "C1", key, charge.scope, "甲稿（待答）", False)
        editorial.submit_manuscript(ms)
        editorial.approve_manuscript("M1")
        return order, station, key, ms

    def test_split_needs_explicit_permission_from_both_sides(self):
        intake, editorial, printer = make_office()
        _, _, key, _ = self._approved(intake, editorial)
        with self.assertRaises(SplitPermissionRequiredError):
            printer.choose_split(key, merchant_permits=True, complainant_permits=False)

    def test_split_prints_pending_item_and_reserves_real_add_print_slot(self):
        intake, editorial, printer = make_office(slots_add=1)
        order, station, key, ms = self._approved(intake, editorial)
        printer.choose_split(key, True, True)
        items = printer.print_main("M1", "第48期")
        self.assertTrue(items[0].awaiting_reply)
        debt = printer.open_debts(key)[0]
        self.assertIn(debt.debt_id, printer.run(RunKind.ADD_PRINT).reserved_debt_ids)

        # 加印唯一一格已被预留：另一户的更正文不得挪用。
        other_order = OrderRef("O-888", "2026-W48")
        other_station = StationId("东站")
        other_key = CaseKey.of(other_order, other_station)
        intake.intake_charge("C8", other_order, other_station,
                             ChargeScope(ClaimScope.NEVER_NOTIFIED))
        intake.record_name_consent(other_key, granted=True)
        intake.serve_inquiry("Q8", "C8", "2026-12-01", THU_DEADLINE)
        printer.register_correction(
            "X8", "C8", ClaimScope.NOT_NOTIFIED_BY_DEADLINE,
            "2026-12-03T09:00", inquiry_id="Q8-v2",
            inquiry_served_at="2026-12-03T09:30", reply_deadline=THU_DEADLINE,
        )
        add = printer.runs[RunKind.ADD_PRINT]
        self.assertEqual(PrintingOffice._unreserved_free(add), 0)

        # 期限内反驳到达，刊期债在加印中真实清偿；更正文因唯一一格已预留而未印出。
        intake.receive_reply(Reply(
            "R1", order, station, ms.scope,
            EvidenceKind.TIMELY_NOTICE_RECORD, "周三前回执",
            signed=True, received_at="2026-12-03T17:00",
        ))
        printed = printer.print_add_print("第48期")
        self.assertEqual([i.kind for i in printed], ["回应"])
        self.assertIsNone(intake.correction("X8").printed_run)
        self.assertEqual(printer.open_debts(key), ())
        view = printer.reader_view(key)
        self.assertEqual([r["run"] for r in view], ["周三夜主印", "周四加印一页"])

    def test_late_reply_leaves_debt_open(self):
        intake, editorial, printer = make_office()
        order, station, key, ms = self._approved(intake, editorial)
        printer.choose_split(key, True, True)
        printer.print_main("M1", "第48期")
        intake.receive_reply(Reply(
            "R1", order, station, ms.scope,
            EvidenceKind.TIMELY_NOTICE_RECORD, "迟来的回执",
            signed=True, received_at="2026-12-03T19:30",  # 已过周四下班
        ))
        printed = printer.print_add_print("第48期")
        self.assertEqual(printed, [])
        self.assertEqual(len(printer.open_debts(key)), 1)

    def test_insufficient_reply_does_not_satisfy_debt(self):
        intake, editorial, printer = make_office()
        order, station, key, ms = self._approved(intake, editorial)
        printer.choose_split(key, True, True)
        printer.print_main("M1", "第48期")
        # 乙是另一项指控，先收下并送达乙质询；乙的回话对甲不适用。
        intake.intake_charge("C2", order, station,
                             ChargeScope(ClaimScope.NEVER_NOTIFIED))
        intake.serve_inquiry("Q2", "C2", "2026-12-01", THU_DEADLINE)
        intake.receive_reply(Reply(
            "R2", order, station,
            ChargeScope(ClaimScope.NEVER_NOTIFIED),
            EvidenceKind.BACKDATED_NOTICE, "补单",
            signed=True, received_at="2026-12-03T10:05",
        ))
        printer.print_add_print("第48期")
        self.assertEqual(len(printer.open_debts(key)), 1)


class CorrectionTests(unittest.TestCase):
    def test_scope_changing_correction_requires_new_served_inquiry(self):
        # 加印两格：一格清偿刊期债，一格实印更正文。
        intake, editorial, printer = make_office(slots_add=2)
        order, station, charge, key = make_case(intake)
        intake.record_name_consent(key, granted=True)
        intake.serve_inquiry("Q1", "C1", "2026-12-01", THU_DEADLINE)
        ms = Manuscript("M1", "C1", key, charge.scope, "甲稿", False)
        editorial.submit_manuscript(ms)
        editorial.approve_manuscript("M1")
        printer.choose_split(key, True, True)
        printer.print_main("M1", "第48期")

        # 更正文把甲改成乙；新质询随更正文送达。
        correction = printer.register_correction(
            "X1", "C1", ClaimScope.NEVER_NOTIFIED,
            "2026-12-03T08:00", inquiry_id="Q1-v2",
            inquiry_served_at="2026-12-03T08:30", reply_deadline=THU_DEADLINE,
        )
        self.assertTrue(correction.changes_scope)
        current = intake.get_charge("C1")
        self.assertEqual(current.scope.claim, ClaimScope.NEVER_NOTIFIED)
        self.assertEqual(current.scope.version, 2)

        # 旧版甲的回话不能自动答新版乙。
        intake.receive_reply(Reply(
            "R-old", order, station,
            ChargeScope(ClaimScope.NOT_NOTIFIED_BY_DEADLINE, version=1),
            EvidenceKind.TIMELY_NOTICE_RECORD, "只答旧甲",
            signed=True, received_at="2026-12-03T09:00",
        ))
        sheet_v2 = editorial.build_fact_sheet("C1", version=2)
        self.assertFalse(sheet_v2.rebutted)
        self.assertTrue(sheet_v2.inquiry_served)

        # 期限内对新范围的反驳到达：加印同时实印更正文与回应，刊期债清偿。
        intake.receive_reply(Reply(
            "R-new", order, station,
            ChargeScope(ClaimScope.NEVER_NOTIFIED, version=2),
            EvidenceKind.BACKDATED_NOTICE, "针对新指控的补单",
            signed=True, received_at="2026-12-03T16:00",
        ))
        printed = printer.print_add_print("第48期")
        kinds = [i.kind for i in printed]
        self.assertIn("更正", kinds)
        self.assertIn("回应", kinds)
        self.assertEqual(printer.open_debts(key), ())


class LookupIsolationTests(unittest.TestCase):
    def test_other_order_and_other_station_cannot_find_or_attach_this_issue(self):
        intake, editorial, printer = make_office()
        order, station, charge, key = make_case(intake)
        intake.record_name_consent(key, granted=True)
        intake.serve_inquiry("Q1", "C1", "2026-12-01", THU_DEADLINE)
        ms = Manuscript("M1", "C1", key, charge.scope, "甲稿", False)
        editorial.submit_manuscript(ms)
        editorial.approve_manuscript("M1")
        printer.choose_split(key, True, True)
        printer.print_main("M1", "第48期")

        # 异名分站 + 同名订单：查刊必须落空。
        north_key = CaseKey(order.order_no, "北站", order.period)
        with self.assertRaises(NoSuchCaseError):
            printer.lookup_issue(north_key)
        # 同一站、另一张订单：同样落空。
        other_order_key = CaseKey("O-999", "南站", order.period)
        with self.assertRaises(NoSuchCaseError):
            printer.lookup_issue(other_order_key)
        # 本案自身查得到待答项。
        self.assertEqual(len(printer.lookup_issue(key)), 1)


if __name__ == "__main__":
    unittest.main()
