"""本刊物规则触发的全部例外。"""


class ServiceReportError(Exception):
    """规则域内的通用错误。"""


class NoSuchCaseError(ServiceReportError):
    """订单号 + 服务站名无法在接件程序中对上案卷。"""


class NotServedError(ServiceReportError):
    """该站从未实际收到这项质询，回应权尚未成立。"""


class ScopeMismatchError(ServiceReportError):
    """回话对不上实际送达的那一项指控。"""


class ConsentRequiredError(ServiceReportError):
    """刊出投诉指向的站名缺少必要同意。"""


class AnonymizationActiveError(ServiceReportError):
    """有效匿名约定仍在，不得向读者揭出当事人名称。"""


class ManuscriptNotApprovedError(ServiceReportError):
    """稿件尚未经编审处核准。"""


class ReplyNotApplicableError(ServiceReportError):
    """另一家分站或另一个订单的回话不得扣到本案。"""


class SplitPermissionRequiredError(ServiceReportError):
    """分期刊登必须取得双方明示许可。"""


class SlotUnavailableError(ServiceReportError):
    """该次印刷没有可用版位。"""


class NoReservedSlotError(ServiceReportError):
    """加印页未真正预留，不能以没有地方为借口。"""


class DebtAlreadySatisfiedError(ServiceReportError):
    """该刊期债已经清偿，不能重复入账。"""
