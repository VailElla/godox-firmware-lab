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


def _download_tarball(sha: str, dest: Path) -> None:
    url = f"https://codeload.github.com/{store.REPO}/tar.gz/{sha}"
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as out:
        shutil.copyfileobj(resp, out, length=1024 * 1024)


def _extract_tar(tgz: Path, dest: Path) -> Path:
    with tarfile.open(tgz, "r:gz") as tf:
        members = tf.getmembers()
        for m in members:
            name = m.name.replace("\\", "/")
            if name.startswith("/") or ".." in name.split("/"):
                raise ValueError("unsafe tar path")
            if m.issym() or m.islnk():
                raise ValueError("links not allowed in source tarball")
        tf.extractall(dest)
    dirs = [p for p in dest.iterdir() if p.is_dir()]
    if len(dirs) != 1:
        raise ValueError("unexpected tarball layout")
    return dirs[0]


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
        ok, ci_msg = _ci_green(sha)
        if not ok and not force:
            store.set_github_state(github_last_sha=sha, github_last_sync_at=store.now_iso(),
                                   github_last_result="waiting_ci", github_last_error=ci_msg)
            _log(f"skip {sha[:10]}: {ci_msg}")
            return {"status": "waiting_ci", "sha": sha, "reason": ci_msg, "time": store.now_iso()}
        tgz = tmp / "main.tar.gz"
        _download_tarball(sha, tgz)
        tree = _extract_tar(tgz, tmp / "src")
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
