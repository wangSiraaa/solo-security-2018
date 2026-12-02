"""接件程序：收下指控、登记实际送达的质询与签过名的答复。

案卷隔离键始终是「订单号 + 服务站名 + 所指时段」。另一家分站的同名
订单质询、另一张订单的回话，都不能扣到本案。
"""

from __future__ import annotations

from .errors import (
    NoSuchCaseError,
    NotServedError,
    ReplyNotApplicableError,
    ScopeMismatchError,
)
from .models import (
    AnonymizationAgreement,
    CaseKey,
    Charge,
    ChargeScope,
    Correction,
    Inquiry,
    NameConsent,
    OrderRef,
    Reply,
    StationId,
)


class IntakeOffice:
    def __init__(self) -> None:
        self._charges: dict[str, list[Charge]] = {}
        self._by_key: dict[CaseKey, list[str]] = {}
        self._inquiries: dict[str, Inquiry] = {}
        self._replies: dict[str, Reply] = {}
        self._corrections: dict[str, Correction] = {}
        self._consents: dict[CaseKey, NameConsent] = {}
        self._anons: dict[CaseKey, AnonymizationAgreement] = {}

    # ---------- 案卷键 ----------
    def require_key(self, key: CaseKey) -> list[Charge]:
        if key not in self._by_key:
            raise NoSuchCaseError(f"接件程序没有该案卷：{key}")
        return [self.get_charge(cid) for cid in self._by_key[key]]

    # ---------- 指控 ----------
    def intake_charge(
        self,
        charge_id: str,
        order: OrderRef,
        station: StationId,
        scope: ChargeScope,
        headline: str = "",
        quoted: bool = False,
    ) -> Charge:
        charge = Charge(
            charge_id=charge_id,
            order=order,
            station=station,
            scope=scope,
            headline=headline,
            quoted=quoted,
        )
        self._charges.setdefault(charge_id, []).append(charge)
        self._by_key.setdefault(charge.key, []).append(charge_id)
        return charge

    def get_charge(self, charge_id: str, version: int | None = None) -> Charge:
        versions = self._charges.get(charge_id)
        if not versions:
            raise NoSuchCaseError(f"未知指控：{charge_id}")
        if version is None:
            return next(c for c in reversed(versions) if c.is_current())
        for charge in versions:
            if charge.scope.version == version:
                return charge
        raise NoSuchCaseError(f"指控 {charge_id} 没有第 {version} 版")

    def all_versions(self, charge_id: str) -> tuple[Charge, ...]:
        return tuple(self._charges.get(charge_id, ()))

    # ---------- 实际送达的质询 ----------
    def serve_inquiry(
        self,
        inquiry_id: str,
        charge_id: str,
        served_at: str,
        reply_deadline: str | None = None,
        version: int | None = None,
    ) -> Inquiry:
        charge = self.get_charge(charge_id, version)
        inquiry = Inquiry(
            inquiry_id=inquiry_id,
            charge_id=charge_id,
            key=charge.key,
            scope=charge.scope,
            served=True,
            served_at=served_at,
            reply_deadline=reply_deadline,
        )
        self._inquiries[inquiry_id] = inquiry
        return inquiry

    def inquiry_for(self, charge_id: str, version: int | None = None) -> Inquiry | None:
        scope = self.get_charge(charge_id, version).scope
        for inquiry in self._inquiries.values():
            if inquiry.charge_id == charge_id and inquiry.scope.matches(scope):
                return inquiry
        return None

    def require_served_inquiry(self, charge_id: str, version: int | None = None) -> Inquiry:
        inquiry = self.inquiry_for(charge_id, version)
        if inquiry is None or not inquiry.served:
            raise NotServedError(f"该站未实际收到此项质询：{charge_id}")
        return inquiry

    # ---------- 服务站签过的答复 ----------
    def receive_reply(self, reply: Reply) -> Reply:
        if not reply.signed:
            raise ReplyNotApplicableError("答复必须由服务站签名")
        # 严格案卷隔离：站名或订单号对不上，就是另一家分站/另一张订单。
        if reply.key not in self._by_key:
            raise ReplyNotApplicableError(
                f"该回话属于 {reply.key}，不得扣到本案案卷"
            )
        inquiry = self._find_inquiry(reply)
        if inquiry is None:
            raise NotServedError(
                f"{reply.station.name} 未收到范围为 {reply.target_scope.claim.value} 的质询"
            )
        if not inquiry.scope.matches(reply.target_scope):
            raise ScopeMismatchError(
                "回话范围与实际送达的质询不一致；换标题或加引号无效"
            )
        self._replies[reply.reply_id] = reply
        return reply

    def _find_inquiry(self, reply: Reply) -> Inquiry | None:
        candidates = [
            q
            for q in self._inquiries.values()
            if q.charge_id in self._by_key.get(reply.key, [])
            and q.key == reply.key
        ]
        exact = [q for q in candidates if q.scope.matches(reply.target_scope)]
        return exact[0] if exact else (candidates[0] if candidates else None)

    def replies_for(self, key: CaseKey) -> tuple[Reply, ...]:
        return tuple(r for r in self._replies.values() if r.key == key)

    def reply(self, reply_id: str) -> Reply:
        return self._replies[reply_id]

    # ---------- 更正文 ----------
    def apply_correction(
        self,
        correction_id: str,
        charge_id: str,
        new_scope: ChargeScope,
        received_at: str,
    ) -> Correction:
        current = self.get_charge(charge_id)
        changes_scope = current.scope.claim != new_scope.claim
        next_version = current.scope.version + 1
        correction = Correction(
            correction_id=correction_id,
            charge_id=charge_id,
            key=current.key,
            old_scope=current.scope,
            new_scope=ChargeScope(claim=new_scope.claim, version=next_version),
            changes_scope=changes_scope,
            received_at=received_at,
        )
        if changes_scope:
            # 改变指控范围：旧版本废止，回应权必须随新质询重新送达才成立。
            current.superseded_by = correction_id
            new_charge = Charge(
                charge_id=charge_id,
                order=current.order,
                station=current.station,
                scope=correction.new_scope,
                headline=current.headline,
                quoted=current.quoted,
                version=correction.new_scope.version,
            )
            self._charges[charge_id].append(new_charge)
        self._corrections[correction_id] = correction
        return correction

    def corrections_for(self, charge_id: str) -> tuple[Correction, ...]:
        return tuple(c for c in self._corrections.values() if c.charge_id == charge_id)

    def all_corrections(self) -> tuple[Correction, ...]:
        return tuple(self._corrections.values())

    def deadline_for(self, reply: Reply) -> str | None:
        for inquiry in self._inquiries.values():
            if inquiry.key == reply.key and inquiry.scope.matches(reply.target_scope):
                return inquiry.reply_deadline
        return None

    def correction(self, correction_id: str) -> Correction:
        return self._corrections[correction_id]

    # ---------- 同意与匿名 ----------
    def record_name_consent(self, key: CaseKey, granted: bool, revoked: bool = False) -> NameConsent:
        consent = NameConsent(key=key, granted=granted, revoked=revoked)
        self._consents[key] = consent
        return consent

    def record_anonymization(self, agreement: AnonymizationAgreement) -> AnonymizationAgreement:
        self._anons[agreement.key] = agreement
        return agreement

    def name_consent(self, key: CaseKey) -> NameConsent | None:
        return self._consents.get(key)

    def anonymization(self, key: CaseKey) -> AnonymizationAgreement | None:
        return self._anons.get(key)
