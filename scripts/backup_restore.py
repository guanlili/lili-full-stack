#!/usr/bin/env python3
"""Consistent online database snapshots for the Compose deployment.

备份不停服：pg_dump 的 MVCC 快照保证一致性，应用可以继续读写。
恢复仍要求应用停止且目标库为空（见 restore）。
prune 按保留天数删除过期快照，只删完整且校验通过的（见 prune）。
"""

import argparse
import fcntl
import hashlib
import json
import shutil
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

FILES = ("database.dump",)
MANIFEST = "manifest.json"


def digest(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def verify(snapshot: Path) -> None:
    manifest = json.loads((snapshot / MANIFEST).read_text())
    if manifest.get("format") != 1 or set(manifest.get("sha256", {})) != set(FILES):
        raise RuntimeError("Unsupported or incomplete backup manifest")
    for name in FILES:
        path = snapshot / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(f"Missing or invalid backup file: {name}")
        if digest(path) != manifest["sha256"][name]:
            raise RuntimeError(f"Checksum mismatch: {name}")


def created_at(snapshot: Path) -> datetime:
    manifest = json.loads((snapshot / MANIFEST).read_text())
    created = datetime.fromisoformat(manifest.get("created_at", ""))
    if created.tzinfo is None:
        raise ValueError("manifest created_at has no timezone")
    return created


def prune(
    destination: Path,
    keep_days: int,
    *,
    now: datetime | None = None,
    dry_run: bool = False,
) -> list[Path]:
    """Delete snapshots older than ``keep_days``; return what was (or would be) removed.

    只删「有完整 manifest、时间已过期、且校验和仍然对得上」的快照。没有可用 manifest 的
    目录（备份中途断电的半成品）和校验失败的目录一律保留并打印，由人工确认后删除——自动
    清理不碰任何无法证明自己是完整快照的目录。
    一份未过期的快照都没有时拒绝清理：备份链路坏了很久时，过期快照总比没有强。
    """
    if keep_days < 1:
        raise RuntimeError("keep_days must be at least 1")
    reference = now or datetime.now(timezone.utc)
    cutoff = reference - timedelta(days=keep_days)
    fresh, expired, unverified = 0, [], []
    for entry in sorted(destination.iterdir()):
        if entry.is_symlink() or not entry.is_dir():
            continue
        try:
            if created_at(entry) >= cutoff:
                fresh += 1
                continue
            verify(entry)
        except (OSError, ValueError, RuntimeError) as exc:
            unverified.append((entry, exc))
            continue
        expired.append(entry)
    for entry, exc in unverified:
        print(f"Kept for manual review (not a verified snapshot): {entry} ({exc})")
    if expired and not fresh:
        raise RuntimeError(
            f"No snapshot newer than {keep_days} days; refusing to prune {destination}"
        )
    for entry in expired:
        if dry_run:
            print(f"Would remove expired snapshot: {entry}")
        else:
            shutil.rmtree(entry)
            print(f"Removed expired snapshot: {entry}")
    return expired


class Deployment:
    def __init__(self, project: Path):
        self.project = project
        self.command = ["docker", "compose", "-f", str(project / "compose.yml")]

    def run(self, *args: str, **kwargs):
        return subprocess.run(
            [*self.command, *args], cwd=self.project, check=True, **kwargs
        )

    @contextmanager
    def maintenance(self):
        with (self.project / ".maintenance.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def backup(self, destination: Path) -> Path:
        with self.maintenance():
            return self._backup(destination)

    def _backup(self, destination: Path) -> Path:
        destination.mkdir(parents=True, exist_ok=True, mode=0o700)
        running = self.run(
            "ps", "--status", "running", "--services", capture_output=True, text=True
        ).stdout.splitlines()
        if "prestart" in running:
            raise RuntimeError("Wait for deployment/migrations to finish before backup")
        snapshot = destination / datetime.now(timezone.utc).strftime(
            "%Y%m%dT%H%M%S.%fZ"
        )
        snapshot.mkdir(mode=0o700)
        # 在线备份，不停止应用：pg_dump 走 MVCC 快照，应用同时读写不影响转储一致性。
        # 只有迁移期间的并发 DDL 可能让转储失败，上面已拒绝 prestart 运行中的备份
        try:
            with (snapshot / FILES[0]).open("xb") as target:
                self.run(
                    "exec",
                    "-T",
                    "db",
                    "sh",
                    "-c",
                    'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc',
                    stdout=target,
                )
            manifest = {
                "format": 1,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "sha256": {name: digest(snapshot / name) for name in FILES},
            }
            for name in FILES:
                (snapshot / name).chmod(0o600)
            (snapshot / MANIFEST).write_text(json.dumps(manifest, indent=2))
            (snapshot / MANIFEST).chmod(0o600)
            verify(snapshot)
        except BaseException:
            # This directory was created exclusively by this run. Keep prior snapshots.
            shutil.rmtree(snapshot)
            raise
        return snapshot

    def restore(self, snapshot: Path) -> None:
        with self.maintenance():
            self._restore(snapshot)

    def _restore(self, snapshot: Path) -> None:
        verify(snapshot)
        running = self.run(
            "ps", "--status", "running", "--services", capture_output=True, text=True
        ).stdout.splitlines()
        if any(name in running for name in ("backend", "frontend", "prestart")):
            raise RuntimeError("Stop frontend, backend and prestart before restoring")
        self.run("up", "-d", "--wait", "db")
        # --wait 只等 healthcheck 通过，psql 仍可能撞上启动窗口（CI 偶发 exit 2 竞态）：
        # 计数放进容器内重试循环，30 秒内拿到结果，全部失败才报错
        result = self.run(
            "exec",
            "-T",
            "db",
            "sh",
            "-c",
            'sql="SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace '
            "WHERE n.nspname NOT IN ('pg_catalog','information_schema') "
            "AND n.nspname NOT LIKE 'pg_toast%' AND c.relkind IN ('r','p','v','m','S','f')\"; "
            'for i in $(seq 1 30); do '
            'count=$(exec psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "$sql" 2>/dev/null) '
            "&& break; sleep 1; done; "
            '[ -n "$count" ] || exit 1; echo "$count"',
            capture_output=True,
            text=True,
        )
        if result.stdout.strip() != "0":
            raise RuntimeError("Refusing to restore into a non-empty database")
        # Validate the dump header before writing the target store.
        with (snapshot / FILES[0]).open("rb") as source:
            self.run(
                "exec",
                "-T",
                "db",
                "pg_restore",
                "--list",
                stdin=source,
                stdout=subprocess.DEVNULL,
            )
        with (snapshot / FILES[0]).open("rb") as source:
            self.run(
                "exec",
                "-T",
                "db",
                "sh",
                "-c",
                'exec pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" '
                "--no-owner --no-acl --exit-on-error --single-transaction",
                stdin=source,
            )
        print("Restored database. Start the application and verify readiness.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("backup", "verify", "restore", "prune"))
    parser.add_argument(
        "path", type=Path, help="Backup directory (backup/prune) or snapshot to verify/restore"
    )
    parser.add_argument(
        "--keep-days",
        type=int,
        default=7,
        help="prune: remove snapshots older than this many days (default 7, minimum 1)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="prune: only list what would be removed",
    )
    parser.add_argument(
        "--project-dir", type=Path, default=Path(__file__).resolve().parent.parent
    )
    parser.add_argument(
        "--confirm-restore",
        action="store_true",
        help="Explicitly authorize writing to the empty target",
    )
    args = parser.parse_args()
    path = args.path.resolve()
    deployment = Deployment(args.project_dir.resolve())
    if args.action == "backup":
        print(deployment.backup(path))
    elif args.action == "verify":
        verify(path)
        print("Backup checksums verified.")
    elif args.action == "prune":
        removed = prune(path, args.keep_days, dry_run=args.dry_run)
        print(f"{'Would remove' if args.dry_run else 'Removed'} {len(removed)} snapshot(s).")
    elif not args.confirm_restore:
        parser.error("Restore requires --confirm-restore and an empty target database")
    else:
        deployment.restore(path)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"Backup/restore failed: {exc}", file=sys.stderr)
        sys.exit(1)
