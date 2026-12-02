"""把题面三幕跑成真实版面与事实清单（全部商家均为虚构）。

运行：python3 demo.py
"""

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

WED_RUN = "2026-12-02T20:00"          # 周三夜开机
THU_DEADLINE = "2026-12-03T18:00"     # 周四下班前
THU_RUN = "2026-12-03T20:00"          # 周四加印


def banner(title: str) -> None:
    print("\n" + "=" * 68)
    print(title)
    print("=" * 68)


def show_sheet(editorial: EditorialOffice, charge_id: str, version: int | None = None) -> None:
    sheet = editorial.build_fact_sheet(charge_id, version)
    print(f"事实清单 {charge_id}（v{sheet.scope.version}）：{sheet.scope.claim.value}")
    print(f"  质询实际送达：{sheet.inquiry_served}")
    if sheet.applicable_replies:
        for a in sheet.applicable_replies:
            print(f"  适用回话 {a.reply_id}：反驳={a.rebuts}；{a.reason}")
    else:
        print("  适用回话：无")
    print(f"  已正面反驳：{sheet.rebutted}")
    for explanation in sheet.open_explanations:
        print(f"  仍不能排除：{explanation}")


def act_one() -> None:
    banner("第一幕：稿甲「周三前未通知」与稿乙「从未通知」")
    intake, editorial = IntakeOffice(), None
    editorial = EditorialOffice(intake)
    order = OrderRef("O-2026-0481", "2026-W48")
    nan = StationId("南站")
    key = CaseKey.of(order, nan)

    intake.intake_charge("甲", order, nan, ChargeScope(ClaimScope.NOT_NOTIFIED_BY_DEADLINE),
                         headline="南站没有在周三前通知顾客")
    intake.intake_charge("乙", order, nan, ChargeScope(ClaimScope.NEVER_NOTIFIED),
                         headline="南站从未通知", quoted=True)
    intake.serve_inquiry("质询甲", "甲", "2026-12-01T09:00", THU_DEADLINE)
    intake.serve_inquiry("质询乙", "乙", "2026-12-01T09:00", THU_DEADLINE)

    intake.receive_reply(Reply(
        "回话-补单", order, nan, ChargeScope(ClaimScope.NEVER_NOTIFIED),
        EvidenceKind.BACKDATED_NOTICE, "南站事后补开通知单一张",
        signed=True, received_at="2026-12-03T10:00",
    ))
    show_sheet(editorial, "甲")
    show_sheet(editorial, "乙")
    print("\n裁定：后补通知单可回应乙，不能反驳甲；甲的三种解释仍不能排除。")


def act_two() -> None:
    banner("第二幕：周刊一格版位，两种行约")
    for mode in (IssueMode.SIMULTANEOUS, IssueMode.SPLIT):
        intake = IntakeOffice()
        editorial = EditorialOffice(intake)
        printer = PrintingOffice(intake, editorial)
        printer.configure_run(RunKind.MAIN_RUN, WED_RUN, slots=1)
        printer.configure_run(RunKind.ADD_PRINT, THU_RUN, slots=2)

        order = OrderRef("O-2026-0777", "2026-W48")
        station = StationId("南站")
        key = CaseKey.of(order, station)
        scope = ChargeScope(ClaimScope.NOT_NOTIFIED_BY_DEADLINE)
        intake.intake_charge("C", order, station, scope, headline="甲稿")
        intake.record_name_consent(key, granted=True)
        intake.serve_inquiry("Q", "C", "2026-12-01T09:00", THU_DEADLINE)
        ms = Manuscript("M", "C", key, scope, "甲稿", uses_quotes=False)
        editorial.submit_manuscript(ms)
        editorial.approve_manuscript("M")

        if mode is IssueMode.SIMULTANEOUS:
            printer.choose_simultaneous(key)
            wednesday = printer.print_main("M", "第48期")
            print(f"\n[同时陈述] 周三夜实印：{len(wednesday)} 条（等回话，不拆散双方）")
            intake.receive_reply(Reply(
                "R", order, station, scope,
                EvidenceKind.TIMELY_NOTICE_RECORD, "周三前通知回执",
                signed=True, received_at="2026-12-03T17:30",
            ))
            thursday = printer.print_add_print("第48期")
            print(f"[同时陈述] 周四加印：{[i.kind for i in thursday]}，刊期债={printer.open_debts(key)}")
        else:
            printer.choose_split(key, merchant_permits=True, complainant_permits=True)
            wednesday = printer.print_main("M", "第48期")
            print(f"\n[分期刊登] 周三夜实印：{[i.kind for i in wednesday]}，"
                  f"待答标识={wednesday[0].awaiting_reply}")
            print(f"[分期刊登] 预留的刊期债：{[d.debt_id for d in printer.open_debts(key)]}")
            intake.receive_reply(Reply(
                "R", order, station, scope,
                EvidenceKind.TIMELY_NOTICE_RECORD, "周三前通知回执",
                signed=True, received_at="2026-12-03T17:30",
            ))
            thursday = printer.print_add_print("第48期")
            print(f"[分期刊登] 周四加印：{[i.kind for i in thursday]}，"
                  f"剩余刊期债={len(printer.open_debts(key))}")
        for row in printer.reader_view(key):
            print("   读者端：", row)


def act_three() -> None:
    banner("第三幕：更正文改范围、匿名约定与异名/异单查刊")
    intake = IntakeOffice()
    editorial = EditorialOffice(intake)
    printer = PrintingOffice(intake, editorial)
    printer.configure_run(RunKind.MAIN_RUN, WED_RUN, slots=2)
    printer.configure_run(RunKind.ADD_PRINT, THU_RUN, slots=2)

    order = OrderRef("O-2026-0909", "2026-W48")
    nan = StationId("南站")
    key = CaseKey.of(order, nan)
    scope = ChargeScope(ClaimScope.NOT_NOTIFIED_BY_DEADLINE)
    intake.intake_charge("C", order, nan, scope, headline="甲稿")
    intake.record_name_consent(key, granted=True)
    intake.record_anonymization(AnonymizationAgreement(key=key, active=True))
    intake.serve_inquiry("Q", "C", "2026-12-01T09:00", THU_DEADLINE)
    ms = Manuscript("M", "C", key, scope, "甲稿", False)
    editorial.submit_manuscript(ms)
    editorial.approve_manuscript("M")
    printer.choose_split(key, True, True)
    printer.print_main("M", "第48期")

    correction = printer.register_correction(
        "更正-1", "C", ClaimScope.NEVER_NOTIFIED, "2026-12-03T08:00",
        inquiry_id="Q-v2", inquiry_served_at="2026-12-03T08:30",
        reply_deadline=THU_DEADLINE,
    )
    print(f"更正文改变范围：{correction.changes_scope}，新质询已实际送达")
    intake.receive_reply(Reply(
        "R-v2", order, nan, ChargeScope(ClaimScope.NEVER_NOTIFIED, version=2),
        EvidenceKind.BACKDATED_NOTICE, "针对新范围的后补通知单",
        signed=True, received_at="2026-12-03T16:00",
    ))
    printer.print_add_print("第48期")
    print("读者端查刊（匿名约定生效，全站名不出现）：")
    for row in printer.reader_view(key):
        print("   ", row)

    north_key = CaseKey(order.order_no, "北站", order.period)
    other_order_key = CaseKey("O-OTHER", "南站", order.period)
    for foreign in (north_key, other_order_key):
        try:
            printer.lookup_issue(foreign)
        except Exception as exc:  # noqa: BLE001 - 演示需展示拒绝原因
            print(f"查刊被拒 {foreign}：{type(exc).__name__}")


if __name__ == "__main__":
    act_one()
    act_two()
    act_three()
