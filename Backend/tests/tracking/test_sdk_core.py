import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
from sklearn import metrics as sk_metrics
from sklearn import model_selection
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from dataset_versioning.hasher import compute_file_sha256
from tracking_plugin import sdk
from tracking_plugin.sdk import consent as sdk_consent
from tracking_plugin.sdk.buffer import SessionBuffer
from tracking_plugin.sdk.fingerprint import compute_sha256
from tracking_plugin.sdk.instrumentation import unpatch_all


class TestTrackingSDKCore(unittest.TestCase):
    def tearDown(self):
        unpatch_all()
        sdk.buffer.stop_session()

    def test_fingerprint_parity_with_backend_hasher(self):
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tf:
            tf.write(b"a,b\n1,2\n3,4\n")
            temp_path = Path(tf.name)
        try:
            self.assertEqual(compute_sha256(temp_path), compute_file_sha256(temp_path))
            self.assertEqual(compute_sha256(b"hello"), compute_file_sha256(b"hello"))
        finally:
            temp_path.unlink(missing_ok=True)

    def test_buffer_deduplicates_datasets_by_sha256(self):
        buf = SessionBuffer()
        buf.start_session("s1", "proj-1")
        buf.add_dataset_event({"name": "a.csv", "sha256": "abc123", "rows_count": 10})
        buf.add_dataset_event({"name": "a.csv", "sha256": "abc123", "rows_count": 10})
        buf.add_dataset_event({"name": "b.csv", "sha256": "def456", "rows_count": 20})
        self.assertEqual(len(buf.get_summary()["datasets_touched"]), 2)

    def test_tracker_backward_compat_namespace(self):
        self.assertTrue(callable(sdk.tracker.start))
        self.assertTrue(callable(sdk.tracker.stop))
        self.assertTrue(callable(sdk.tracker.sync))
        self.assertIs(sdk.tracker.ConsentConfig, sdk.ConsentConfig)

    def test_instrumentation_captures_pandas_preprocessing_pipeline_and_metrics(self):
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tf:
            df_raw = pd.DataFrame({
                "x1": np.linspace(0, 10, 40),
                "x2": np.linspace(10, 20, 40),
                "y": [0, 1] * 20,
            })
            df_raw.to_csv(tf.name, index=False)
            csv_path = Path(tf.name)

        try:
            orig_read_csv = pd.read_csv
            sdk.start(project_id="Unit-Test-Proj")
            df = pd.read_csv(csv_path)
            X = df[["x1", "x2"]]
            y = df["y"]
            X_tr, X_te, y_tr, y_te = model_selection.train_test_split(X, y, test_size=0.25, random_state=42)

            # Pipeline must only record 1 outer fit event, not inner StandardScaler/LogisticRegression
            pipe = Pipeline([
                ("scaler", StandardScaler()),
                ("clf", LogisticRegression()),
            ])
            pipe.fit(X_tr, y_tr)
            preds = pipe.predict(X_te)
            acc = sk_metrics.accuracy_score(y_te, preds)
            f1 = sk_metrics.f1_score(y_te, preds, zero_division=0)
            sk_metrics.confusion_matrix(y_te, preds, labels=[0, 1])
            probs = pipe.predict_proba(X_te)[:, 1]
            sk_metrics.roc_curve(y_te, probs)
            self.assertGreaterEqual(acc, 0.0)
            self.assertGreaterEqual(f1, 0.0)

            summary = sdk.stop(auto_prompt=False, auto_sync=False)
            # Hooks restored cleanly
            self.assertIs(pd.read_csv, orig_read_csv)

            self.assertEqual(len(summary["datasets_touched"]), 1)
            self.assertEqual(summary["datasets_touched"][0]["name"], csv_path.name)
            self.assertEqual(summary["datasets_touched"][0]["sha256"], compute_file_sha256(csv_path))

            # train_test_split captured once, pipeline inner scaler NOT duplicated
            self.assertEqual(len(summary["preprocessing_steps"]), 1)
            self.assertEqual(summary["preprocessing_steps"][0]["step_name"], "train_test_split")

            # Pipeline captured once with percentage-normalized metrics, confusion matrix & ROC curve
            self.assertEqual(len(summary["experiments_run"]), 1)
            exp = summary["experiments_run"][0]
            self.assertEqual(exp["model_name"], "Pipeline")
            self.assertIn("accuracy", exp["metrics"])
            self.assertIn("f1", exp["metrics"])
            self.assertIn("auc", exp["metrics"])
            self.assertEqual(exp["metrics"]["accuracy"], round(acc * 100.0, 2))
            self.assertEqual(len(exp["confusion_matrix"]), 2)
            self.assertEqual(exp["confusion_labels"], ["0", "1"])
            self.assertGreaterEqual(len(exp["roc_curve"]), 2)
            self.assertTrue(summary["environment"].get("python_version"))
        finally:
            csv_path.unlink(missing_ok=True)

    def test_explicit_experiment_context_and_log_metric(self):
        sdk.start(project_id="Ctx-Proj")
        with sdk.experiment("rf-baseline", framework="Scikit-Learn"):
            X = np.random.randn(30, 3)
            y = np.array([0, 1] * 15)
            clf = RandomForestClassifier(n_estimators=5, random_state=42).fit(X, y)
            sdk.log_epoch(1, accuracy=0.80, val_accuracy=0.78, loss=0.45, val_loss=0.49)
            sdk.log_metric("accuracy", 0.915)
            sdk.log_confusion_matrix([0, 1, 0, 1], [0, 1, 1, 1], labels=["Neg", "Pos"])
            sdk.log_roc_curve([0, 0, 1, 1], [0.1, 0.4, 0.35, 0.9])
            sdk.log_params({"notes": "baseline check"})
            self.assertIsNotNone(clf)
        summary = sdk.stop(auto_prompt=False, auto_sync=False)
        self.assertEqual(len(summary["experiments_run"]), 1)
        exp = summary["experiments_run"][0]
        self.assertEqual(exp["name"], "rf-baseline")
        self.assertEqual(exp["metrics"]["accuracy"], 91.5)
        self.assertIn("auc", exp["metrics"])
        self.assertEqual(exp["confusion_labels"], ["Neg", "Pos"])
        self.assertEqual(exp["metrics_history"][0]["trainAcc"], 80.0)
        self.assertEqual(exp["metrics_history"][0]["valAcc"], 78.0)
        self.assertGreaterEqual(len(exp["roc_curve"]), 2)
        self.assertEqual(exp["hyperparams"]["notes"], "baseline check")

    def test_dynamic_consent_checklist_and_privacy_sanitization(self):
        cfg = sdk.ConsentConfig(upload_dataset_file=True, log_metadata=False, sync_lineage=True, log_version_hashes=False)
        summary = {
            "session_id": "ros-test-1",
            "datasets_touched": [{"name": "d.csv", "rows_count": 5, "columns_count": 2, "sha256": "deadbeef"}],
            "experiments_run": [{"model_name": "RF", "duration_str": "0.1s", "sample_size": 5, "metrics": {"accuracy": 90.0}}],
            "preprocessing_steps": [{"step_name": "StandardScaler", "duration_ms": 1.2}],
        }
        text = sdk_consent.format_session_checklist(summary, cfg)
        self.assertIn("[X] Upload raw dataset files", text)
        self.assertIn("[ ] Log experiment metadata", text)
        self.assertIn("[ ] Log SHA-256 fingerprint hashes", text)

        sanitized = sdk_consent._sanitize_payload(summary, cfg)
        self.assertEqual(sanitized["experiments"], [])
        self.assertEqual(sanitized["preprocessing"], [])
        self.assertEqual(sanitized["datasets"][0]["sha256"], "")

    def test_offline_queue_and_flush(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            q_dir = Path(tmpdir)
            with patch.object(sdk_consent, "_QUEUE_DIR", q_dir):
                summary = {
                    "session_id": "ros-offline-1",
                    "datasets_touched": [],
                    "experiments_run": [],
                    "preprocessing_steps": [],
                }
                with patch("tracking_plugin.sdk.consent.httpx.Client", side_effect=RuntimeError("network down")):
                    res = sdk_consent.sync_batch_to_backend("http://localhost:8000", "ros_live_test", summary)
                self.assertEqual(res["status"], "queued_offline")
                self.assertTrue((q_dir / "ros-offline-1.json").exists())

                mock_resp = MagicMock()
                mock_resp.status_code = 200
                mock_client = MagicMock()
                mock_client.__enter__.return_value.post.return_value = mock_resp
                with patch("tracking_plugin.sdk.consent.httpx.Client", return_value=mock_client):
                    flushed = sdk_consent.flush_pending_batches("http://localhost:8000", "ros_live_test")
                self.assertEqual(flushed["flushed"], 1)
                self.assertEqual(flushed["remaining"], 0)


if __name__ == "__main__":
    unittest.main()
