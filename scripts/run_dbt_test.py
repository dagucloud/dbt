import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import run_dbt


class RunDbtTest(unittest.TestCase):
    def test_builds_default_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            project_dir = Path(tmp) / "project"
            project_dir.mkdir()
            params = {
                "projectDir": str(project_dir),
                "requirements": ["dbt-duckdb==1.10.1"],
                "command": "build",
                "target": "prod",
                "select": ["tag:nightly"],
                "vars": {"run_id": "abc"},
                "threads": 2,
            }

            command, target_path, log_path = run_dbt.build_dbt_command(params)

        self.assertEqual(command[:8], [
            "uv",
            "run",
            "--isolated",
            "--python",
            "3.13.9",
            "--with",
            "dbt-duckdb==1.10.1",
            "dbt",
        ])
        self.assertIn("build", command)
        self.assertIn("--project-dir", command)
        self.assertIn(str(project_dir), command)
        self.assertIn("--target", command)
        self.assertIn("prod", command)
        self.assertIn("--select", command)
        self.assertIn("tag:nightly", command)
        self.assertIn("--vars", command)
        self.assertIn('{"run_id":"abc"}', command)
        self.assertIn("--threads", command)
        self.assertIn("2", command)
        self.assertEqual(target_path, "dbt-target")
        self.assertEqual(log_path, "dbt-logs")

    def test_supports_multitoken_commands(self):
        params = {
            "projectDir": "/workspace/project",
            "command": "docs generate",
        }

        command, _, _ = run_dbt.build_dbt_command(params)

        self.assertIn("docs", command)
        self.assertIn("generate", command)

    def test_rejects_unknown_command(self):
        params = {
            "projectDir": "/workspace/project",
            "command": "docs serve",
        }

        with self.assertRaises(run_dbt.InputError):
            run_dbt.build_dbt_command(params)

    def test_reads_dag_params_json(self):
        old = os.environ.get("DAG_PARAMS_JSON")
        os.environ["DAG_PARAMS_JSON"] = json.dumps({"projectDir": "/workspace/project"})
        try:
            self.assertEqual(
                run_dbt.parse_params(),
                {"projectDir": "/workspace/project"},
            )
        finally:
            if old is None:
                os.environ.pop("DAG_PARAMS_JSON", None)
            else:
                os.environ["DAG_PARAMS_JSON"] = old


if __name__ == "__main__":
    unittest.main()
