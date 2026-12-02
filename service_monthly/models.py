"""《服务月报》编审与印务规则的领域模型。

所有案卷均以「订单号 + 服务站名 + 所指时段」为隔离键；换标题、加引号
都不会改变一项主张或一句回话所对应的指控范围。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class ClaimScope(str, Enum):
    """指控的范围，甲与乙是两个不同的主张。"""

    NOT_NOTIFIED_BY_DEADLINE = "未在周三前通知"
    NEVER_NOTIFIED = "从未通知"


class EvidenceKind(str, Enum):
    """服务站答复所凭证据的种类。"""

    BACKDATED_NOTICE = "后补通知单"
    TIMELY_NOTICE_RECORD = "周三前通知记录"
    BARE_DENIAL = "空言否认"
    TIMELINE_ONLY = "只谈时间"


class RunKind(str, Enum):
    """印刷机的两次机会。"""

    MAIN_RUN = "周三夜主印"
    ADD_PRINT = "周四加印一页"


class IssueMode(str, Enum):
    """刊物在收到最后一份回话前选定的发行方式。"""

    SIMULTANEOUS = "同时陈述"
    SPLIT = "分期刊登"


@dataclass(frozen=True)
class OrderRef:
    order_no: str
    period: str

    def __str__(self) -> str:
        return f"{self.order_no}/{self.period}"


@dataclass(frozen=True)
class StationId:
    name: str

    def display(self, anonymous: bool) -> str:
        """有有效匿名约定时，读者端只能看到代称。"""
        return "某服务站" if anonymous else self.name


@dataclass(frozen=True)
class CaseKey:
    """接件程序案卷的严格隔离键：订单、站名、时段三者齐备。"""

    order_no: str
    station_name: str
    period: str

    @classmethod
    def of(cls, order: OrderRef, station: StationId) -> "CaseKey":
        return cls(order.order_no, station.name, order.period)


@dataclass(frozen=True)
class ChargeScope:
    """一项指控的所指范围；比较只看实质，不看标题或引号。"""

    claim: ClaimScope
    version: int = 1

    def matches(self, other: "ChargeScope") -> bool:
        return self.claim == other.claim and self.version == other.version


# 证据能正面反驳哪几种指控。
# 后补通知单只能回应「从未通知」（乙），不足以反驳「周三前未通知」（甲）。
REBUTTAL_TABLE: dict[EvidenceKind, frozenset[ClaimScope]] = {
    EvidenceKind.BACKDATED_NOTICE: frozenset({ClaimScope.NEVER_NOTIFIED}),
    EvidenceKind.TIMELY_NOTICE_RECORD: frozenset(
        {ClaimScope.NOT_NOTIFIED_BY_DEADLINE, ClaimScope.NEVER_NOTIFIED}
    ),
    EvidenceKind.BARE_DENIAL: frozenset(),
    EvidenceKind.TIMELINE_ONLY: frozenset({ClaimScope.NOT_NOTIFIED_BY_DEADLINE}),
}


@dataclass
class Charge:
    """接件程序收下的一项指控，带订单号与所指时段。"""

    charge_id: str
    order: OrderRef
    station: StationId
    scope: ChargeScope
    headline: str = ""
    quoted: bool = False
    version: int = 1
    superseded_by: str | None = None

    @property
    def key(self) -> CaseKey:
        return CaseKey.of(self.order, self.station)

    def is_current(self) -> bool:
        return self.superseded_by is None


@dataclass
class Inquiry:
    """实际送达服务站的质询；回应权只及于实际送达的那一项。"""

    inquiry_id: str
    charge_id: str
    key: CaseKey
    scope: ChargeScope
    served: bool
    served_at: str | None = None
    reply_deadline: str | None = None


@dataclass
class Reply:
    """服务站签过的答复，同样带订单号、站名与所指时段。"""

    reply_id: str
    order: OrderRef
    station: StationId
    target_scope: ChargeScope
    evidence: EvidenceKind
    text: str
    signed: bool
    received_at: str

    @property
    def key(self) -> CaseKey:
        return CaseKey.of(self.order, self.station)

    def rebuts(self, scope: ChargeScope) -> bool:
        return scope.claim in REBUTTAL_TABLE[self.evidence]


@dataclass
class Correction:
    """更正文；改变指控范围的更正文会废止旧版本并产生新质询。"""

    correction_id: str
    charge_id: str
    key: CaseKey
    old_scope: ChargeScope
    new_scope: ChargeScope
    changes_scope: bool
    received_at: str
    printed_run: str | None = None


@dataclass
class NameConsent:
    """刊出投诉指向站名所必需的同意。"""

    key: CaseKey
    granted: bool
    revoked: bool = False

    def active(self) -> bool:
        return self.granted and not self.revoked


@dataclass(frozen=True)
class AnonymizationAgreement:
    """印务处持有的有效匿名约定；有效期间读者端不得见真名。"""

    key: CaseKey
    active: bool = True


@dataclass
class Manuscript:
    """待刊稿件；标题与引号不改变其主张范围。"""

    manuscript_id: str
    charge_id: str
    key: CaseKey
    scope: ChargeScope
    title: str
    uses_quotes: bool
    approved: bool = False


@dataclass
class IssueItem:
    """一期里实际开出的一项版位内容。"""

    item_id: str
    charge_id: str
    key: CaseKey
    scope: ChargeScope
    station_label: str
    kind: str  # 指控 / 回应 / 更正 / 待答标识
    body: str
    run: RunKind
    issue_label: str
    awaiting_reply: bool = False
    uses_reservation: bool = False


@dataclass
class PressRun:
    """一次开机：时刻、剩余版位以及实际印出的条目与更正。"""

    kind: RunKind
    when: str
    slots: int
    items: list[IssueItem] = field(default_factory=list)
    corrections_printed: list[str] = field(default_factory=list)
    reserved_debt_ids: set[str] = field(default_factory=set)

    def free_slots(self) -> int:
        """尚可分配的版位：已预留的答辩格不算空闲普通格。"""
        taken = len(self.items) + len(self.reserved_debt_ids)
        return max(0, self.slots - taken)


@dataclass
class IssueDebt:
    """分期刊登后，刊物欠对方的答辩版位（真实的刊期债）。"""

    debt_id: str
    charge_id: str
    key: CaseKey
    scope: ChargeScope
    issue_label: str
    created_at: str
    reserved_add_print: RunKind
    satisfied: bool = False
    satisfied_by: str | None = None
    canceled_reason: str | None = None


@dataclass(frozen=True)
class ReplyAssessment:
    """一句回话对一项指控的适用性判断。"""

    reply_id: str
    applies: bool
    reason: str
    evidence: EvidenceKind
    rebuts: bool


@dataclass(frozen=True)
class FactSheet:
    """编审处为待刊事实整理的真凭实据清单。"""

    charge_id: str
    key: CaseKey
    scope: ChargeScope
    charge_intaked: bool
    inquiry_served: bool
    applicable_replies: tuple[ReplyAssessment, ...]
    rebutted: bool
    open_explanations: tuple[str, ...]
    name_consent_active: bool
    anonymization_active: bool

    def name_publishable(self) -> bool:
        return self.name_consent_active and not self.anonymization_active
