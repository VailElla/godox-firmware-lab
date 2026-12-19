# -*- coding: utf-8 -*-
"""服务器定时拉取 GitHub main → 校验 → 构建签名内容包 → 自动发布 + 公告。

用法：python github_sync.py --once
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import store  # noqa: E402

_UA = "OpenFlashUpdateCenter/1.0"
_API = "https://api.github.com"


def _log(msg: str) -> None:
    try:
        store.ensure_dirs()
        with open(store.DATA_ROOT / "logs" / "github_sync.log", "a", encoding="utf-8") as fh:
            fh.write(f"{store.now_iso()} {msg}\n")
    except Exception:
        pass


def _gh_headers() -> dict[str, str]:
    h = {"User-Agent": _UA, "Accept": "application/vnd.github+json"}
    tok = store.github_token()
    if tok:
        h["Authorization"] = "Bearer " + tok
    return h


def _api_json(url: str, timeout: int = 20) -> Any:
    req = urllib.request.Request(url, headers=_gh_headers())
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _latest_commit() -> dict[str, Any]:
    data = _api_json(f"{_API}/repos/{store.REPO}/commits/{urllib.parse.quote(store.BRANCH)}")
    return {
        "sha": str(data.get("sha") or ""),
        "message": str((data.get("commit") or {}).get("message") or ""),
        "date": str((data.get("commit") or {}).get("committer", {}).get("date") or ""),
    }


def _ci_green(sha: str) -> tuple[bool, str]:
    """要求该提交的 GitHub Actions 检查全部成功（或 combined status success）。"""
    try:
        data = _api_json(f"{_API}/repos/{store.REPO}/commits/{sha}/check-runs?per_page=100")
        runs = data.get("check_runs") or []
        if runs:
            bad = [r for r in runs if str(r.get("conclusion") or "") not in ("success", "neutral", "skipped")]
            if bad:
                names = ", ".join(f"{r.get('name')}:{r.get('status')}/{r.get('conclusion')}" for r in bad[:4])
                return False, f"checks not green: {names}"
            return True, f"{len(runs)} check-runs green"
        st = _api_json(f"{_API}/repos/{store.REPO}/commits/{sha}/status")
        state = str(st.get("state") or "")
        if state == "success":
            return True, "combined status success"
        return False, f"no check-runs; combined status={state or 'none'}"
    except urllib.error.HTTPError as exc:
        return False, f"CI check HTTP {exc.code}"
    except Exception as exc:
        return False, f"CI check error: {exc}"


def _git_tree(sha: str) -> Path:
    """优先用 git（比 codeload tarball 在服务器上稳定）：持久浅克隆 + 拉取 main。"""
    repo_dir = store.DATA_ROOT / "sync" / "repo"
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "echo",
        "LC_ALL": "C",
        "GIT_HTTP_LOW_SPEED_LIMIT": "1000",
        "GIT_HTTP_LOW_SPEED_TIME": "30",
    }
    url = f"https://github.com/{store.REPO}.git"

    def _git(args: list[str], timeout: int = 120, attempts: int = 3) -> str:
        last = ""
        for i in range(attempts):
            try:
                r = subprocess.run(["git", "-c", "http.version=HTTP/1.1"] + args,
                                   capture_output=True, text=True, timeout=timeout, env=env)
                if r.returncode == 0:
                    return (r.stdout or "").strip()
                last = (r.stderr or r.stdout or "")[-800:]
            except subprocess.TimeoutExpired:
                last = f"git timeout after {timeout}s"
            except Exception as exc:
                last = str(exc)
            if i + 1 < attempts:
                time.sleep(2.0 * (i + 1))
        raise RuntimeError("git failed: " + last)

    if not (repo_dir / ".git").exists():
        if repo_dir.exists():
            shutil.rmtree(repo_dir, ignore_errors=True)
        repo_dir.parent.mkdir(parents=True, exist_ok=True)
        _git(["clone", "--depth", "1", "--branch", store.BRANCH, url, str(repo_dir)], timeout=180, attempts=3)
    else:
        try:
            _git(["-C", str(repo_dir), "fetch", "--depth", "1", "origin", store.BRANCH], timeout=90, attempts=4)
            _git(["-C", str(repo_dir), "checkout", "-f", "FETCH_HEAD"], timeout=60)
        except Exception:
            # 本地浅克隆损坏或长期网络失败：删除后重新浅克隆一次
            shutil.rmtree(repo_dir, ignore_errors=True)
            repo_dir.parent.mkdir(parents=True, exist_ok=True)
            _git(["clone", "--depth", "1", "--branch", store.BRANCH, url, str(repo_dir)], timeout=180, attempts=3)
    # 确保工作区干净并指向目标提交
    try:
        head = _git(["-C", str(repo_dir), "rev-parse", "HEAD"], timeout=30)
    except Exception:
        head = ""
    if head and head != sha:
        try:
            _git(["-C", str(repo_dir), "fetch", "--depth", "1", "origin", sha], timeout=120)
            _git(["-C", str(repo_dir), "checkout", "-f", "FETCH_HEAD"], timeout=60)
            head = _git(["-C", str(repo_dir), "rev-parse", "HEAD"], timeout=30)
        except Exception:
            pass
    if head and head != sha:
        raise RuntimeError(f"git HEAD {head[:10]} != expected {sha[:10]}")
    _git(["-C", str(repo_dir), "clean", "-fdx", "-e", "keypatch/__pycache__"], timeout=60)
    return repo_dir


def _create_announcement(commit: dict[str, Any], version: str) -> None:
    msg = (commit.get("message") or "").strip()
    first = msg.splitlines()[0][:150] if msg else "(no message)"
    body = (
        f"服务器已自动拉取 GitHub main 并发布固件内容包 **{version}**。\n"
        f"提交：{commit['sha'][:12]}\n"
        f"说明：{first}\n\n"
        "重启 OpenFlashStudio / 手机 App 后自动加载新的设备补丁与规则；"
        "如遇问题可在「更新中心」回滚到上一版本。"
    )
    # 纯文本（客户端按纯文本显示，避免 Markdown 符号）
    body = body.replace("**", "")
    store.create_announcement(
        {"title": f"固件内容自动更新 · {version}", "body": body, "severity": "info",
         "pinned": False, "published": True, "platform": "", "channel": "stable"},
        actor="github-sync", role="system", source="github",
    )


def _previous_auto_release_matches(sha: str, current_version: str) -> bool:
    """A manual selection is valid until the next *new* upstream revision.

    github_last_sha can point at a commit still waiting on CI. Compare with
    the last successfully published automatic release, using its full SHA.
    """
    previous = store.state_get("github_last_version")
    if not previous or previous == current_version:
        return False
    with store.db() as con:
        row = con.execute(
            "SELECT commit_sha FROM content_releases WHERE version=?", (previous,)
        ).fetchone()
    return bool(row and row["commit_sha"] == sha)


def sync_once(force: bool = False) -> dict[str, Any]:
    store.ensure_dirs()
    store.init_db()
    lock_path = store.DATA_ROOT / "sync" / "sync.lock"
    lock_fh = open(lock_path, "w")
    try:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return {"status": "locked", "time": store.now_iso()}
    tmp = Path(tempfile.mkdtemp(prefix="of-sync-", dir=str(store.DATA_ROOT / "tmp")))
    try:
        commit = _latest_commit()
        sha = commit["sha"]
        if not sha:
            raise RuntimeError("cannot resolve main commit")
        cur = store.current_content()
        if not force and cur and cur.get("commit_sha") == sha:
            store.set_github_state(github_last_sha=sha, github_last_sync_at=store.now_iso(),
                                   github_last_result="up_to_date", github_last_error="")
            return {"status": "up_to_date", "sha": sha, "version": cur.get("version"), "time": store.now_iso()}
        if not force and cur and _previous_auto_release_matches(sha, cur["version"]):
            store.set_github_state(github_last_sha=sha, github_last_sync_at=store.now_iso(),
                                   github_last_result="kept_current", github_last_error="")
            return {"status": "kept_current", "sha": sha, "version": cur["version"], "time": store.now_iso()}
        ok, ci_msg = _ci_green(sha)
        if not ok and not force:
            store.set_github_state(github_last_sha=sha, github_last_sync_at=store.now_iso(),
                                   github_last_result="waiting_ci", github_last_error=ci_msg)
            _log(f"skip {sha[:10]}: {ci_msg}")
            return {"status": "waiting_ci", "sha": sha, "reason": ci_msg, "time": store.now_iso()}
        tree = _git_tree(sha)
        v_ok, v_log = store.validate_keypatch_tree(tree)
        if not v_ok:
            raise RuntimeError("validation failed: " + v_log)
        version = time.strftime("%Y.%m.%d", time.gmtime()) + "-" + sha[:7]
        msg = (commit.get("message") or "").strip()
        first = msg.splitlines()[0] if msg else ""
        notes = first + ("\n" + "\n".join(msg.splitlines()[1:]) if "\n" in msg else "")
        info = store.build_content_pack(tree, version=version, notes=notes[:1200], commit=sha)
        store.publish_content(version, "github-sync", "system")
        created_ann = False
        if force or not cur or cur.get("commit_sha") != sha:
            _create_announcement(commit, version)
            created_ann = True
        store.set_github_state(github_last_sha=sha, github_last_sync_at=store.now_iso(),
                               github_last_result="published", github_last_error="",
                               github_last_version=version)
        store.audit("github-sync", "system", "sync.publish", f"{version} ({sha[:10]})")
        _log(f"published {version} from {sha[:10]} ({info['size']} B) ann={created_ann}")
        return {"status": "published", "sha": sha, "version": version, "size": info["size"],
                "announcement": created_ann, "notes": first, "time": store.now_iso()}
    except Exception as exc:
        err = str(exc)[:800]
        store.set_github_state(github_last_sync_at=store.now_iso(), github_last_result="error", github_last_error=err)
        store.audit("github-sync", "system", "sync.error", err)
        _log(f"error: {err}")
        return {"status": "error", "error": err, "time": store.now_iso()}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
            lock_fh.close()
        except Exception:
            pass


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)
    res = sync_once(force=args.force)
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res.get("status") != "error" else 1


if __name__ == "__main__":
    raise SystemExit(main())
