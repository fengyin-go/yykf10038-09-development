"""防火监测领域服务。

除通用状态动作外，承载火险结案工作流的两个入口：
- 解除风险：复查班组提交解除风险回执，防火记录转为已解除，等待结案核对。
- 复燃上报：处置班组按回执号幂等受理复燃，自动接续到一笔可处置的突发事件。
- 结案办理：核对实际解除回执后签发火险结案联，防火记录转为已交班状态。
"""
from __future__ import annotations

from typing import Any

from app.services import fire_workflow
from app.services.base import BaseModuleService


class FirePreventionService(BaseModuleService):
    MODULE = "fire_prevention"
    ENTITY = "监测记录"
    OPERATION_TERM = "确认巡查"
    LIST_FIELDS = ["监测区域", "监测方式", "火险等级", "巡查周期", "监测人员", "异常处置", "监测状态", "备注说明"]
    REQUIRED_FIELDS = ["监测区域", "监测方式", "火险等级"]
    STATUS_ORDER = ["草稿", "待巡查", "已巡查", "已解除", "已结案"]
    ACTION_RULES = {
        "确认巡查": "已巡查",
        "升级响应": "待巡查",
        "解除风险": "已解除",
        "复燃上报": "待巡查",
        "结案办理": "已结案",
    }
    NEGATIVE_ACTIONS = ["升级响应", "复燃上报"]

    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        if action == "解除风险":
            receipt, message = fire_workflow.submit_release(
                entry_id,
                incident_id=_as_int(values.get("incident_id")),
                receipt_no=str(values.get("receipt_no") or "").strip() or None,
                operator=str(values.get("operator") or "").strip(),
            )
            if receipt is None:
                return None, message
            entry = self.get_entry(entry_id)
            entry["receipt_id"] = receipt["id"]
            return entry, message

        if action == "复燃上报":
            receipt, message, incident = fire_workflow.submit_reburn(
                entry_id,
                receipt_no=str(values.get("receipt_no") or "").strip(),
                operator=str(values.get("operator") or "").strip(),
                incident_id=_as_int(values.get("incident_id")),
                origin_release_id=_as_int(values.get("origin_release_id")),
            )
            if receipt is None:
                return None, message
            entry = self.get_entry(entry_id)
            return entry, message

        if action == "结案办理":
            release_id = _as_int(values.get("release_id"))
            if release_id is None:
                return None, "结案办理必须填写实际核对的解除风险回执编号"
            ticket, message = fire_workflow.sign_closure(
                entry_id,
                release_id=release_id,
                operator=str(values.get("operator") or "").strip(),
                incident_id=_as_int(values.get("incident_id")),
            )
            if ticket is None:
                return None, message
            entry = self.get_entry(entry_id)
            return entry, message

        return super().run_action(entry_id, action, values)


def _as_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
