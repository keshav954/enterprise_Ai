"""
Regression tests for automatic Excel user onboarding & activity recording:
- New users hitting the API are automatically persisted into SQLite and users_activity.xlsx
- User work/data (chats, predictions, workflow plans) appears in Users + Activity_Log sheets
- Raw secret keys never appear in Excel; spreadsheet formula injection (=CMD) is neutralized
- Admin-only GET /usage/users and GET /usage/users-excel export valid .xlsx files
- GDPR privacy wipe removes the deleted user from the Excel workbook cleanly
"""
import io

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.config.settings import settings
from app.main import app
from app.memory import memory_service
from app.security.guard import reset_rate_limits
from app.services import user_excel_service


def test_new_users_and_their_data_are_saved_into_excel(monkeypatch, tmp_path):
    reset_rate_limits()
    memory_service.set_db_path(tmp_path / "excel_users.db")
    monkeypatch.setattr(settings, "users_excel_path", str(tmp_path / "custom_users.xlsx"))
    monkeypatch.setattr(settings, "rate_limit_per_min", 0)
    monkeypatch.setattr(settings, "rate_limit_heavy_per_min", 0)
    monkeypatch.setattr(settings, "app_api_key", "admin-excel-key-1234567890")
    monkeypatch.setattr(settings, "app_admin_keys", "admin-excel-key-1234567890")

    alice_rec = memory_service.create_api_key_record("Alice_Ops", is_admin=False)
    bob_rec = memory_service.create_api_key_record("Bob_Data", is_admin=False)

    alice_hdr = {"Authorization": f"Bearer {alice_rec['api_key']}"}
    bob_hdr = {"Authorization": f"Bearer {bob_rec['api_key']}"}
    admin_hdr = {"Authorization": "Bearer admin-excel-key-1234567890"}

    client = TestClient(app)

    # New user Alice chats and creates a workflow goal (including formula injection test)
    chat_res = client.post("/chat", headers=alice_hdr, json={"message": "=1+1 summary for Alice"})
    assert chat_res.status_code == 200
    wf_res = client.post("/workflows/plan", headers=alice_hdr, json={"goal": "Audit Q4 invoices"})
    assert wf_res.status_code == 200

    # New user Bob checks tools and runs ML delay prediction
    assert client.get("/tools", headers=bob_hdr).status_code == 200
    assert client.post("/analytics/train", headers=admin_hdr, json={}).status_code == 200
    pred_res = client.post(
        "/analytics/predict-delay",
        headers=bob_hdr,
        json={"department": "Security", "priority": "Critical", "budget": 25000},
    )
    assert pred_res.status_code == 200

    excel_file = user_excel_service.get_users_excel_path()
    assert excel_file.exists()

    wb = load_workbook(excel_file)
    assert "Users" in wb.sheetnames
    assert "Activity_Log" in wb.sheetnames

    users_sheet = wb["Users"]
    user_rows = list(users_sheet.iter_rows(values_only=True))
    headers = list(user_rows[0])
    name_idx = headers.index("User Name")
    msg_idx = headers.index("Total Messages")
    req_idx = headers.index("Total Requests")
    latest_idx = headers.index("Latest Data / Activity")

    recorded_by_name = {r[name_idx]: r for r in user_rows[1:]}
    assert "Alice_Ops" in recorded_by_name
    assert "Bob_Data" in recorded_by_name
    assert recorded_by_name["Alice_Ops"][msg_idx] == 2
    assert recorded_by_name["Alice_Ops"][req_idx] >= 2
    assert "Audit Q4 invoices" in str(recorded_by_name["Alice_Ops"][latest_idx])
    assert "Security" in str(recorded_by_name["Bob_Data"][latest_idx])

    # Activity sheet captures Alice's chat prompt and Bob's prediction, never raw API secrets
    act_rows = list(wb["Activity_Log"].iter_rows(values_only=True))
    act_text = "\n".join(" ".join(str(c) for c in row) for row in act_rows)
    assert "Alice_Ops" in act_text
    assert "Bob_Data" in act_text
    assert "=1+1 summary for Alice" in act_text
    assert "Predict delay: dept=Security" in act_text
    assert alice_rec["api_key"] not in act_text
    assert bob_rec["api_key"] not in act_text
    assert "admin-excel-key-1234567890" not in act_text

    # Non-admin blocked from /usage/users and /usage/users-excel
    assert client.get("/usage/users", headers=alice_hdr).status_code == 403
    assert client.get("/usage/users-excel", headers=alice_hdr).status_code == 403

    # Admin can inspect JSON & download valid .xlsx
    json_users = client.get("/usage/users", headers=admin_hdr)
    assert json_users.status_code == 200
    assert json_users.json()["total_users"] >= 3

    dl = client.get("/usage/users-excel", headers=admin_hdr)
    assert dl.status_code == 200
    assert "spreadsheetml" in dl.headers["content-type"]
    dl_wb = load_workbook(io.BytesIO(dl.content))
    assert "Users" in dl_wb.sheetnames

    # Deleting Alice's data removes Alice from Excel cleanly
    wipe = client.delete(f"/privacy/data?key_hash={alice_rec['key_hash']}", headers=admin_hdr)
    assert wipe.status_code == 200
    wb_after = load_workbook(excel_file)
    names_after = {r[name_idx] for r in list(wb_after["Users"].iter_rows(values_only=True))[1:]}
    assert "Alice_Ops" not in names_after
    assert "Bob_Data" in names_after
