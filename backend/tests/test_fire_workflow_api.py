"""火险结案工作流 API 集成测试：通过 HTTP 验证两个业务页面的实际入口。"""
from __future__ import annotations

import uuid

from fastapi.testclient import TestClient


def _no() -> str:
    return f"RB-API-{uuid.uuid4().hex[:10]}"


class TestHandoffAPI:
    def test_handoff_lists_beipo_with_patrol_required(self, client: TestClient):
        resp = client.get("/api/fire-workflow/handoff")
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        beipo = next(i for i in body["items"] if i["fire_id"] == 1)
        assert beipo["patrol_required"] is True
        assert beipo["handoff_status"] == "复燃待巡查"
        # 种子里北坡的解除回执与结案联来历都可在交班页核对
        assert beipo["closure_ticket"]["release_receipt_no"] == "RC-FIRE-1-01"

    def test_handoff_invariant_site_not_cleared_with_reburn(self, client: TestClient):
        body = client.get("/api/fire-workflow/handoff").json()
        assert body["summary"]["active_reburns"] >= 1
        assert body["summary"]["site_cleared"] is False


class TestReleaseAndClosureAPI:
    def test_release_then_closure_full_chain(self, client: TestClient):
        no = f"RC-API-{uuid.uuid4().hex[:8]}"
        r = client.post("/api/fire-workflow/fire/2/release", json={"receipt_no": no})
        assert r.json()["ok"] is True
        release_id = r.json()["entry"]["id"]

        r = client.post("/api/fire-workflow/fire/2/closure", json={"release_id": release_id})
        body = r.json()
        assert body["ok"] is True
        assert body["entry"]["release_receipt_no"] == no

    def test_closure_requires_release_id(self, client: TestClient):
        body = client.post("/api/fire-workflow/fire/2/closure", json={}).json()
        assert body["ok"] is False
        assert "回执" in body["message"]

    def test_duplicate_release_is_idempotent(self, client: TestClient):
        no = f"RC-DUP-API-{uuid.uuid4().hex[:8]}"
        first = client.post("/api/fire-workflow/fire/2/release", json={"receipt_no": no}).json()
        second = client.post("/api/fire-workflow/fire/2/release", json={"receipt_no": no}).json()
        assert first["entry"]["id"] == second["entry"]["id"]

    def test_signed_closure_ticket_is_immutable(self, client: TestClient):
        # 北坡 HC-FIRE-1-01 已在种子数据签发，重复签同一解除回执必须拒绝
        body = client.post("/api/fire-workflow/fire/1/closure", json={"release_id": 1}).json()
        assert body["ok"] is False
        assert "不得改写" in body["message"]


class TestReburnAPI:
    def test_reburn_retry_keeps_single_active_incident(self, client: TestClient):
        token = uuid.uuid4().hex[:8]
        client.post("/api/fire-workflow/fire/2/release", json={"receipt_no": f"RC-RB-{token}"})
        no = f"RB-RB-{token}"
        first = client.post("/api/fire-workflow/fire/2/reburn", json={"receipt_no": no}).json()
        second = client.post("/api/fire-workflow/fire/2/reburn", json={"receipt_no": no}).json()
        assert first["ok"] and second["ok"]
        assert first["entry"]["id"] == second["entry"]["id"]
        assert first["entry"]["incident"]["id"] == second["entry"]["incident"]["id"]
        assert second["entry"]["duplicate_submissions"] == 1

    def test_reburn_requires_receipt_no(self, client: TestClient):
        body = client.post("/api/fire-workflow/fire/2/reburn", json={}).json()
        assert body["ok"] is False
        assert "回执号" in body["message"]

    def test_reburn_continuation_incident_keeps_provenance(self, client: TestClient):
        token = uuid.uuid4().hex[:8]
        release = client.post(
            "/api/fire-workflow/fire/2/release", json={"receipt_no": f"RC-PROV-{token}"}
        ).json()["entry"]
        body = client.post(
            "/api/fire-workflow/fire/2/reburn", json={"receipt_no": f"RB-PROV-{token}"}
        ).json()
        incident = body["entry"]["incident"]
        assert incident["status"] == "处置中"
        assert incident["origin_release_id"] == release["id"]
        assert release["receipt_no"] in incident["备注说明"]

    def test_reburn_after_closure_does_not_touch_ticket(self, client: TestClient):
        token = uuid.uuid4().hex[:8]
        release = client.post(
            "/api/fire-workflow/fire/3/release", json={"receipt_no": f"RC-IMM-{token}"}
        ).json()["entry"]
        ticket = client.post(
            "/api/fire-workflow/fire/3/closure", json={"release_id": release["id"]}
        ).json()["entry"]
        client.post("/api/fire-workflow/fire/3/reburn", json={"receipt_no": f"RB-IMM-{token}"})
        tickets = client.get("/api/fire-workflow/fire/3/tickets").json()["tickets"]
        assert len([t for t in tickets if t["id"] == ticket["id"]]) == 1
        stored = client.get(f"/api/fire-workflow/tickets/{ticket['id']}").json()
        assert stored["entry"]["receipt_snapshot"]["receipt_no"] == release["receipt_no"]


class TestResourceActionAPI:
    """前端工作台实际调用的通用资源动作接口也要承载工作流。"""

    def test_fire_actions_via_resource_router(self, client: TestClient):
        token = uuid.uuid4().hex[:8]
        r = client.post(
            "/api/fire_prevention/2/actions",
            json={"action": "解除风险", "values": {"receipt_no": f"RC-RES-{token}"}},
        )
        assert r.json()["ok"] is True
        receipts = client.get("/api/fire-workflow/fire/2/receipts").json()["receipts"]
        release_id = next(x["id"] for x in receipts if x["receipt_no"] == f"RC-RES-{token}")
        r = client.post(
            "/api/fire_prevention/2/actions",
            json={"action": "结案办理", "values": {"release_id": release_id}},
        )
        assert r.json()["ok"] is True

    def test_reburn_via_resource_router(self, client: TestClient):
        r = client.post(
            "/api/fire_prevention/2/actions",
            json={"action": "复燃上报", "values": {"receipt_no": _no()}},
        )
        assert r.json()["ok"] is True

    def test_continue_incident_via_resource_router(self, client: TestClient):
        # 种子事件 5 已带复燃回执，可直接接续办理
        r = client.post("/api/incident/5/actions", json={"action": "接续办理", "values": {}})
        body = r.json()
        assert body["ok"] is True
        assert body["entry"]["status"] == "处置中"

    def test_unknown_action_still_rejected(self, client: TestClient):
        body = client.post(
            "/api/fire_prevention/2/actions", json={"action": "随便操作", "values": {}}
        ).json()
        assert body["ok"] is False
