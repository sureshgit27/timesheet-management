from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from deployment.ci import check_repository as repo, release_bundle as release

try:
    import yaml
except ImportError:
    yaml = None

ROOT = Path(__file__).resolve().parents[2]
COMMIT = "a" * 40
VERSION = "v1.2.0"
CI_ENV = {
    "GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted",
    "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": "refs/heads/main",
    "GITHUB_SHA": COMMIT, "RELEASE_VERSION": VERSION,
}


class RepositoryTests(unittest.TestCase):
    def test_private_paths(self):
        for path in ("backend/.env", "frontend/.env.local", ".env.docker",
                     ".env.docker.production.mail", "backend/.env.notifications",
                     "x/__pycache__/a.pyc", "frontend/node_modules/x",
                     "frontend/dist/test.js", "data/backup.sql.gz", "mail/recovery.eml",
                     "private/key.pem", "db/snapshot.sqlite"):
            self.assertTrue(repo.sensitive_path(path), path)

    def test_examples_and_source_allowed(self):
        for path in ("backend/.env.example", "frontend/.env.production.template",
                     "backend/.env.recovery.example", "backend/database/phase6_explain.sql",
                     "frontend/src/services/api.js", "deployment/backup/mysql_backup.py"):
            self.assertFalse(repo.sensitive_path(path), path)

    def test_nul_delimited_git_paths(self):
        with patch.object(subprocess, "check_output", return_value=b"backend/.env\0a name.txt\0"):
            self.assertEqual(repo.tracked_paths(ROOT), ["backend/.env", "a name.txt"])

    def test_real_git_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / ".env.docker").write_text("FAKE=CI")
            subprocess.run(["git", "-C", str(root), "add", "-f", ".env.docker"], check=True)
            failures = repo.check(root)
            self.assertIn("Private or generated file tracked: .env.docker", failures)
            self.assertTrue(any("Required file is missing" in item for item in failures))

    def test_ignore_rule_not_in_docker_context(self):
        self.assertIn(".env.docker.production.mail", repo.PRIVATE_IGNORES)


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.archive = self.root / release.ARCHIVE
        self.archive.write_bytes(b"fake image archive for test")
        self.images = {s: {"tag": release.tag(s, COMMIT), "id": "sha256:" + str(i) * 64}
                       for i, s in enumerate(release.SERVICES)}
        self.manifest = {"format": 1, "commit": COMMIT, "release_version": VERSION,
                         "archive": release.ARCHIVE, "images": self.images,
                         "compressed_bytes": self.archive.stat().st_size,
                         "sha256": release.digest(self.archive)}
        self.write_manifest()

    def write_manifest(self):
        (self.root / "manifest.json").write_text(json.dumps(self.manifest))

    def test_manual_main_context(self):
        self.assertEqual(release.release_context(CI_ENV), (COMMIT, VERSION))

    def test_pull_request_refused(self):
        with self.assertRaises(release.DeliveryError):
            release.release_context(dict(CI_ENV, GITHUB_EVENT_NAME="pull_request"))

    def test_non_main_refused(self):
        with self.assertRaises(release.DeliveryError):
            release.release_context(dict(CI_ENV, GITHUB_REF="refs/heads/feature/other"))

    def test_self_hosted_or_local_refused(self):
        for value in ("self-hosted", ""):
            with self.assertRaises(release.DeliveryError):
                release.release_context(dict(CI_ENV, RUNNER_ENVIRONMENT=value))

    def test_bad_version_refused(self):
        for value in ("latest", "v01.2.3", "v1.2; echo bad", "1.2.3"):
            with self.assertRaises(release.DeliveryError):
                release.release_context(dict(CI_ENV, RELEASE_VERSION=value))

    def test_safe_registry_name(self):
        self.assertEqual(release.registry_name("SureshGit27/Timesheet-Management", "api", COMMIT),
                         f"ghcr.io/sureshgit27/timesheet-management/api:sha-{COMMIT}")
        with self.assertRaises(release.DeliveryError):
            release.registry_name("bad repo;cmd", "api", COMMIT)

    def test_bundle_valid(self):
        self.assertEqual(release.verify_manifest(self.root, COMMIT, VERSION), self.manifest)

    def test_corrupted_bundle(self):
        self.archive.write_bytes(b"tampered")
        with self.assertRaises(release.DeliveryError):
            release.verify_manifest(self.root, COMMIT, VERSION)

    def test_wrong_commit(self):
        with self.assertRaises(release.DeliveryError):
            release.verify_manifest(self.root, "b" * 40, VERSION)

    def test_wrong_version(self):
        with self.assertRaises(release.DeliveryError):
            release.verify_manifest(self.root, COMMIT, "v1.3.0")

    def test_missing_image(self):
        self.manifest["images"].pop("worker")
        self.write_manifest()
        with self.assertRaises(release.DeliveryError):
            release.verify_manifest(self.root, COMMIT, VERSION)

    def test_untrusted_tag(self):
        self.manifest["images"]["db"]["tag"] = "mysql:latest"
        self.write_manifest()
        with self.assertRaises(release.DeliveryError):
            release.verify_manifest(self.root, COMMIT, VERSION)

    def test_load_checks_exact_image_ids(self):
        with patch.object(release, "run", return_value="sha256:" + "f" * 64):
            with self.assertRaises(release.DeliveryError):
                release.verify_loaded(self.manifest)

    def test_valid_loaded_images(self):
        with patch.object(release, "run", side_effect=[v["id"] for v in self.images.values()]):
            release.verify_loaded(self.manifest)

    def test_export_uses_container_image_ids_not_container_commit(self):
        replies = []
        for image in self.images.values():
            replies.extend(["b" * 64, image["id"], ""])
        with patch.object(release, "run", side_effect=replies) as command:
            self.assertEqual(release.images_for_running_stack(COMMIT), self.images)
        self.assertTrue(all("commit" not in call.args and "export" not in call.args
                            for call in command.call_args_list))


@unittest.skipIf(yaml is None, "Install PyYAML to test workflow structure")
class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
        cls.cd = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text())
        cls.dependabot = yaml.safe_load((ROOT / ".github/dependabot.yml").read_text())

    def test_ci_triggers_no_privileged_pr_target(self):
        self.assertEqual(set(self.ci["on"]), {"push", "pull_request", "workflow_dispatch", "workflow_call"})
        self.assertEqual(self.ci["permissions"], {"contents": "read"})

    def test_all_actions_are_commit_pinned(self):
        for workflow in (self.ci, self.cd):
            for job in workflow["jobs"].values():
                for step in job.get("steps", []):
                    if "uses" in step:
                        self.assertRegex(step["uses"], r"^actions/[A-Za-z-]+@[a-f0-9]{40}$")
                        if step["uses"].startswith("actions/checkout@"):
                            self.assertIs(step["with"]["persist-credentials"], False)

    def test_only_github_hosted_runner_labels(self):
        for workflow in (self.ci, self.cd):
            for job in workflow["jobs"].values():
                if "runs-on" in job:
                    self.assertEqual(job["runs-on"], "ubuntu-24.04")

    def test_mysql_disposable_service(self):
        job = self.ci["jobs"]["mysql"]
        self.assertEqual(job["env"]["DB_HOST"], "127.0.0.1")
        self.assertEqual(job["env"]["APP_ENV"], "testing")
        self.assertEqual(job["services"]["mysql"]["ports"], ["3306/tcp"])
        self.assertEqual(job["services"]["mysql"]["image"], "mysql:8.4")
        migration_step = next(s for s in job["steps"] if s.get("name") == "Run migrations and validate head")
        self.assertIn("alembic upgrade head", migration_step["run"])
        self.assertEqual(migration_step["env"]["DB_PORT"], "${{ job.services.mysql.ports[3306] }}")

    def test_ci_gate_depends_on_every_job(self):
        self.assertEqual(set(self.ci["jobs"]["gate"]["needs"]), set(self.ci["jobs"]) - {"gate"})
        self.assertEqual(self.ci["jobs"]["gate"]["if"], "always()")

    def test_no_ci_registry_permissions(self):
        self.assertNotIn("packages: write", (ROOT / ".github/workflows/ci.yml").read_text())
        self.assertNotIn("secrets.", (ROOT / ".github/workflows/ci.yml").read_text())

    def test_frontend_locked_install_and_audit(self):
        commands = " ".join(s.get("run", "") for s in self.ci["jobs"]["frontend"]["steps"])
        for command in ("npm ci", "npm run lint", "npm test", "npm run build", "npm audit"):
            self.assertIn(command, commands)

    def test_container_smoke_and_release_gated(self):
        job = self.ci["jobs"]["containers"]
        self.assertEqual(set(job["needs"]), {"backend", "mysql", "frontend"})
        package = next(s for s in job["steps"] if s.get("name") == "Upload release image bundle")
        self.assertEqual(package["if"], "${{ inputs.package_images == true }}")
        self.assertIn("runner.temp", package["with"]["path"])
        smoke = (ROOT / "deployment/ci/smoke.sh").read_text()
        self.assertIn("restore-drill --bundle latest", smoke)
        self.assertIn("RUNNER_ENVIRONMENT", smoke)
        self.assertNotIn("down -v", smoke)

    def test_manual_release_requires_full_ci(self):
        self.assertEqual(set(self.cd["on"]), {"workflow_dispatch"})
        self.assertFalse(self.cd["on"]["workflow_dispatch"]["inputs"]["publish_registry"]["default"])
        self.assertEqual(self.cd["jobs"]["verify"]["uses"], "./.github/workflows/ci.yml")
        self.assertTrue(self.cd["jobs"]["verify"]["with"]["package_images"])
        self.assertEqual(self.cd["jobs"]["publish"]["needs"], ["validate", "verify"])
        self.assertEqual(self.cd["jobs"]["publish"]["environment"], "package-release")

    def test_package_write_only_in_opt_in_publish_job(self):
        publish = self.cd["jobs"]["publish"]
        self.assertEqual(publish["if"], "${{ inputs.publish_registry == true }}")
        self.assertEqual(publish["permissions"], {"contents": "read", "packages": "write"})

    def test_dependency_updates(self):
        self.assertEqual({x["package-ecosystem"] for x in self.dependabot["updates"]},
                         {"github-actions", "pip", "npm", "docker"})


if __name__ == "__main__":
    unittest.main()
