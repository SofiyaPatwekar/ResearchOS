import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from core import auth as core_auth
from main import app


class TestTrackingAPI(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        transport = httpx.ASGITransport(app=app)
        self.client = httpx.AsyncClient(transport=transport, base_url="http://testserver")

    async def asyncTearDown(self):
        await self.client.aclose()
        app.dependency_overrides.clear()

    async def test_sdk_token_cannot_mint_or_revoke_tokens(self):
        app.dependency_overrides[core_auth.get_current_user] = lambda: {
            "id": "11111111-1111-1111-1111-111111111111",
            "email": "researcher@lab.org",
            "_token": "fake-token",
            "_auth_type": "sdk_token",
        }
        resp = await self.client.post("/api/settings/sdk-tokens", json={"name": "nested"})
        self.assertEqual(resp.status_code, 403)

    async def test_create_and_revoke_sdk_token_with_user_jwt(self):
        app.dependency_overrides[core_auth.get_current_user] = lambda: {
            "id": "11111111-1111-1111-1111-111111111111",
            "email": "researcher@lab.org",
            "_token": "user-jwt",
            "_auth_type": "jwt",
        }
        with patch("settings.router.db_post", new=AsyncMock(return_value={
            "id": "tok-1",
            "name": "Laptop",
            "token_prefix": "ros_live_abcd123",
            "scopes": ["tracking:write"],
            "expires_at": None,
            "created_at": "2026-01-01T00:00:00Z",
        })), patch("settings.router.log_activity", new=AsyncMock()):
            resp = await self.client.post("/api/settings/sdk-tokens", json={"name": "Laptop"})
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            self.assertTrue(body["token"].startswith("ros_live_"))
            self.assertEqual(body["name"], "Laptop")

        with patch("settings.router.db_patch", new=AsyncMock(return_value={
            "id": "tok-1",
            "token_prefix": "ros_live_abcd123",
        })), patch("settings.router.log_activity", new=AsyncMock()):
            rev = await self.client.delete("/api/settings/sdk-tokens/tok-1")
            self.assertEqual(rev.status_code, 200)
            self.assertEqual(rev.json()["status"], "revoked")

    async def test_sync_tracking_batch_resolves_project_and_logs_metrics(self):
        app.dependency_overrides[core_auth.get_current_user] = lambda: {
            "id": "11111111-1111-1111-1111-111111111111",
            "email": "researcher@lab.org",
            "_token": "user-jwt",
            "_auth_type": "sdk_token",
        }
        created_calls = []

        async def fake_db_get_one(table, token, params=None, **kwargs):
            if table == "projects":
                return {"id": "22222222-2222-2222-2222-222222222222", "name": "Cancer-Study"}
            return None

        async def fake_db_get(table, token, params=None, **kwargs):
            return []

        async def fake_db_post(table, token, data, **kwargs):
            created_calls.append((table, data))
            return {"id": f"{table}-uuid-{len(created_calls)}", **data}

        with patch("tracking_plugin.service.db_get_one", side_effect=fake_db_get_one), \
             patch("tracking_plugin.service.db_get", side_effect=fake_db_get), \
             patch("tracking_plugin.service.db_post", side_effect=fake_db_post), \
             patch("tracking_plugin.service.db_patch", new=AsyncMock(return_value={})), \
             patch("tracking_plugin.service.log_activity", new=AsyncMock()):
            payload = {
                "session_id": "ros-sdk-test01",
                "project_id": "Cancer-Study",
                "consent": {
                    "upload_dataset_file": False,
                    "log_metadata": True,
                    "sync_lineage": True,
                    "log_version_hashes": True,
                },
                "environment": {"python_version": "3.11.0", "accelerator": "CPU"},
                "datasets": [{
                    "name": "biomarkers.csv",
                    "path": "/tmp/biomarkers.csv",
                    "sha256": "abc123def456",
                    "rows_count": 60,
                    "columns_count": 9,
                    "columns": ["age", "outcome"],
                    "size_bytes": 4096,
                }],
                "preprocessing": [{
                    "step_name": "train_test_split",
                    "module": "sklearn.model_selection",
                    "duration_ms": 2.4,
                }],
                "experiments": [{
                    "name": "RF Run",
                    "model_name": "RandomForestClassifier",
                    "framework": "Scikit-Learn",
                    "duration_str": "0.12s",
                    "hyperparams": {"n_estimators": 100},
                    "metrics": {"accuracy": 92.5, "f1": 91.0, "auc": 0.9412},
                    "metrics_history": [{"epoch": 1, "trainAcc": 85.0, "valAcc": 82.0, "trainLoss": 0.4, "valLoss": 0.45}],
                    "roc_curve": [{"fpr": 0.0, "tpr": 0.0}, {"fpr": 1.0, "tpr": 1.0}],
                    "confusion_matrix": [[7, 1], [0, 7]],
                    "confusion_labels": ["Benign", "Malignant"],
                    "dataset_refs": ["abc123def456"],
                }],
            }
            resp = await self.client.post("/api/tracking/sync", json=payload)
            self.assertEqual(resp.status_code, 200)
            res = resp.json()
            self.assertEqual(res["status"], "success")
            self.assertEqual(res["project_id"], "22222222-2222-2222-2222-222222222222")
            self.assertEqual(res["synced_datasets"], 1)
            self.assertEqual(res["synced_experiments"], 1)
            self.assertEqual(res["synced_preprocessing"], 1)

            exp_inserts = [d for t, d in created_calls if t == "experiments"]
            self.assertEqual(len(exp_inserts), 1)
            self.assertEqual(exp_inserts[0]["accuracy"], 92.5)
            self.assertEqual(exp_inserts[0]["f1"], 91.0)
            self.assertEqual(exp_inserts[0]["auc"], 0.9412)
            self.assertEqual(exp_inserts[0]["confusion_matrix"], [[7, 1], [0, 7]])
            self.assertEqual(exp_inserts[0]["confusion_labels"], ["Benign", "Malignant"])
            self.assertEqual(len(exp_inserts[0]["roc_curve"]), 2)

    async def test_upload_dataset_rejects_sha_mismatch(self):
        app.dependency_overrides[core_auth.get_current_user] = lambda: {
            "id": "11111111-1111-1111-1111-111111111111",
            "_token": "user-jwt",
            "_auth_type": "sdk_token",
        }
        resp = await self.client.post(
            "/api/tracking/upload-dataset",
            data={"dataset_name": "bad.csv", "sha256": "000000"},
            files={"file": ("bad.csv", b"a,b\n1,2\n", "text/csv")},
        )
        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
