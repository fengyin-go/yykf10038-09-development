"""火险结案工作流 API。

暴露防火监测与突发事件之间的回执、结案联与交班视图。
前缀 /api/fire-workflow 固定路径，由 routers 汇总保证先于 resource 动态路由注册。
"""
from __future__ import annotations

from fastapi import APIRouter

from app.schemas import ActionResult, WorkflowPayload
from app.services import fire_workflow as wf

router = APIRouter(prefix="/api/fire-workflow", tags=["火险结案工作流"])


@router.get("/handoff")
def get_handoff() -> dict:
    """防火交班视图：本班巡查列表与还需留下的巡查事项。"""
    return {"ok": True, **wf.shift_handoff()}


@router.get("/fire/{fire_id}/receipts")
def get_fire_receipts(fire_id: int) -> dict:
    """某防火区域的全部火险回执（解除风险与复燃）。"""
    return {"ok": True, "fire_id": fire_id, "receipts": wf.list_receipts(fire_id=fire_id)}


@router.get("/fire/{fire_id}/tickets")
def get_fire_tickets(fire_id: int) -> dict:
    """某防火区域已签发的火险结案联。"""
    return {"ok": True, "fire_id": fire_id, "tickets": wf.list_tickets(fire_id=fire_id)}


@router.get("/receipts/{receipt_id}")
def get_receipt(receipt_id: int) -> ActionResult:
    """按 id 查询单笔回执。"""
    receipt = wf.get_receipt(receipt_id)
    if receipt is None:
        return ActionResult(ok=False, message=f"回执 {receipt_id} 不存在")
    return ActionResult(ok=True, message="回执存在", entry=receipt)


@router.get("/tickets/{ticket_id}")
def get_ticket(ticket_id: int) -> ActionResult:
    """按 id 查询单笔火险结案联（含绑定的解除回执快照）。"""
    ticket = wf.get_ticket(ticket_id)
    if ticket is None:
        return ActionResult(ok=False, message=f"火险结案联 {ticket_id} 不存在")
    return ActionResult(ok=True, message="结案联存在", entry=ticket)


@router.post("/fire/{fire_id}/release", response_model=ActionResult)
def submit_release(fire_id: int, payload: WorkflowPayload) -> ActionResult:
    """受理解除风险回执（北坡复查班组提交），同号重复提交幂等。"""
    receipt, message = wf.submit_release(
        fire_id,
        incident_id=payload.incident_id or payload.values.get("incident_id"),
        receipt_no=payload.receipt_no or payload.values.get("receipt_no"),
        operator=payload.operator or payload.values.get("operator") or "",
    )
    return ActionResult(ok=receipt is not None, message=message, entry=receipt)


@router.post("/fire/{fire_id}/reburn", response_model=ActionResult)
def submit_reburn(fire_id: int, payload: WorkflowPayload) -> ActionResult:
    """受理复燃上报（处置班组提交），同号重试只留一笔活动处置并接续事件。"""
    receipt_no = (payload.receipt_no or payload.values.get("receipt_no") or "").strip()
    receipt, message, incident = wf.submit_reburn(
        fire_id,
        receipt_no=receipt_no,
        operator=payload.operator or payload.values.get("operator") or "",
        incident_id=payload.incident_id or payload.values.get("incident_id"),
        origin_release_id=(
            payload.origin_release_id
            or payload.values.get("origin_release_id")
        ),
    )
    result = ActionResult(ok=receipt is not None, message=message, entry=receipt)
    if incident is not None:
        result.entry = {**(receipt or {}), "incident": incident}
    return result


@router.post("/fire/{fire_id}/closure", response_model=ActionResult)
def sign_closure(fire_id: int, payload: WorkflowPayload) -> ActionResult:
    """结案办理：核对解除风险回执后签发火险结案联。"""
    release_id = payload.release_id or payload.values.get("release_id")
    if release_id is None:
        return ActionResult(ok=False, message="结案办理必须提供实际核对的解除风险回执 id")
    ticket, message = wf.sign_closure(
        fire_id,
        release_id=int(release_id),
        operator=payload.operator or payload.values.get("operator") or "",
        incident_id=payload.incident_id or payload.values.get("incident_id"),
    )
    return ActionResult(ok=ticket is not None, message=message, entry=ticket)


@router.post("/incident/{incident_id}/continue", response_model=ActionResult)
def continue_incident(incident_id: int, payload: WorkflowPayload) -> ActionResult:
    """突发事件接续办理已受理的复燃上报，保留原解除与处置来历。"""
    incident, message, receipt = wf.continue_incident(
        incident_id,
        operator=payload.operator or payload.values.get("operator") or "",
    )
    result = ActionResult(ok=incident is not None, message=message, entry=incident)
    if incident is not None and receipt is not None:
        result.entry = {**incident, "reburn_receipt": receipt}
    return result
