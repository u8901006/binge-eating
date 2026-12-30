"""Regression tests for the publication workflow; no network or report generation."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/daily-report.yml"
JOBS = yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)["jobs"]


def step(job, name):
    return next(s for s in JOBS[job]["steps"] if s["name"] == name)


def run_step(job, name, directory, **environment):
    return subprocess.run(
        ["bash", "-e", "-c", step(job, name)["run"]],
        cwd=directory,
        env={**os.environ, **environment},
        capture_output=True,
        text=True,
    )


class PublicationTests(unittest.TestCase):
    def test_prepare_uses_build_revision(self):
        self.assertEqual(JOBS["prepare"]["needs"], "build")
        self.assertEqual(JOBS["build"]["outputs"]["report_sha"], "${{ steps.revision.outputs.sha }}")
        self.assertEqual(step("prepare", "Checkout exact report revision")["with"]["ref"],
                         "${{ needs.build.outputs.report_sha }}")
        self.assertIn("git rev-parse HEAD", step("build", "Record committed revision")["run"])
        self.assertEqual(step("prepare", "Verify publication files")["env"]["TARGET_DATE"],
                         "${{ needs.build.outputs.report_date }}")

    def test_archiving_checks_expected_report_and_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            docs = Path(tmp) / "docs"
            docs.mkdir()
            subprocess.run(["git", "init", "-q", tmp], check=True)
            subprocess.run(["git", "-C", tmp, "-c", "user.name=test", "-c",
                            "user.email=test@example.com", "commit", "--allow-empty",
                            "-qm", "fixture"], check=True)
            sha = subprocess.check_output(["git", "-C", tmp, "rev-parse", "HEAD"], text=True).strip()
            def verify(revision=sha):
                return run_step("prepare", "Verify publication files", tmp,
                                REPORT_SHA=revision, TARGET_DATE="2026-12-22").returncode
            (docs / "bed-2026-12-20.html").write_text("old report")
            (docs / "index.html").write_text('<a href="bed-2026-12-20.html">old</a>')
            self.assertNotEqual(verify(), 0)
            (docs / "bed-2026-12-22.html").write_text("new report")
            self.assertNotEqual(verify(), 0)
            (docs / "index.html").write_text('<a href="bed-2026-12-22.html">new</a>')
            self.assertEqual(verify(), 0)
            self.assertNotEqual(verify("old-sha"), 0)

    def test_deploy_only_never_regenerates_or_pushes(self):
        self.assertEqual(JOBS["build"]["if"], "github.ref == 'refs/heads/main'")
        for s in JOBS["build"]["steps"]:
            if s["name"] not in ("Checkout", "Determine date", "Record committed revision"):
                self.assertEqual(s["if"], "inputs.deploy_only != true", s["name"])
        with tempfile.TemporaryDirectory() as tmp:
            out = str(Path(tmp) / "output")
            def date(value):
                return run_step("build", "Determine date", tmp,
                                GITHUB_OUTPUT=out, DEPLOY_ONLY="true", INPUT_DATE=value)
            self.assertNotEqual(date("").returncode, 0)
            self.assertNotEqual(date("2026-02-30").returncode, 0)
            self.assertEqual(date("2026-12-22").returncode, 0)
            self.assertEqual(Path(out).read_text(), "target=2026-12-22\n")

    def test_separate_upload_job_and_attempt_safe_name(self):
        self.assertEqual(JOBS["deploy"]["needs"], "prepare")
        self.assertEqual(step("prepare", "Upload artifact")["with"]["path"], "docs")
        self.assertEqual(step("prepare", "Upload artifact")["with"]["name"],
                         "${{ steps.artifact.outputs.name }}")
        self.assertEqual(JOBS["prepare"]["outputs"]["artifact_name"],
                         "${{ steps.artifact.outputs.name }}")
        self.assertEqual(step("deploy", "Deploy to GitHub Pages")["with"]["artifact_name"],
                         "${{ needs.prepare.outputs.artifact_name }}")
        self.assertFalse(any("upload-" in s.get("uses", "") for s in JOBS["deploy"]["steps"]))
        with tempfile.TemporaryDirectory() as tmp:
            out = str(Path(tmp) / "output")
            for attempt in ("1", "2"):
                result = run_step("prepare", "Name artifact for this upload attempt", tmp,
                                  GITHUB_OUTPUT=out, GITHUB_RUN_ID="123", GITHUB_RUN_ATTEMPT=attempt)
                self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(Path(out).read_text(),
                             "name=github-pages-123-1\nname=github-pages-123-2\n")


if __name__ == "__main__":
    unittest.main()
