"""编审处：为每项待刊事实整理事实清单，并核准稿件。

事实清单必须如实回答三件事：
1. 接件程序真实送过哪一种指控、质询是否实际送达该站；
2. 哪些签过名的回话适用于它（范围、订单、站名、版本都要对得上）；
3. 在现有证据下，哪几种解释仍然不能排除。
"""

from __future__ import annotations

from .errors import (
    AnonymizationActiveError,
    ConsentRequiredError,
    ManuscriptNotApprovedError,
    ScopeMismatchError,
)
from .intake import IntakeOffice
from .models import (
    CaseKey,
    ChargeScope,
    ClaimScope,
    EvidenceKind,
    FactSheet,
    Manuscript,
    Reply,
    ReplyAssessment,
    StationId,
)

# 未被正面反驳时，各指控仍然不能排除的解释。
OPEN_EXPLANATIONS: dict[ClaimScope, tuple[str, ...]] = {
    ClaimScope.NOT_NOTIFIED_BY_DEADLINE: (
        "服务站确实未在周三前通知，但稍后补发了通知",
        "周三前的通知已经发出但记录缺失",
        "通知经第三方渠道转交，时点无法核定",
    ),
    ClaimScope.NEVER_NOTIFIED: (
        "通知确曾发出，投诉人未收到",
        "通知留存在另一张同名订单下，归属待查",
    ),
}


class EditorialOffice:
    def __init__(self, intake: IntakeOffice) -> None:
        self.intake = intake
        self._manuscripts: dict[str, Manuscript] = {}

    # ---------- 事实清单 ----------
    def build_fact_sheet(self, charge_id: str, version: int | None = None) -> FactSheet:
        charge = self.intake.get_charge(charge_id, version)
        key = charge.key
        inquiry = self.intake.inquiry_for(charge_id, charge.scope.version)
        assessments: list[ReplyAssessment] = []
        for reply in self.intake.replies_for(key):
            assessments.append(self.assess_reply(charge_id, reply.reply_id, version))
        applicable = tuple(a for a in assessments if a.applies)
        rebutted = any(a.rebuts for a in applicable)
        open_explanations = () if rebutted else OPEN_EXPLANATIONS[charge.scope.claim]
        consent = self.intake.name_consent(key)
        anon = self.intake.anonymization(key)
        return FactSheet(
            charge_id=charge_id,
            key=key,
            scope=charge.scope,
            charge_intaked=True,
            inquiry_served=inquiry is not None and inquiry.served,
            applicable_replies=applicable,
            rebutted=rebutted,
            open_explanations=open_explanations,
            name_consent_active=bool(consent and consent.active()),
            anonymization_active=bool(anon and anon.active),
        )

    def assess_reply(
        self, charge_id: str, reply_id: str, version: int | None = None
    ) -> ReplyAssessment:
        charge = self.intake.get_charge(charge_id, version)
        reply = self.intake.reply(reply_id)
        evidence = reply.evidence
        if reply.key != charge.key:
            return ReplyAssessment(
                reply_id, False, "订单号或服务站名不同，属于另一案卷，不得抵扣", evidence, False
            )
        if not reply.target_scope.matches(charge.scope):
            reason = (
                f"回话针对「{reply.target_scope.claim.value}」，"
                f"本项指控是「{charge.scope.claim.value}」；换标题或改用引号不改变范围"
            )
            return ReplyAssessment(reply_id, False, reason, evidence, False)
        inquiry = self.intake.inquiry_for(charge_id, charge.scope.version)
        if inquiry is None or not inquiry.served:
            return ReplyAssessment(reply_id, False, "该范围的质询从未实际送达，回应权不成立", evidence, False)
        rebuts = reply.rebuts(charge.scope)
        if rebuts:
            reason = f"{evidence.value}足以正面反驳「{charge.scope.claim.value}」"
        else:
            reason = f"{evidence.value}不足以反驳「{charge.scope.claim.value}」，只可作旁证"
        return ReplyAssessment(reply_id, True, reason, evidence, rebuts)

    # ---------- 站名刊出 ----------
    def authorize_name_publication(self, key: CaseKey) -> StationId:
        consent = self.intake.name_consent(key)
        if consent is None or not consent.active():
            raise ConsentRequiredError("刊物取得必要同意后才可刊出投诉指向的站名")
        anon = self.intake.anonymization(key)
        if anon is not None and anon.active:
            raise AnonymizationActiveError("有效匿名约定存续期间，不得向读者揭出当事人名称")
        return StationId(key.station_name)

    def render_station(self, key: CaseKey) -> str:
        anon = self.intake.anonymization(key)
        anonymous = bool(anon and anon.active)
        if not anonymous:
            self.authorize_name_publication(key)
        return StationId(key.station_name).display(anonymous)

    # ---------- 稿件 ----------
    def submit_manuscript(self, manuscript: Manuscript) -> Manuscript:
        charge = self.intake.get_charge(manuscript.charge_id, manuscript.scope.version)
        # 换标题或加引号，都不能让稿件自动指向另一个主张。
        if not manuscript.scope.matches(charge.scope):
            raise ScopeMismatchError("稿件主张范围必须与指控当前版本一致")
        self._manuscripts[manuscript.manuscript_id] = manuscript
        return manuscript

    def approve_manuscript(self, manuscript_id: str) -> Manuscript:
        manuscript = self._require_manuscript(manuscript_id)
        manuscript.approved = True
        return manuscript

    def require_approved(self, manuscript_id: str) -> Manuscript:
        manuscript = self._require_manuscript(manuscript_id)
        if not manuscript.approved:
            raise ManuscriptNotApprovedError("稿件尚未经编审处核准，不得开版")
        return manuscript

    def manuscript(self, manuscript_id: str) -> Manuscript:
        return self._require_manuscript(manuscript_id)

    def _require_manuscript(self, manuscript_id: str) -> Manuscript:
        if manuscript_id not in self._manuscripts:
            raise ManuscriptNotApprovedError(f"未知稿件：{manuscript_id}")
        return self._manuscripts[manuscript_id]

    # ---------- 把一句回话挂到一项待刊主张上 ----------
    def attach_reply(self, manuscript_id: str, reply_id: str) -> ReplyAssessment:
        manuscript = self.require_approved(manuscript_id)
        assessment = self.assess_reply(manuscript.charge_id, reply_id, manuscript.scope.version)
        if not assessment.applies:
            raise ScopeMismatchError(assessment.reason)
        return assessment
