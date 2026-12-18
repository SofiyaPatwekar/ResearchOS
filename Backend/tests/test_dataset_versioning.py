import os
import sys
import unittest

import pandas as pd

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from dataset_versioning.comparator import compare_dataset_versions
from dataset_versioning.profiler import format_size, profile_dataset
from dataset_versioning.router import _parse_tags


class TestDatasetProfiler(unittest.TestCase):
    def test_clean_dataframe_scores_high_with_four_dimensions(self):
        df = pd.DataFrame(
            {
                "age": [25, 30, 35, 40, 45, 50, 55, 60],
                "biomarker": [1.1, 1.3, 1.2, 1.5, 1.4, 1.6, 1.5, 1.7],
                "cohort": ["A", "B", "A", "B", "A", "B", "A", "B"],
            }
        )
        profile = profile_dataset(df, file_size_bytes=2048)

        self.assertEqual(profile["rows_count"], 8)
        self.assertEqual(profile["columns_count"], 3)
        self.assertEqual(profile["missing_values_pct"], 0.0)
        self.assertEqual(profile["duplicates_pct"], 0.0)
        self.assertGreaterEqual(profile["quality_score"], 95.0)
        self.assertEqual(len(profile["quality_breakdown"]), 4)
        labels = [d["label"] for d in profile["quality_breakdown"]]
        self.assertEqual(
            labels,
            ["Completeness", "Uniqueness", "Schema Consistency", "Outlier Hygiene"],
        )
        self.assertEqual(len(profile["column_schema"]), 3)
        self.assertEqual(profile["size_str"], format_size(2048))

    def test_missing_duplicates_and_outliers_reduce_quality(self):
        df = pd.DataFrame(
            {
                "val": [10.0, 11.0, 10.5, 12.0, 11.5, 10.0, 11.0, 1000.0, None, 10.0],
                "empty_col": [None] * 10,
            }
        )
        # Duplicate a row
        df = pd.concat([df, df.iloc[[0]]], ignore_index=True)
        profile = profile_dataset(df)

        self.assertGreater(profile["missing_values_pct"], 40.0)
        self.assertGreater(profile["duplicates_pct"], 0.0)
        self.assertLess(profile["quality_score"], 85.0)
        by_label = {d["label"]: d for d in profile["quality_breakdown"]}
        self.assertEqual(by_label["Schema Consistency"]["issues"], 1)
        self.assertGreater(by_label["Outlier Hygiene"]["issues"], 0)


class TestDatasetComparator(unittest.TestCase):
    def test_schema_type_and_pca_drift_calculation(self):
        base_df = pd.DataFrame(
            {
                "f1": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
                "f2": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0],
                "legacy": ["x", "y", "z", "x", "y", "z"],
                "id": [1, 2, 3, 4, 5, 6],
            }
        )
        head_df = pd.DataFrame(
            {
                "f1": [15.0, 18.0, 20.0, 22.0, 25.0, 28.0],
                "f2": [100.0, 120.0, 130.0, 150.0, 160.0, 170.0],
                "new_marker": [0.1, 0.2, 0.3, 0.4, 0.5, 0.6],
                "id": ["1", "2", "3", "4", "5", "6"],
            }
        )
        base_profile = profile_dataset(base_df)
        head_profile = profile_dataset(head_df)

        result = compare_dataset_versions(
            base_version={
                "version": "V1",
                "rows_count": len(base_df),
                "columns_count": len(base_df.columns),
                "column_schema": base_profile["column_schema"],
                "quality_score": base_profile["quality_score"],
                "missing_values_pct": base_profile["missing_values_pct"],
                "duplicates_pct": base_profile["duplicates_pct"],
            },
            head_version={
                "version": "V2",
                "rows_count": len(head_df),
                "columns_count": len(head_df.columns),
                "column_schema": head_profile["column_schema"],
                "quality_score": head_profile["quality_score"],
                "missing_values_pct": head_profile["missing_values_pct"],
                "duplicates_pct": head_profile["duplicates_pct"],
            },
            base_df=base_df,
            head_df=head_df,
        )

        self.assertEqual(result["added_columns"], ["new_marker"])
        self.assertEqual(result["removed_columns"], ["legacy"])
        self.assertEqual(len(result["type_changes"]), 1)
        self.assertEqual(result["type_changes"][0]["column"], "id")
        self.assertTrue(len(result["pca_drift"]) >= 1)
        self.assertEqual(result["drift_metadata"]["status"], "success")
        self.assertIsNotNone(result["drift_metadata"]["reconstruction_mse"])

    def test_no_fake_drift_when_dataframes_unavailable(self):
        result = compare_dataset_versions(
            base_version={"version": "V1", "rows_count": 50, "columns_count": 5},
            head_version={"version": "V2", "rows_count": 60, "columns_count": 6},
        )
        self.assertEqual(result["added_columns"], [])
        self.assertEqual(result["removed_columns"], [])
        self.assertEqual(result["pca_drift"], [])
        self.assertEqual(result["drift_metadata"]["status"], "no_stored_files")


class TestTagParsing(unittest.TestCase):
    def test_parse_tags_formats(self):
        self.assertEqual(_parse_tags(None), [])
        self.assertEqual(_parse_tags("cancer, biomarkers , train"), ["cancer", "biomarkers", "train"])
        self.assertEqual(_parse_tags('["nlp", "v2"]'), ["nlp", "v2"])


if __name__ == "__main__":
    unittest.main()
