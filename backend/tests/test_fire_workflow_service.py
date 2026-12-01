"""火险结案工作流领域服务测试。

覆盖：解除回执受理与幂等、结案联绑定实际回执、复燃同号去重、
复燃必须落到可继续处置的事件、已签记录不可改写、交班不变量。
隔离手段：每个用例新建临时防火记录，结束后连同其回执/结案联/事件一并清理，
不触碰北坡种子场景，也不在用例之间共享可变状态。
"""
from __future__ import annotations

import pytest

from app.services import fire_workflow as wf
from app.store import store


def _next_temp_fire_id() -> int:
    return store.next_id(store.rows("fire_prevention"))


@pytest.fixture
def temp_fire():
    """新建并返回一条临时防火记录，用例结束后清理其全部工作流痕迹。"""
    rows = store.rows("fire_prevention")
    fire_id = store.next_id(rows)
    rows.append({
        "id": fire_id,
        "status": "待巡查",
        "pending": True,
        "abnormal": False,
        "监测区域": f"临时测试火区{fire_id}",
        "监测人员": "测试值班员",
    })
    yield fire_id
    # 清理该临时火区产生的回执、结案联与接续事件。
    incident_ids = {
        r["incident_id"] for r in wf.list_receipts(fire_id=fire_id) if r.get("incident_id")
    }
    store.remove_ledger_where(wf.RECEIPT_LEDGER, fire_id=fire_id)
    store.remove_ledger_where(wf.TICKET_LEDGER, fire_id=fire_id)
    store.rows("incident")[:] = [
        i for i in store.rows("incident") if int(i.get("id", 0)) not in incident_ids
    ]
    store.rows("fire_prevention")[:] = [
        f for f in store.rows("fire_prevention") if int(f.get("id", 0)) != fire_id
    ]


@pytest.fixture
def temp_release(temp_fire):
    """临时火区上的一笔已受理解除回执。"""
    receipt, _ = wf.submit_release(
        temp_fire, receipt_no=f"RC-UT-{temp_fire}", operator="复查员"
    )
    return receipt


class TestReleaseReceipt:
    def test_submit_release_creates_accepted_receipt(self, temp_release):
        assert temp_release["kind"] == wf.KIND_RELEASE
        assert temp_release["status"] == "已受理"
        assert temp_release["active"] is True

    def test_duplicate_release_no_is_idempotent(self, temp_fire):
        no = f"RC-DUP-{temp_fire}"
        first, _ = wf.submit_release(temp_fire, receipt_no=no)
        second, msg = wf.submit_release(temp_fire, receipt_no=no)
        assert first["id"] == second["id"]
        assert "已受理" in msg
        assert len(wf.list_receipts(fire_id=temp_fire)) == 1

    def test_release_unknown_fire_rejected(self):
        receipt, msg = wf.submit_release(999_999, receipt_no="RC-X")
        assert receipt is None
        assert "不存在" in msg

    def test_release_moves_fire_to_resolved(self, temp_fire):
        wf.submit_release(temp_fire, receipt_no=f"RC-MOVE-{temp_fire}")
        assert store.find("fire_prevention", temp_fire)["status"] == "已解除"


class TestClosureTicket:
    def test_closure_must_bind_real_release(self, temp_fire):
        ticket, msg = wf.sign_closure(temp_fire, release_id=999_999)
        assert ticket is None
        assert "解除风险回执" in msg

    def test_closure_binds_actual_receipt_snapshot(self, temp_fire, temp_release):
        ticket, msg = wf.sign_closure(temp_fire, release_id=temp_release["id"])
        assert ticket is not None
        assert ticket["release_id"] == temp_release["id"]
        assert ticket["release_receipt_no"] == temp_release["receipt_no"]
        assert ticket["receipt_snapshot"]["id"] == temp_release["id"]
        assert store.find("fire_prevention", temp_fire)["status"] == "已结案"

    def test_signed_ticket_cannot_be_rewritten(self, temp_fire, temp_release):
        first, _ = wf.sign_closure(temp_fire, release_id=temp_release["id"])
        again, msg = wf.sign_closure(temp_fire, release_id=temp_release["id"])
        assert again is None
        assert "不得改写" in msg
        tickets = wf.list_tickets(fire_id=temp_fire)
        assert len(tickets) == 1 and tickets[0]["id"] == first["id"]
        stored = wf.get_ticket(first["id"])
        assert stored["release_receipt_no"] == temp_release["receipt_no"]
        assert stored["receipt_snapshot"]["id"] == temp_release["id"]

    def test_release_from_other_fire_cannot_close(self, temp_fire):
        other_id = _next_temp_fire_id()
        store.rows("fire_prevention").append({"id": other_id, "status": "待巡查"})
        try:
            other_release, _ = wf.submit_release(other_id, receipt_no=f"RC-OTHER-{other_id}")
            ticket, msg = wf.sign_closure(temp_fire, release_id=other_release["id"])
            assert ticket is None
            assert "不一致" in msg
        finally:
            store.rows("fire_prevention")[:] = [
                f for f in store.rows("fire_prevention") if int(f.get("id", 0)) != other_id
            ]
            store.remove_ledger_where(wf.RECEIPT_LEDGER, fire_id=other_id)

    def test_active_reburn_blocks_closure(self, temp_fire, temp_release):
        wf.submit_reburn(temp_fire, receipt_no=f"RB-BLOCK-{temp_fire}")
        ticket, msg = wf.sign_closure(temp_fire, release_id=temp_release["id"])
        assert ticket is None
        assert "复燃" in msg


class TestReburnContinuation:
    def test_reburn_without_release_rejected(self, temp_fire):
        receipt, msg, incident = wf.submit_reburn(
            temp_fire, receipt_no=f"RB-NOORIGIN-{temp_fire}"
        )
        assert receipt is None
        assert incident is None
        assert "来历" in msg

    def test_same_reburn_no_keeps_single_active_incident(self, temp_fire, temp_release):
        no = f"RB-IDEM-{temp_fire}"
        r1, _, inc1 = wf.submit_reburn(temp_fire, receipt_no=no)
        r2, _, inc2 = wf.submit_reburn(temp_fire, receipt_no=no)
        assert r1["id"] == r2["id"]
        assert inc1["id"] == inc2["id"]
        assert r2["duplicate_submissions"] == 1
        assert len(wf.active_reburns(temp_fire)) == 1

    def test_reburn_creates_continuable_incident_with_provenance(self, temp_fire, temp_release):
        receipt, _, incident = wf.submit_reburn(temp_fire, receipt_no=f"RB-PROV-{temp_fire}")
        assert incident["status"] == "处置中"
        assert incident["pending"] is True
        assert incident["origin_release_id"] == temp_release["id"]
        assert incident["reburn_receipt_id"] == receipt["id"]
        assert temp_release["receipt_no"] in incident["备注说明"]

    def test_reburn_does_not_rewrite_origin_release_or_ticket(self, temp_fire):
        release, _ = wf.submit_release(temp_fire, receipt_no=f"RC-IMM-{temp_fire}")
        ticket, _ = wf.sign_closure(temp_fire, release_id=release["id"])
        wf.submit_reburn(temp_fire, receipt_no=f"RB-IMM-{temp_fire}")
        stored_release = wf.get_receipt(release["id"])
        assert stored_release["kind"] == wf.KIND_RELEASE
        assert stored_release["origin_release_id"] is None
        tickets = wf.list_tickets(fire_id=temp_fire)
        assert len(tickets) == 1 and tickets[0]["id"] == ticket["id"]
        assert wf.get_ticket(ticket["id"])["receipt_snapshot"]["receipt_no"] == release["receipt_no"]

    def test_reburn_returns_fire_to_pending_patrol(self, temp_fire, temp_release):
        wf.sign_closure(temp_fire, release_id=temp_release["id"])
        wf.submit_reburn(temp_fire, receipt_no=f"RB-PATROL-{temp_fire}")
        fire = store.find("fire_prevention", temp_fire)
        assert fire["status"] == "待巡查"
        assert fire["pending"] is True

    def test_reburn_no_cannot_reuse_release_number(self, temp_fire, temp_release):
        receipt, msg, _ = wf.submit_reburn(temp_fire, receipt_no=temp_release["receipt_no"])
        assert receipt is None
        assert "解除风险回执" in msg

    def test_new_release_supersedes_prior_active_reburn(self, temp_fire):
        r1, _ = wf.submit_release(temp_fire, receipt_no=f"RC-S1-{temp_fire}")
        b1, _, inc = wf.submit_reburn(temp_fire, receipt_no=f"RB-S1-{temp_fire}")
        assert wf.active_reburns(temp_fire)  # 复燃处于活动处置
        # 复查班组重新解除，上一轮复燃被平息但回执与来历保留
        r2, msg = wf.submit_release(temp_fire, receipt_no=f"RC-S2-{temp_fire}")
        stored_b1 = wf.get_receipt(b1["id"])
        assert stored_b1["active"] is False
        assert stored_b1["superseded_by_release_id"] == r2["id"]
        assert wf.active_reburns(temp_fire) == []
        assert "平息" in msg
        # 平息后可按新一轮解除回执结案，原复燃事件与回执仍可追溯
        ticket, tmsg = wf.sign_closure(temp_fire, release_id=r2["id"])
        assert ticket is not None and ticket["release_id"] == r2["id"]
        assert wf.get_receipt(b1["id"])["receipt_no"] == b1["receipt_no"]
        assert store.find("incident", inc["id"]) is not None


class TestContinueIncident:
    def test_continue_resumes_without_rewriting_history(self, temp_fire, temp_release):
        _, _, incident = wf.submit_reburn(temp_fire, receipt_no=f"RB-CONT-{temp_fire}")
        incident["status"] = "已总结"
        incident["pending"] = False
        resumed, msg, receipt = wf.continue_incident(incident["id"])
        assert resumed["status"] == "处置中"
        assert resumed["pending"] is True
        assert len(resumed["continuation_history"]) == 1
        assert receipt["kind"] == wf.KIND_REBURN
        assert "接续" in msg

    def test_continue_unknown_incident_rejected(self):
        incident, msg, _ = wf.continue_incident(999_999)
        assert incident is None

    def test_continue_incident_without_reburn_rejected(self):
        # 种子事件 1 没有复燃回执
        incident, msg, _ = wf.continue_incident(1)
        assert incident is None
        assert "复燃回执" in msg


class TestShiftHandoff:
    def test_seed_beipo_keeps_patrol_item(self):
        beipo = next(i for i in wf.shift_handoff()["items"] if i["fire_id"] == 1)
        assert beipo["patrol_required"] is True
        assert beipo["handoff_status"] == "复燃待巡查"
        assert beipo["closure_ticket"]["release_receipt_no"] == "RC-FIRE-1-01"

    def test_site_cleared_false_when_active_reburn_exists(self, temp_fire, temp_release):
        wf.submit_reburn(temp_fire, receipt_no=f"RB-HANDOFF-{temp_fire}")
        handoff = wf.shift_handoff()
        assert handoff["summary"]["active_reburns"] >= 1
        assert handoff["summary"]["site_cleared"] is False
        assert handoff["summary"]["patrol_pending"] >= 1

    def test_handoff_exposes_receipt_and_ticket_provenance(self):
        beipo = next(i for i in wf.shift_handoff()["items"] if i["fire_id"] == 1)
        assert any(r["receipt_no"] == "RC-FIRE-1-01" for r in beipo["release_receipts"])
        assert any(r["receipt_no"] == "RB-FIRE-1-01" for r in beipo["reburn_receipts"])
        assert beipo["closure_ticket"]["ticket_no"] == "HC-FIRE-1-01"
