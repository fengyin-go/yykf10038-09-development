"""防火火险结案工作流：防火监测与突发事件之间的跨模块流转编排。

业务规则（与现场交班制度对应）：
1. 北坡复查班组提交「解除风险回执」后，防火监测才能凭实际核对的回执签发「火险结案联」。
2. 处置班组提交的「复燃回执」按回执号幂等受理：同号重复提交只保留一笔活动处置，
   断线重试不会产生第二起事件，可从原回执续办。
3. 任何已受理的复燃上报都必须落到一笔可继续处置的突发事件上，并保留原解除与处置来历；
   后来一轮复燃不得改写此前已签发的结案联与处置记录。
4. 防火交班以巡查列表为准：只要存在已受理复燃，本班就必须留下待巡查事项，
   不能显示现场已无待巡查事项。

台账（store 中的 ledger，不计入业务模块数）：
- fire_receipts：火险回执，含「解除风险」与「复燃」两类。
- fire_closure_tickets：火险结案联，绑定实际核对过的解除风险回执快照。
"""
from __future__ import annotations

import copy
from datetime import datetime
from typing import Any

from app.store import store

RECEIPT_LEDGER = "fire_receipts"
TICKET_LEDGER = "fire_closure_tickets"

KIND_RELEASE = "解除风险"
KIND_REBURN = "复燃"
RECEIPT_ACCEPTED = "已受理"
TICKET_SIGNED = "已签发"

# 复燃受理后防火监测回到的巡查态，保证交班时仍有留项。
REBURN_PATROL_STATUS = "待巡查"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _next_id(ledger: str) -> int:
    return store.next_id(store.ledger_rows(ledger))


def list_receipts(
    *,
    fire_id: int | None = None,
    kind: str | None = None,
    active: bool | None = None,
) -> list[dict[str, Any]]:
    """查询火险回执，可按防火记录、回执类别、活动标记过滤。"""
    rows = store.ledger_rows(RECEIPT_LEDGER)
    if fire_id is not None:
        rows = [row for row in rows if row.get("fire_id") == fire_id]
    if kind is not None:
        rows = [row for row in rows if row.get("kind") == kind]
    if active is not None:
        rows = [row for row in rows if bool(row.get("active")) == active]
    return rows


def list_tickets(*, fire_id: int | None = None) -> list[dict[str, Any]]:
    """查询已签发的火险结案联。"""
    rows = store.ledger_rows(TICKET_LEDGER)
    if fire_id is not None:
        rows = [row for row in rows if row.get("fire_id") == fire_id]
    return rows


def get_receipt(receipt_id: int) -> dict[str, Any] | None:
    return store.find_ledger(RECEIPT_LEDGER, receipt_id)


def get_ticket(ticket_id: int) -> dict[str, Any] | None:
    return store.find_ledger(TICKET_LEDGER, ticket_id)


def _find_receipt_by_no(receipt_no: str) -> dict[str, Any] | None:
    matches = store.find_in_ledger(RECEIPT_LEDGER, "receipt_no", receipt_no)
    return matches[0] if matches else None


def active_reburns(fire_id: int) -> list[dict[str, Any]]:
    """某防火记录下所有已受理且仍活动的复燃回执。"""
    return list_receipts(fire_id=fire_id, kind=KIND_REBURN, active=True)


def latest_release(fire_id: int) -> dict[str, Any] | None:
    """某防火记录最近一笔解除风险回执（保留每一轮解除的来历，不做覆盖）。"""
    releases = list_receipts(fire_id=fire_id, kind=KIND_RELEASE)
    return releases[-1] if releases else None


def _fire_has_pending_patrol(fire_id: int) -> bool:
    fire = store.find("fire_prevention", fire_id)
    if active_reburns(fire_id):
        return True
    return bool(fire and fire.get("status") not in ("已解除", "已结案"))


def _sync_fire_patrol_flag(fire_id: int) -> None:
    """按活动复燃与当前状态回写防火记录的待办标记，状态字段本身不由本函数改写。"""
    fire = store.find("fire_prevention", fire_id)
    if fire is not None:
        fire["pending"] = _fire_has_pending_patrol(fire_id)


def submit_release(
    fire_id: int,
    *,
    incident_id: int | None = None,
    receipt_no: str | None = None,
    operator: str = "",
) -> tuple[dict[str, Any] | None, str]:
    """受理一笔火险解除风险回执（北坡复查班组提交）。

    同一回执号重复提交时原样返回已受理回执，不重复建账。
    """
    fire = store.find("fire_prevention", fire_id)
    if fire is None:
        return None, f"防火监测记录 {fire_id} 不存在，无法受理解除风险回执"

    receipt_no = (receipt_no or "").strip()
    if receipt_no:
        existing = _find_receipt_by_no(receipt_no)
        if existing is not None:
            return existing, f"解除风险回执「{receipt_no}」已受理，请勿重复提交"

    prior_count = len(list_receipts(fire_id=fire_id))
    receipt = {
        "id": _next_id(RECEIPT_LEDGER),
        "kind": KIND_RELEASE,
        "receipt_no": receipt_no or f"RC-FIRE-{fire_id}-{prior_count + 1:02d}",
        "status": RECEIPT_ACCEPTED,
        "active": True,
        "fire_id": fire_id,
        "incident_id": incident_id,
        "origin_release_id": None,
        "area": fire.get("监测区域", ""),
        "operator": operator or fire.get("监测人员", ""),
        "round": prior_count + 1,
        "duplicate_submissions": 0,
        "received_at": _now(),
    }
    store.ledger_rows(RECEIPT_LEDGER).append(receipt)

    # 新一轮解除意味着上一轮复燃已被平息：此前活动复燃转为已平息（保留回执与来历，
    # 不删除、不改写），同一区域始终只保留当前轮的活动处置。
    superseded = 0
    for prior in active_reburns(fire_id):
        prior["active"] = False
        prior["superseded_by_release_id"] = receipt["id"]
        superseded += 1

    # 解除风险驱动防火监测状态流转；若仍有未平息复燃，待巡查标记会保留。
    fire["status"] = "已解除"
    fire["监测状态"] = "已解除"
    fire["异常处置"] = "已解除风险（待结案核对）"
    _sync_fire_patrol_flag(fire_id)
    message = f"解除风险回执「{receipt['receipt_no']}」已受理，可据此办理火险结案"
    if superseded:
        message += f"；上一轮 {superseded} 笔活动复燃已随本轮解除平息"
    return receipt, message


def submit_reburn(
    fire_id: int,
    *,
    receipt_no: str,
    operator: str = "",
    incident_id: int | None = None,
    origin_release_id: int | None = None,
) -> tuple[dict[str, Any] | None, str, dict[str, Any] | None]:
    """受理一笔复燃上报（处置班组提交，可能在交班时重复到达）。

    幂等：同一复燃回执号只建一笔活动处置；重试返回原回执与原突发事件。
    接续：自动新建或复用一笔「处置中」突发事件承载复燃，并回指原解除回执。
    不可变：不修改任何已签发结案联、不改写原解除回执与历史处置记录。
    返回 (回执, 说明, 关联事件)；失败时回执为 None。
    """
    receipt_no = (receipt_no or "").strip()
    if not receipt_no:
        return None, "复燃上报必须带回执号，断线重试按同号回执去重", None

    existing = _find_receipt_by_no(receipt_no)
    if existing is not None:
        if existing.get("kind") != KIND_REBURN:
            return None, f"回执号「{receipt_no}」已用于解除风险回执，不能重复用于复燃上报", None
        existing["duplicate_submissions"] = int(existing.get("duplicate_submissions", 0)) + 1
        incident = (
            store.find("incident", int(existing["incident_id"]))
            if existing.get("incident_id")
            else None
        )
        return (
            existing,
            f"复燃回执「{receipt_no}」已受理，重复提交已忽略，沿用原活动处置事件",
            incident,
        )

    fire = store.find("fire_prevention", fire_id)
    if fire is None:
        return None, f"防火监测记录 {fire_id} 不存在，无法受理复燃上报", None

    origin = (
        get_receipt(int(origin_release_id))
        if origin_release_id is not None
        else latest_release(fire_id)
    )
    if origin is None or origin.get("kind") != KIND_RELEASE:
        return None, "该区域没有已受理的解除风险回执，复燃上报缺少来历，暂不受理", None

    # 1) 先建复燃回执，回指原解除回执，保留完整来历。
    receipt = {
        "id": _next_id(RECEIPT_LEDGER),
        "kind": KIND_REBURN,
        "receipt_no": receipt_no,
        "status": RECEIPT_ACCEPTED,
        "active": True,
        "fire_id": fire_id,
        "incident_id": None,
        "origin_release_id": origin["id"],
        "origin_release_no": origin.get("receipt_no"),
        "area": fire.get("监测区域", ""),
        "operator": operator or fire.get("监测人员", ""),
        "round": int(origin.get("round", 1)) + 1,
        "duplicate_submissions": 0,
        "received_at": _now(),
    }
    store.ledger_rows(RECEIPT_LEDGER).append(receipt)

    # 2) 复燃必须落到一笔可继续处置的突发事件上。
    incidents = store.rows("incident")
    new_incident = {
        "id": store.next_id(incidents),
        "status": "处置中",
        "pending": True,
        "abnormal": True,
        "事件类型": "森林火情（复燃）",
        "发生地点": fire.get("监测区域", ""),
        "发生时间": _now()[:10],
        "影响程度": "复燃待评估",
        "处置措施": "接续处置：核对复燃回执后重新部署扑救",
        "报告人员": receipt["operator"],
        "事件状态": "复燃处置中",
        "备注说明": (
            f"由复燃回执「{receipt_no}」接续，原解除回执「{origin.get('receipt_no')}」"
            "与此前处置记录保留为来历"
        ),
        "linked_fire_id": fire_id,
        "origin_release_id": origin["id"],
        "reburn_receipt_id": receipt["id"],
        "continuation_of": incident_id,
        "continuation_history": [],
    }
    incidents.append(new_incident)
    receipt["incident_id"] = new_incident["id"]

    # 3) 防火监测重回待巡查；只动当前防火记录，结案联与原解除回执原样保留。
    fire["status"] = REBURN_PATROL_STATUS
    fire["监测状态"] = "复燃待巡查"
    fire["异常处置"] = f"复燃回执「{receipt_no}」已受理，接续处置中"
    fire["abnormal"] = True
    _sync_fire_patrol_flag(fire_id)
    return receipt, f"复燃回执「{receipt_no}」已受理，已生成接续处置事件 {new_incident['id']}", new_incident


def sign_closure(
    fire_id: int,
    *,
    release_id: int,
    operator: str = "",
    incident_id: int | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """处置人员核对解除风险回执后签发火险结案联（结案办理）。

    结案联必须绑定实际核对的那一笔解除风险回执；已签结案联不可改写，
    后续轮次复燃只能另起接续处置，不能回写本结案联。
    """
    fire = store.find("fire_prevention", fire_id)
    if fire is None:
        return None, f"防火监测记录 {fire_id} 不存在，无法办理结案"

    release = get_receipt(release_id)
    if release is None or release.get("kind") != KIND_RELEASE:
        return None, f"回执 {release_id} 不是有效的解除风险回执，不能作为结案依据"
    if int(release.get("fire_id", 0)) != fire_id:
        return None, "解除风险回执与当前防火监测区域不一致，不能签发结案联"
    if release.get("status") != RECEIPT_ACCEPTED:
        return None, "该解除风险回执未处于已受理状态，不能作为结案依据"

    already = [t for t in list_tickets(fire_id=fire_id) if t.get("release_id") == release_id]
    if already:
        return None, f"该解除回执已绑定火险结案联 {already[0]['ticket_no']}，已签记录不得改写"

    # 只要该区域还有任何已受理且未平息的复燃，就不能结案，必须先接续处置并重新解除。
    blocking = active_reburns(fire_id)
    if blocking:
        return None, (
            f"存在已受理复燃回执「{blocking[0]['receipt_no']}」，"
            "须先接续处置并重新解除风险，不能签发火险结案联"
        )

    ticket = {
        "id": _next_id(TICKET_LEDGER),
        "ticket_no": f"HC-FIRE-{fire_id}-{len(list_tickets()) + 1:02d}",
        "status": TICKET_SIGNED,
        "fire_id": fire_id,
        "incident_id": incident_id or release.get("incident_id"),
        "release_id": release_id,
        "release_receipt_no": release.get("receipt_no"),
        "area": release.get("area") or fire.get("监测区域", ""),
        "operator": operator or release.get("operator", ""),
        "signed_at": _now(),
        # 绑定实际核对的回执快照（深拷贝），回执之后变化也不影响已签结案联。
        "receipt_snapshot": copy.deepcopy(release),
    }
    store.ledger_rows(TICKET_LEDGER).append(ticket)

    fire["status"] = "已结案"
    fire["监测状态"] = "火险已结案"
    fire["closure_ticket_id"] = ticket["id"]
    _sync_fire_patrol_flag(fire_id)

    bound_incident_id = ticket.get("incident_id")
    if bound_incident_id:
        incident = store.find("incident", int(bound_incident_id))
        if incident is not None:
            incident["status"] = "已结案"
            incident["pending"] = False
            incident["事件状态"] = "火险已结案"
            incident["closure_ticket_id"] = ticket["id"]
    return ticket, f"火险结案联「{ticket['ticket_no']}」已签发并绑定回执「{ticket['release_receipt_no']}」"


def continue_incident(
    incident_id: int,
    *,
    operator: str = "",
) -> tuple[dict[str, Any] | None, str, dict[str, Any] | None]:
    """突发事件接续办理已受理的复燃上报。

    已总结/已结案的事件被复燃接续时回到「处置中」，但只追加接续记录，
    不删除或改写此前已签的处置内容；返回 (事件, 说明, 复燃回执)。
    """
    incident = store.find("incident", incident_id)
    if incident is None:
        return None, f"突发事件 {incident_id} 不存在或已归档", None

    reburn_id = incident.get("reburn_receipt_id")
    if not reburn_id:
        return None, "该事件没有已受理的复燃回执，不属于接续办理范围", None
    reburn = get_receipt(int(reburn_id))
    if reburn is None or reburn.get("kind") != KIND_REBURN:
        return None, "关联的复燃回执不存在或已失效，无法接续", None

    previous_status = incident.get("status")
    if previous_status == "处置中":
        reburn["active"] = True
        return incident, "事件已在接续处置中，沿用原复燃回执继续办理", reburn

    # 只追加来历，不改写既有处置字段与结案联。
    history = incident.setdefault("continuation_history", [])
    history.append({
        "from_status": previous_status,
        "reburn_receipt_no": reburn.get("receipt_no"),
        "origin_release_no": reburn.get("origin_release_no"),
        "operator": operator or reburn.get("operator", ""),
        "resumed_at": _now(),
    })
    incident["status"] = "处置中"
    incident["pending"] = True
    incident["abnormal"] = True
    incident["事件状态"] = "复燃接续处置中"
    reburn["active"] = True

    fire_id = incident.get("linked_fire_id") or reburn.get("fire_id")
    if fire_id is not None:
        fire = store.find("fire_prevention", int(fire_id))
        if fire is not None:
            fire["status"] = REBURN_PATROL_STATUS
            fire["监测状态"] = "复燃待巡查"
            fire["pending"] = True
    return incident, f"事件已按复燃回执「{reburn.get('receipt_no')}」接续，原处置记录保留", reburn


def shift_handoff() -> dict[str, Any]:
    """防火交班视图：以本班巡查列表说明本轮还需留下哪项巡查。

    不变量：只要存在已受理的活动复燃，就至少有一条待巡查事项，
    视图不会在有复燃时显示现场已无待巡查事项。
    """
    items: list[dict[str, Any]] = []
    for fire in store.rows("fire_prevention"):
        fire_id = int(fire.get("id", 0))
        releases = list_receipts(fire_id=fire_id, kind=KIND_RELEASE)
        reburns = list_receipts(fire_id=fire_id, kind=KIND_REBURN)
        active = active_reburns(fire_id)
        tickets = list_tickets(fire_id=fire_id)
        patrol_required = _fire_has_pending_patrol(fire_id)

        if active:
            handoff_status = "复燃待巡查"
            next_action = "接续处置复燃后重新解除风险"
        elif fire.get("status") == "已结案":
            handoff_status = "本轮已交班"
            next_action = "无"
        elif fire.get("status") == "已解除":
            handoff_status = "待办理结案"
            next_action = "核对解除回执并签发火险结案联"
        else:
            handoff_status = "继续巡查"
            next_action = "完成本班巡查并跟踪火险"

        items.append({
            "fire_id": fire_id,
            "监测区域": fire.get("监测区域"),
            "监测人员": fire.get("监测人员"),
            "fire_status": fire.get("status"),
            "handoff_status": handoff_status,
            "patrol_required": patrol_required,
            "next_action": next_action,
            "release_receipts": [
                {"id": r["id"], "receipt_no": r["receipt_no"], "round": r.get("round")}
                for r in releases
            ],
            "reburn_receipts": [
                {
                    "id": r["id"],
                    "receipt_no": r["receipt_no"],
                    "active": r.get("active"),
                    "duplicate_submissions": r.get("duplicate_submissions", 0),
                    "incident_id": r.get("incident_id"),
                }
                for r in reburns
            ],
            "closure_ticket": (
                {
                    "id": tickets[-1]["id"],
                    "ticket_no": tickets[-1]["ticket_no"],
                    "release_receipt_no": tickets[-1].get("release_receipt_no"),
                }
                if tickets
                else None
            ),
        })

    total_active_reburn = sum(len(active_reburns(int(f.get("id", 0)))) for f in store.rows("fire_prevention"))
    patrol_pending = sum(1 for item in items if item["patrol_required"])
    return {
        "items": items,
        "summary": {
            "patrol_areas": len(items),
            "patrol_pending": patrol_pending,
            "release_receipts": len(list_receipts(kind=KIND_RELEASE)),
            "reburn_receipts": len(list_receipts(kind=KIND_REBURN)),
            "active_reburns": total_active_reburn,
            "closure_tickets": len(list_tickets()),
            # 有活动复燃时该标记必为 False，供交班页与测试共同守住不变量。
            "site_cleared": total_active_reburn == 0 and patrol_pending == 0,
        },
    }
