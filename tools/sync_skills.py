"""Fast-forward the catalog and install only the public wide-search branch."""

import argparse
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from validate_skill import check

SKILL = "skill/wide-search"
ORIGINS = {
    "https://github.com/YijiaQian/skills.git",
    "https://github.com/jay-quinn/skills.git",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def git(repo, *args):
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        timeout=120,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"},
    )
    require(not proc.returncode, "git " + args[0] + " failed")
    return proc.stdout.decode("utf8").strip()


def manifest(path):
    result = {}
    for f in [path, *path.rglob("*")]:
        require(
            not f.is_symlink()
            and not (
                getattr(f.lstat(), "st_file_attributes", 0)
                & stat.FILE_ATTRIBUTE_REPARSE_POINT
            ),
            "link in skill tree",
        )
        if f.is_file():
            result[f.relative_to(path).as_posix()] = hashlib.sha256(
                f.read_bytes()
            ).hexdigest()
    return result


def clean(repo):
    require(git(repo, "branch", "--show-current") == "main", "switch to main first")
    require(
        not git(repo, "status", "--porcelain", "--untracked-files=all"), "dirty catalog"
    )


def install(repo, target, record):
    clean(repo)
    require(git(repo, "remote", "get-url", "origin") in ORIGINS, "unexpected origin")
    refs = ["refs/heads/" + b + ":refs/remotes/origin/" + b for b in ("main", SKILL)]
    git(repo, "fetch", "--atomic", "--no-tags", "origin", *refs)
    main, skill = [
        git(repo, "rev-parse", "refs/remotes/origin/" + b) for b in ("main", SKILL)
    ]
    record.update(main=main, skill=skill)
    git(repo, "merge-base", "--is-ancestor", "HEAD", main)
    previous = record.get("previous")
    if previous:
        git(repo, "merge-base", "--is-ancestor", previous, skill)
    dest = target / "wide-search"
    require(
        not dest.is_symlink() and (not dest.exists() or dest.is_dir()),
        "unexpected install target",
    )
    target.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".wide-stage-") as tmp:
        stage = Path(tmp) / "wide-search"
        archive = Path(tmp) / "skill.zip"
        git(repo, "archive", "--format=zip", "--output=" + str(archive), skill)
        with zipfile.ZipFile(archive) as z:
            for member in z.infolist():
                name = member.filename
                require(
                    not name.startswith("/")
                    and ".." not in name.split("/")
                    and not set("\\:").intersection(name)
                    and not stat.S_ISLNK(member.external_attr >> 16),
                    "unexpected archive entry",
                )
            z.extractall(stage)
        require(not check(stage), "invalid SKILL.md or links")
        expected = manifest(stage)
        if dest.exists():
            current = manifest(dest)
            require(
                current == expected or record.get("installed") == current,
                "local skill differs; inspect before updating",
            )
        clean(repo)
        git(repo, "merge", "--ff-only", main)
        require(git(repo, "rev-parse", "HEAD") == main, "catalog moved")
        if dest.exists() and current == expected:
            record["installed"] = expected
            return "unchanged"
        backup = None
        if dest.exists():
            require(manifest(dest) == current, "concurrent edit")
            folder = target.parent / "wide-search-backups"
            folder.mkdir(exist_ok=True)
            backup = folder / (
                datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8]
            )
            dest.rename(backup)
            record["backup"] = str(backup)
        try:
            stage.rename(dest)
        except OSError:
            if backup and not dest.exists():
                backup.rename(dest)
            raise
        record["installed"] = expected
        return "updated"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo", type=Path, default=Path(__file__).resolve().parents[1]
    )
    parser.add_argument("--target", type=Path, default=Path.home() / ".codex/skills")
    parser.add_argument(
        "--log",
        type=Path,
        default=Path(os.getenv("LOCALAPPDATA", Path.home() / ".local/state"))
        / "YijiaQian-skills/sync.log",
    )
    a = parser.parse_args()
    target = a.target.resolve()
    state = target.parent / (
        ".wide-search-"
        + hashlib.sha256(str(target).encode()).hexdigest()[:10]
        + ".json"
    )
    a.log.parent.mkdir(parents=True, exist_ok=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    lock = state.with_suffix(".lock")
    record = dict(
        timestamp=datetime.now(timezone.utc).isoformat(),
        run_id=uuid.uuid4().hex,
        status="failed",
    )
    try:
        with lock.open("x"):
            pass
        try:
            if state.exists():
                old = json.loads(state.read_text(encoding="utf8"))
                record.update(previous=old["skill"], installed=old["installed"])
            status = install(a.repo.resolve(), target, record)
            pending = state.with_suffix(".tmp")
            pending.write_text(
                json.dumps({k: record[k] for k in ("skill", "installed")}),
                encoding="utf8",
            )
            pending.replace(state)
            record["status"] = status
        finally:
            lock.unlink(missing_ok=True)
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        zipfile.BadZipFile,
        subprocess.SubprocessError,
    ) as exc:
        record["error"] = str(exc) if type(exc) is ValueError else type(exc).__name__
    record.pop("installed", None)
    line = json.dumps(record)
    print(line)
    with a.log.open("a", encoding="utf8") as out:
        print(line, file=out)
    return int(record["status"] == "failed")


if __name__ == "__main__":
    sys.exit(main())
