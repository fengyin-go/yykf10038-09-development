"""突发事件领域服务。

新增「接续办理」：已受理的复燃上报会落在一笔带复燃回执的事件上，
处置班组用本动作把事件恢复到可继续处置状态；接续只追加来历，
此前已签的处置记录、总结与火险结案联均不被改写。
"""
from __future__ import annotations

from typing import Any

from app.services import fire_workflow
from app.services.base import BaseModuleService


class IncidentService(BaseModuleService):
    MODULE = "incident"
    ENTITY = "事件"
    OPERATION_TERM = "确认响应"
    LIST_FIELDS = ["事件类型", "发生地点", "发生时间", "影响程度", "处置措施", "报告人员", "事件状态", "备注说明"]
    REQUIRED_FIELDS = ["事件类型", "发生地点", "发生时间"]
    STATUS_ORDER = ["草稿", "处置中", "已控制", "已总结", "已结案"]
    ACTION_RULES = {
        "确认响应": "处置中",
        "升级处置": "已控制",
        "总结归档": "已总结",
        "接续办理": "处置中",
    }
    NEGATIVE_ACTIONS = []

    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        if action == "接续办理":
            incident, message, _receipt = fire_workflow.continue_incident(
                entry_id,
                operator=str(values.get("operator") or "").strip(),
            )
            if incident is None:
                return None, message
            return incident, message
        return super().run_action(entry_id, action, values)
