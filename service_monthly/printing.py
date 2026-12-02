"""印务处：按准印稿开版，掌管截稿、答辩期限、版位与实印更正。

两种行约，必须在收到最后一份回话之前由刊物选定：
* 同时陈述：等回话进编辑室，再把双方陈述排在一处；若周三那格被另一户
  紧急更正用掉，就顺延到周四加印，同等待遇不变。
* 分期刊登：取得双方明示许可后，先刊带待答标识的一项，并在加印页真实
  预留答辩版位（刊期债）；届时不能借口已经没有地方。
"""

from __future__ import annotations

from .editorial import EditorialOffice
from .errors import (
    AnonymizationActiveError,
    ConsentRequiredError,
    NoReservedSlotError,
    NoSuchCaseError,
    NotServedError,
    SlotUnavailableError,
    SplitPermissionRequiredError,
)
from .intake import IntakeOffice
from .models import (
    CaseKey,
    ChargeScope,
    ClaimScope,
    Correction,
    IssueDebt,
    IssueItem,
    IssueMode,
    PressRun,
    Reply,
    RunKind,
)


class PrintingOffice:
    def __init__(self, intake: IntakeOffice, editorial: EditorialOffice) -> None:
        self.intake = intake
        self.editorial = editorial
        self.runs: dict[RunKind, PressRun] = {}
        self.items: list[IssueItem] = []
        self._printed_keys: set[CaseKey] = set()
        self.debts: dict[str, IssueDebt] = {}
        self._modes: dict[CaseKey, IssueMode] = {}
        self._split_consent: dict[CaseKey, bool] = {}
        self._pending_simultaneous: list[str] = []
        self._seq = 0

    def _next_id(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}-{self._seq:03d}"

    # ---------- 印刷机时刻 ----------
    def configure_run(self, kind: RunKind, when: str, slots: int) -> PressRun:
        run = PressRun(kind=kind, when=when, slots=slots)
        self.runs[kind] = run
        return run

    def run(self, kind: RunKind) -> PressRun:
        return self.runs[kind]

    # ---------- 发行方式（须在最后一份回话前决定） ----------
    def choose_simultaneous(self, key: CaseKey) -> None:
        self.intake.require_key(key)
        self._modes[key] = IssueMode.SIMULTANEOUS

    def choose_split(
        self, key: CaseKey, merchant_permits: bool, complainant_permits: bool
    ) -> None:
        self.intake.require_key(key)
        if not (merchant_permits and complainant_permits):
            raise SplitPermissionRequiredError(
                "分期刊登须取得商家与投诉人的明示许可"
            )
        self._modes[key] = IssueMode.SPLIT
        self._split_consent[key] = True

    def mode_of(self, key: CaseKey) -> IssueMode:
        if key not in self._modes:
            raise ValueError("刊物尚未在最后一份回话前决定行约")
        return self._modes[key]

    # ---------- 版位 ----------
    @staticmethod
    def _unreserved_free(run: PressRun) -> int:
        """未被刊期债预留、可供其他内容使用的版位。"""
        unreserved_used = sum(1 for item in run.items if not item.uses_reservation)
        return max(0, run.slots - len(run.reserved_debt_ids)) - unreserved_used

    def _place(self, run: PressRun, item: IssueItem, *, reserved: bool = False) -> IssueItem:
        if reserved:
            # 清偿预留格：必须确有预留且物理上还有一格。
            if not run.reserved_debt_ids:
                raise NoReservedSlotError("该答辩版位并未预留，不能临时挤占")
            physical_free = run.slots - len(run.items)
            if physical_free <= 0:
                raise SlotUnavailableError(f"{run.kind.value} 已无物理版位")
            item.uses_reservation = True
        elif self._unreserved_free(run) <= 0:
            raise NoReservedSlotError(
                f"{run.kind.value} 剩余版位均已预留给待答版位，不得挪用"
            )
        run.items.append(item)
        self.items.append(item)
        self._printed_keys.add(item.key)
        return item

    def _station_label(self, key: CaseKey) -> str:
        return self.editorial.render_station(key)

    # ---------- 周三夜主印 ----------
    def print_main(self, manuscript_id: str, issue_label: str) -> list[IssueItem]:
        manuscript = self.editorial.require_approved(manuscript_id)
        key = manuscript.key
        mode = self.mode_of(key)
        run = self.runs[RunKind.MAIN_RUN]
        label = self._station_label(key)
        sheet = self.editorial.build_fact_sheet(
            manuscript.charge_id, manuscript.scope.version
        )

        if mode is IssueMode.SIMULTANEOUS:
            if not sheet.inquiry_served:
                raise NotServedError("同时陈述前，质询必须确已实际送达")
            positive = tuple(a for a in sheet.applicable_replies if a.applies)
            if not positive:
                # 刊物选择等回话：先占住顺延名额，保住同时陈述待遇。
                self._pending_simultaneous.append(manuscript_id)
                return []
            if run.free_slots() <= 0:
                # 周三这一格给了另一户紧急更正：顺延，不拆散双方陈述。
                self._pending_simultaneous.append(manuscript_id)
                return []
            return self._print_both_sides(run, manuscript, positive, label, issue_label)

        # 分期刊登：先刊带待答标识的一项，并真实预留加印版位。
        add_print = self.runs[RunKind.ADD_PRINT]
        if add_print.free_slots() <= 0:
            raise NoReservedSlotError("加印页没有可预留的答辩版位，不能先刊待答项")
        item = self._place(
            run,
            IssueItem(
                self._next_id("ITEM"),
                manuscript.charge_id,
                key,
                manuscript.scope,
                label,
                "指控",
                manuscript.title,
                RunKind.MAIN_RUN,
                issue_label,
                awaiting_reply=True,
            ),
        )
        debt = IssueDebt(
            debt_id=self._next_id("DEBT"),
            charge_id=manuscript.charge_id,
            key=key,
            scope=manuscript.scope,
            issue_label=issue_label,
            created_at=run.when,
            reserved_add_print=RunKind.ADD_PRINT,
        )
        self.debts[debt.debt_id] = debt
        add_print.reserved_debt_ids.add(debt.debt_id)
        return [item]

    def _print_both_sides(
        self, run: PressRun, manuscript, assessments, label: str, issue_label: str
    ) -> list[IssueItem]:
        printed: list[IssueItem] = [
            self._place(
                run,
                IssueItem(
                    self._next_id("ITEM"),
                    manuscript.charge_id,
                    manuscript.key,
                    manuscript.scope,
                    label,
                    "指控",
                    manuscript.title,
                    run.kind,
                    issue_label,
                ),
            )
        ]
        for assessment in assessments:
            reply = self.intake.reply(assessment.reply_id)
            printed.append(
                self._place(
                    run,
                    IssueItem(
                        self._next_id("ITEM"),
                        manuscript.charge_id,
                        manuscript.key,
                        manuscript.scope,
                        label,
                        "回应",
                        reply.text,
                        run.kind,
                        issue_label,
                    ),
                )
            )
        return printed

    # ---------- 更正文登记（可能改变指控范围） ----------
    def register_correction(
        self,
        correction_id: str,
        charge_id: str,
        new_claim: ClaimScope,
        received_at: str,
        inquiry_id: str | None = None,
        inquiry_served_at: str | None = None,
        reply_deadline: str | None = None,
    ) -> Correction:
        current = self.intake.get_charge(charge_id)
        next_scope = ChargeScope(
            claim=new_claim, version=current.scope.version + 1
        )
        correction = self.intake.apply_correction(
            correction_id, charge_id, next_scope, received_at
        )
        if correction.changes_scope and inquiry_id is not None:
            # 范围变了：新质询必须重新实际送达，回应权才重新成立。
            self.intake.serve_inquiry(
                inquiry_id,
                charge_id,
                inquiry_served_at or received_at,
                reply_deadline,
                version=correction.new_scope.version,
            )
        return correction

    # ---------- 周四加印 ----------
    def print_add_print(self, issue_label: str) -> list[IssueItem]:
        run = self.runs[RunKind.ADD_PRINT]
        printed: list[IssueItem] = []

        # 周三顺延的「同时陈述」：双方仍排在一处。
        for manuscript_id in tuple(self._pending_simultaneous):
            manuscript = self.editorial.require_approved(manuscript_id)
            sheet = self.editorial.build_fact_sheet(
                manuscript.charge_id, manuscript.scope.version
            )
            positive = tuple(a for a in sheet.applicable_replies if a.applies)
            label = self._station_label(manuscript.key)
            printed.extend(
                self._print_both_sides(run, manuscript, positive, label, issue_label)
            )
            self._pending_simultaneous.remove(manuscript_id)

        # 先清偿分期刊登留下的刊期债：预留格优先于其他内容。
        for debt in tuple(self.debts.values()):
            if debt.satisfied or debt.canceled_reason is not None:
                continue
            if debt.reserved_add_print is not RunKind.ADD_PRINT:
                continue
            if debt.debt_id not in run.reserved_debt_ids:
                raise NoReservedSlotError(
                    "加印页未预留该答辩版位，不能以没有地方为借口"
                )
            current = self.intake.get_charge(debt.charge_id)
            # 更正文改变范围后，刊期债随之对齐到现行版本。
            debt.scope = current.scope
            sheet = self.editorial.build_fact_sheet(
                debt.charge_id, current.scope.version
            )
            label = self.editorial.render_station(debt.key)
            valid = tuple(
                a
                for a in sheet.applicable_replies
                if self._within_deadline(self.intake.reply(a.reply_id))
            )
            if not valid:
                # 无期限内的有效反驳：刊期债仍然有效，留待后续，不得注销。
                continue
            for assessment in valid:
                reply = self.intake.reply(assessment.reply_id)
                printed.append(
                    self._place(
                        run,
                        IssueItem(
                            self._next_id("ITEM"),
                            debt.charge_id,
                            debt.key,
                            current.scope,
                            label,
                            "回应",
                            reply.text,
                            RunKind.ADD_PRINT,
                            issue_label,
                        ),
                        reserved=True,
                    )
                )
            debt.satisfied = True
            debt.satisfied_by = ",".join(a.reply_id for a in valid)
            run.reserved_debt_ids.discard(debt.debt_id)

        # 更正文（尚未实印的）；不得占用已预留的答辩版位，也不挪用刚清偿的格子。
        for correction in self.intake.all_corrections():
            if correction.printed_run is not None:
                continue
            physical_free = run.slots - len(run.items)
            if physical_free <= 0 or self._unreserved_free(run) <= 0:
                break
            correction.printed_run = run.kind.value
            run.corrections_printed.append(correction.correction_id)
            label = self.editorial.render_station(correction.key)
            printed.append(
                self._place(
                    run,
                    IssueItem(
                        self._next_id("ITEM"),
                        correction.charge_id,
                        correction.key,
                        correction.new_scope,
                        label,
                        "更正",
                        f"更正文 {correction.correction_id}：范围改为 "
                        f"{correction.new_scope.claim.value}",
                        RunKind.ADD_PRINT,
                        issue_label,
                    ),
                )
            )
        return printed

    def _within_deadline(self, reply: Reply) -> bool:
        deadline = self.intake.deadline_for(reply)
        return deadline is None or reply.received_at <= deadline

    def open_debts(self, key: CaseKey | None = None) -> tuple[IssueDebt, ...]:
        debts = [
            d
            for d in self.debts.values()
            if not d.satisfied and d.canceled_reason is None
        ]
        if key is not None:
            debts = [d for d in debts if d.key == key]
        return tuple(debts)

    # ---------- 读者端查刊：只认真实印出的版面，严格按案卷键隔离 ----------
    def lookup_issue(self, key: CaseKey) -> list[IssueItem]:
        if key not in self._printed_keys:
            raise NoSuchCaseError(f"读者端查不到已开版的该案卷：{key}")
        return [item for item in self.items if item.key == key]

    def reader_view(self, key: CaseKey) -> list[dict]:
        return [
            {
                "issue": item.issue_label,
                "run": item.run.value,
                "kind": item.kind,
                "station": item.station_label,
                "scope": item.scope.claim.value,
                "body": item.body,
                "awaiting_reply": item.awaiting_reply,
            }
            for item in self.lookup_issue(key)
        ]
