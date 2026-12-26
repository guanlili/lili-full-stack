#!/usr/bin/env python3
"""Backup validation tests; --integration exercises two disposable app_test databases."""

import json
import subprocess
import sys
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from backup_restore import FILES, Deployment, digest, prune, verify

INTEGRATION = "--integration" in sys.argv
if INTEGRATION:
    sys.argv.remove("--integration")


class BackupValidationTests(unittest.TestCase):
    def make_snapshot(self, root: Path) -> Path:
        (root / FILES[0]).write_bytes(b"PGDMP-test")
        (root / "manifest.json").write_text(
            json.dumps(
                {
                    "format": 1,
                    "sha256": {name: digest(root / name) for name in FILES},
                }
            )
        )
        return root

    def test_corruption_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_snapshot(Path(tmp))
            verify(root)
            (root / FILES[0]).write_bytes(b"corrupted")
            with self.assertRaisesRegex(RuntimeError, "Checksum mismatch"):
                verify(root)

    def test_failed_backup_is_removed_and_services_keep_running(self):
        for stage in ("dump", "verify"):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as tmp:
                deployment = Deployment(Path(tmp))
                destination = Path(tmp) / "backups"
                previous = destination / "previous"
                previous.mkdir(parents=True)
                self.make_snapshot(previous)
                calls = []

                def run(*args, **kwargs):
                    calls.append(args)
                    if args[0] == "ps":
                        return subprocess.CompletedProcess(
                            [], 0, stdout="backend\nfrontend\n"
                        )
                    if args[0] == "exec":
                        kwargs["stdout"].write(b"partial dump")
                        if stage == "dump":
                            raise RuntimeError("dump failed")
                    return subprocess.CompletedProcess([], 0)

                with (
                    patch.object(deployment, "run", side_effect=run),
                    patch(
                        "backup_restore.verify",
                        side_effect=RuntimeError("verify failed"),
                    ),
                ):
                    with self.assertRaisesRegex(RuntimeError, f"{stage} failed"):
                        deployment.backup(destination)
                # 在线备份：无论成功与否都不停止、不重启应用服务
                self.assertFalse([c for c in calls if c[0] in ("stop", "start")])
                self.assertEqual(list(destination.iterdir()), [previous])
                verify(previous)

    def test_backup_refused_while_migrations_run(self):
        """prestart（迁移）运行中拒绝备份：并发 DDL 可能让转储失败或不完整。"""
        with tempfile.TemporaryDirectory() as tmp:
            deployment = Deployment(Path(tmp))
            calls = []

            def run(*args, **kwargs):
                calls.append(args)
                if args[0] == "ps":
                    return subprocess.CompletedProcess(
                        [], 0, stdout="db\nprestart\nbackend\n"
                    )
                return subprocess.CompletedProcess([], 0)

            with patch.object(deployment, "run", side_effect=run):
                with self.assertRaisesRegex(RuntimeError, "migrations"):
                    deployment.backup(Path(tmp) / "backups")
            self.assertEqual([c[0] for c in calls], ["ps"])

    def test_nonempty_database_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_snapshot(Path(tmp))
            deployment = Deployment(root)
            with patch.object(
                deployment,
                "run",
                side_effect=[
                    subprocess.CompletedProcess([], 0, stdout=""),
                    subprocess.CompletedProcess([], 0),
                    subprocess.CompletedProcess([], 0, stdout="1\n"),
                ],
            ):
                with self.assertRaisesRegex(RuntimeError, "non-empty database"):
                    deployment.restore(root)


class PruneTests(unittest.TestCase):
    """prune 只删「过期且校验通过」的快照；半成品、损坏的、未过期的都原样保留。"""

    NOW = datetime(2026, 12, 26, 3, 0, tzinfo=timezone.utc)

    def snapshot(self, parent: Path, name: str, age_days: int, *, manifest=True):
        entry = parent / name
        entry.mkdir(parents=True)
        (entry / FILES[0]).write_bytes(b"PGDMP-" + name.encode())
        if manifest:
            (entry / "manifest.json").write_text(
                json.dumps(
                    {
                        "format": 1,
                        "created_at": (self.NOW - timedelta(days=age_days)).isoformat(),
                        "sha256": {n: digest(entry / n) for n in FILES},
                    }
                )
            )
        return entry

    def test_prune_removes_only_expired_verified_snapshots(self):
        with tempfile.TemporaryDirectory() as inside, tempfile.TemporaryDirectory() as outside:
            root = Path(inside) / "backups"
            root.mkdir()
            old = self.snapshot(root, "old", 10)
            recent = self.snapshot(root, "recent", 2)
            half_done = self.snapshot(root, "half-done", 10, manifest=False)
            corrupted = self.snapshot(root, "corrupted", 10)
            (corrupted / FILES[0]).write_bytes(b"tampered after the manifest was written")
            (root / "notes.txt").write_text("not a snapshot")
            # 指向备份目录之外的符号链接：清理不跟随链接，目标原样保留
            target = self.snapshot(Path(outside), "linked-target", 10)
            link = root / "linked"
            link.symlink_to(target)

            self.assertEqual(prune(root, 7, now=self.NOW), [old])

            self.assertFalse(old.exists())
            for kept in (recent, half_done, corrupted, link, root / "notes.txt"):
                self.assertTrue(kept.exists(), kept)
            self.assertTrue(target.exists())

    def test_prune_refuses_when_no_snapshot_is_fresh(self):
        """备份链路坏了很久时全部快照都过期：这时删掉它们等于一份备份都不剩。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            older = self.snapshot(root, "older", 40)
            old = self.snapshot(root, "old", 30)
            with self.assertRaisesRegex(RuntimeError, "refusing to prune"):
                prune(root, 7, now=self.NOW)
            self.assertTrue(older.exists())
            self.assertTrue(old.exists())

    def test_prune_rejects_non_positive_keep_days(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(RuntimeError, "at least 1"):
            prune(Path(tmp), 0)

    def test_prune_dry_run_lists_without_deleting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.snapshot(root, "recent", 1)
            old = self.snapshot(root, "old", 10)
            self.assertEqual(prune(root, 7, now=self.NOW, dry_run=True), [old])
            self.assertTrue(old.exists())

    def test_prune_cli_dry_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = self.snapshot(root, "old", 10)
            self.snapshot(root, "recent", 1)
            script = Path(__file__).resolve().parent / "backup_restore.py"
            result = subprocess.run(
                [sys.executable, str(script), "prune", tmp, "--keep-days", "7", "--dry-run"],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Would remove 1 snapshot(s).", result.stdout)
            self.assertTrue(old.exists())


@unittest.skipUnless(
    INTEGRATION, "Pass --integration to run disposable Docker restore drill"
)
class RestoreIntegrationTests(unittest.TestCase):
    def test_database_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            deployments = []
            try:
                for label in ("source", "target"):
                    project = root / label
                    project.mkdir()
                    project_name = f"backup-test-{uuid.uuid4().hex[:12]}"
                    (project / "compose.yml").write_text(f"""name: {project_name}
services:
  db:
    image: postgres:18
    environment:
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: isolated-test-only
      POSTGRES_DB: app_test
    healthcheck:
      test: [CMD-SHELL, "pg_isready -U postgres -d app_test"]
      interval: 1s
      timeout: 3s
      retries: 30
    volumes:
      - database:/var/lib/postgresql
  backend:
    image: python:3.12-slim
    entrypoint: [python]
    command: ["-c", "import time; time.sleep(3600)"]
  frontend:
    image: python:3.12-slim
    command: [python, -c, "import time; time.sleep(3600)"]
volumes:
  database:
""")
                    deployments.append(Deployment(project))
                source, target = deployments
                source.run("up", "-d", "--wait", "db", "backend", "frontend")
                source.run(
                    "exec",
                    "-T",
                    "db",
                    "psql",
                    "-U",
                    "postgres",
                    "-d",
                    "app_test",
                    "-c",
                    "CREATE TABLE restore_probe (id int primary key, value text); "
                    "INSERT INTO restore_probe VALUES (1, 'restored');",
                )
                snapshot = source.backup(root / "backups")
                # 刚生成的快照未过期，prune 不会动它
                self.assertEqual(prune(root / "backups", keep_days=7), [])
                self.assertTrue(snapshot.exists())
                running = source.run(
                    "ps",
                    "--status",
                    "running",
                    "--services",
                    capture_output=True,
                    text=True,
                ).stdout
                self.assertIn("backend", running)
                self.assertIn("frontend", running)
                target.restore(snapshot)
                restored = target.run(
                    "exec",
                    "-T",
                    "db",
                    "psql",
                    "-U",
                    "postgres",
                    "-d",
                    "app_test",
                    "-Atc",
                    "SELECT value FROM restore_probe",
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(restored.stdout.strip(), "restored")
                with self.assertRaisesRegex(RuntimeError, "non-empty database"):
                    target.restore(snapshot)
            finally:
                for deployment in deployments:
                    deployment.run("down", "--volumes", "--remove-orphans")


if __name__ == "__main__":
    unittest.main()
