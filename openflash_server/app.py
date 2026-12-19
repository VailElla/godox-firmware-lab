# -*- coding: utf-8 -*-
"""OpenFlash Update Center — FastAPI 服务（公开更新接口 + 管理员/更新者后台）。"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse

import store

HERE = Path(__file__).resolve().parent
app = FastAPI(title="OpenFlash Update Center", docs_url=None, redoc_url=None, openapi_url=None)

_LOGIN_FAILS: dict[str, list[float]] = {}
_LOCK = threading.Lock()
_COOKIE = "of_session"


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for") or ""
    return (fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "unknown"))


def _cookie_secure(request: Request) -> bool:
    env = os.environ.get("OPENFLASH_COOKIE_SECURE", "auto").lower()
    if env in ("1", "true", "yes"):
        return True
    if env in ("0", "false", "no"):
        return False
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "").split(",")[0].strip()
    return proto == "https"


def _user_from_request(request: Request) -> dict[str, Any] | None:
    token = request.cookies.get(_COOKIE, "")
    if not token:
        return None
    return store.parse_session(token)


def require_user(request: Request) -> dict[str, Any]:
    u = _user_from_request(request)
    if not u:
        raise HTTPException(status_code=401, detail="未登录或会话已过期")
    return u


def require_admin(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user


def _json_body(awaitable) -> dict[str, Any]:
    return {}


@app.on_event("startup")
def _startup() -> None:
    store.ensure_dirs()
    store.init_db()


# --------------------------------------------------------------------------- #
# 公开接口
# --------------------------------------------------------------------------- #
@app.get("/openflash/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "openflash-update", "time": store.now_iso(),
            "content": (store.current_content() or {}).get("version", ""),
            "core": {p: (store.core_manifest_for(p) or {}).get("version", "") for p in store.CORE_PLATFORMS}}


_README_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}


def _readme_payload(force: bool = False) -> dict[str, Any]:
    """最新 README.md：优先取服务器同步仓库的 main，其次回退 GitHub raw。"""
    now = time.time()
    if not force and _README_CACHE["data"] is not None and now - _README_CACHE["ts"] < 300:
        return _README_CACHE["data"]
    markdown = ""
    source = ""
    commit = ""
    repo_dir = store.DATA_ROOT / "sync" / "repo"
    # 优先 GitHub main 最新 raw（即使服务器同步暂时落后，README 也是最新版本）
    try:
        url = f"https://raw.githubusercontent.com/{store.REPO}/{store.BRANCH}/README.md"
        req = urllib.request.Request(url, headers={"User-Agent": "OpenFlashUpdateCenter/1.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            markdown = resp.read().decode("utf-8", "replace")
        source = "github-raw"
    except Exception:
        markdown = ""
    if not markdown:
        readme_path = repo_dir / "README.md"
        if readme_path.is_file():
            try:
                markdown = readme_path.read_text(encoding="utf-8")
                source = "sync-repo"
                try:
                    r = subprocess.run(["git", "-C", str(repo_dir), "rev-parse", "--short=12", "HEAD"],
                                       capture_output=True, text=True, timeout=10)
                    if r.returncode == 0:
                        commit = r.stdout.strip()
                except Exception:
                    pass
            except Exception:
                markdown = ""
    if not markdown:
        data = {"ok": False, "error": "README 读取失败：GitHub raw 与同步仓库均不可用", "fetched_at": store.now_iso()}
        _README_CACHE.update({"ts": now, "data": data})
        return data
    data = {
        "ok": True, "filename": "README.md", "source": source, "commit": commit,
        "fetched_at": store.now_iso(), "size": len(markdown.encode("utf-8")), "markdown": markdown,
    }
    _README_CACHE.update({"ts": now, "data": data})
    return data


@app.get("/openflash/api/v1/readme")
def readme(force: int = 0) -> dict[str, Any]:
    return _readme_payload(bool(force))


@app.get("/openflash/api/v1/manifest")
def public_manifest(platform: str = "windows", core: str = "", channel: str = "stable") -> JSONResponse:
    if platform not in store.CORE_PLATFORMS:
        platform = "windows"
    core = (core or "").strip()
    if not core:
        core = "0.0.0"
    data = store.build_manifest(platform, core, channel or "stable")
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


@app.get("/openflash/api/v1/announcements")
def public_announcements(platform: str = "", core: str = "", channel: str = "stable") -> JSONResponse:
    if platform and platform not in store.CORE_PLATFORMS:
        platform = ""
    rows = store.announcement_rows(published_only=True, platform=platform, channel=channel or "stable", limit=50)
    return JSONResponse({"ok": True, "server_time": store.now_iso(), "announcements": rows},
                        headers={"Cache-Control": "no-store"})


@app.get("/openflash/files/content/{version}/{filename}")
def file_content(version: str, filename: str) -> FileResponse:
    with store.db() as con:
        row = con.execute("SELECT * FROM content_releases WHERE version=?", (version,)).fetchone()
    if not row or row["filename"] != filename:
        raise HTTPException(status_code=404, detail="not found")
    path = store.DATA_ROOT / "content" / "packs" / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="not found")
    return FileResponse(path, media_type="application/zip", filename=filename,
                        headers={"Cache-Control": "public, max-age=300"})


@app.get("/openflash/files/core/{platform}/{filename}")
def file_core(platform: str, filename: str) -> FileResponse:
    if platform not in store.CORE_PLATFORMS or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{2,160}", filename or ""):
        raise HTTPException(status_code=404, detail="not found")
    base = store.DATA_ROOT / "core" / platform
    path = (base / filename).resolve()
    if not str(path).startswith(str(base.resolve()) + os.sep) or not path.is_file():
        raise HTTPException(status_code=404, detail="not found")
    media = "application/json" if filename.endswith(".json") else "application/octet-stream"
    return FileResponse(path, media_type=media, filename=filename,
                        headers={"Cache-Control": "public, max-age=300"})


# --------------------------------------------------------------------------- #
# 认证
# --------------------------------------------------------------------------- #
@app.post("/openflash/api/admin/login")
async def admin_login(request: Request, response: Response) -> JSONResponse:
    ip = _client_ip(request)
    now = time.time()
    recent = [t for t in _LOGIN_FAILS.get(ip, []) if now - t < 300]
    if len(recent) >= 8:
        raise HTTPException(status_code=429, detail="登录失败次数过多，请稍后再试")
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="bad json")
    user = store.authenticate(str(body.get("username") or ""), str(body.get("password") or ""))
    if not user:
        recent.append(now)
        _LOGIN_FAILS[ip] = recent
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    _LOGIN_FAILS.pop(ip, None)
    token = store.make_session(user)
    response = JSONResponse({"ok": True, "user": {"username": user["username"], "role": user["role"], "display_name": user.get("display_name", "")}})
    response.set_cookie(_COOKIE, token, max_age=store.SESSION_HOURS * 3600, httponly=True, samesite="lax",
                        secure=_cookie_secure(request), path="/openflash")
    store.audit(user["username"], user["role"], "auth.login", "")
    return response


@app.post("/openflash/api/admin/logout")
def admin_logout(response: Response) -> JSONResponse:
    response = JSONResponse({"ok": True})
    response.delete_cookie(_COOKIE, path="/openflash")
    return response


@app.get("/openflash/api/admin/me")
def admin_me(user: dict[str, Any] = Depends(require_user)) -> JSONResponse:
    return JSONResponse({"ok": True, "user": user})


# --------------------------------------------------------------------------- #
# 后台概览
# --------------------------------------------------------------------------- #
@app.get("/openflash/api/admin/overview")
def admin_overview(user: dict[str, Any] = Depends(require_user)) -> JSONResponse:
    content = store.list_content()[:20]
    core = store.list_core()
    users = store.list_users() if user.get("role") == "admin" else []
    return JSONResponse({
        "ok": True,
        "user": user,
        "content": content,
        "core": core,
        "announcements": store.announcement_rows(limit=50, include_all=True),
        "sync": store.github_state(),
        "audit": store.audit_rows(60),
        "users": users,
        "limits": {"min_core": store.MIN_CORE, "repo": store.REPO, "branch": store.BRANCH},
    })


# --------------------------------------------------------------------------- #
# 公告
# --------------------------------------------------------------------------- #
@app.post("/openflash/api/admin/announcements")
async def announcement_create(request: Request, user: dict[str, Any] = Depends(require_user)) -> JSONResponse:
    try:
        body = await request.json()
        row = store.create_announcement(body, user["username"], user["role"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse({"ok": True, "announcement": row})


@app.post("/openflash/api/admin/announcements/{aid}")
async def announcement_update(aid: int, request: Request, user: dict[str, Any] = Depends(require_user)) -> JSONResponse:
    try:
        body = await request.json()
        row = store.update_announcement(aid, body, user["username"], user["role"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse({"ok": True, "announcement": row})


@app.delete("/openflash/api/admin/announcements/{aid}")
def announcement_delete(aid: int, user: dict[str, Any] = Depends(require_user)) -> JSONResponse:
    try:
        store.delete_announcement(aid, user["username"], user["role"])
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return JSONResponse({"ok": True})


# --------------------------------------------------------------------------- #
# 内容包
# --------------------------------------------------------------------------- #
def _extract_zip_bytes(data: bytes, dest: Path) -> None:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = zf.namelist()
        if len(names) > 5000:
            raise ValueError("zip has too many entries")
        total = 0
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or ".." in name.split("/"):
                raise ValueError("unsafe zip path")
            total += info.file_size
            if total > 300 * 1024 * 1024:
                raise ValueError("zip too large after extraction")
            target = (dest / name).resolve()
            if not str(target).startswith(str(dest.resolve()) + os.sep):
                raise ValueError("unsafe zip path")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)


def _locate_tree(root: Path) -> Path:
    if (root / "keypatch" / "common.py").is_file():
        return root
    dirs = [p for p in root.iterdir() if p.is_dir()]
    if len(dirs) == 1 and (dirs[0] / "keypatch" / "common.py").is_file():
        return dirs[0]
    for d in dirs:
        if (d / "keypatch" / "common.py").is_file():
            return d
    raise ValueError("zip 中找不到 keypatch/ 源码目录")


@app.post("/openflash/api/admin/content/upload")
async def content_upload(request: Request, version: str = "", notes: str = "", commit: str = "",
                         publish: int = 0, user: dict[str, Any] = Depends(require_user)) -> JSONResponse:
    data = await request.body()
    if not data:
        raise HTTPException(status_code=400, detail="空文件")
    if len(data) > 160 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="内容包过大（>160MB）")
    tmp = Path(tempfile.mkdtemp(prefix="of-upload-", dir=str(store.DATA_ROOT / "tmp")))
    try:
        _extract_zip_bytes(data, tmp)
        tree = _locate_tree(tmp)
        # 如果包内带 openflash-pack.json 且未显式指定版本/备注，则读取
        meta_file = tree / "openflash-pack.json"
        if meta_file.is_file():
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                version = version or str(meta.get("version") or "")
                notes = notes or str(meta.get("notes") or "")
                commit = commit or str(meta.get("commit") or "")
            except Exception:
                pass
        if not version:
            version = time.strftime("%Y.%m.%d", time.gmtime()) + "-" + store.sha256_bytes(data)[:7]
        ok, log = store.validate_keypatch_tree(tree)
        if not ok:
            raise ValueError("内容包校验失败: " + log)
        info = store.build_content_pack(tree, version=version, notes=notes, commit=commit)
        if publish:
            store.publish_content(version, user["username"], user["role"])
        store.audit(user["username"], user["role"], "content.upload", f"{version} ({len(data)} B)")
        return JSONResponse({"ok": True, "pack": info, "published": bool(publish)})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="不是有效的 zip 文件")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@app.post("/openflash/api/admin/content/{version}/publish")
def content_publish(version: str, user: dict[str, Any] = Depends(require_user)) -> JSONResponse:
    try:
        store.publish_content(version, user["username"], user["role"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse({"ok": True, "current": store.current_content()})


@app.post("/openflash/api/admin/content/{version}/rollback")
def content_rollback(version: str, user: dict[str, Any] = Depends(require_admin)) -> JSONResponse:
    try:
        store.rollback_content(version, user["username"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse({"ok": True, "current": store.current_content()})


# --------------------------------------------------------------------------- #
# Core 发布（管理员）
# --------------------------------------------------------------------------- #
@app.post("/openflash/api/admin/core/upload")
async def core_upload(request: Request, platform: str = "", version: str = "", version_code: int = 0,
                      notes: str = "", filename: str = "", user: dict[str, Any] = Depends(require_admin)) -> JSONResponse:
    data = await request.body()
    if not data:
        raise HTTPException(status_code=400, detail="空文件")
    if len(data) > 260 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="文件过大（>260MB）")
    fn = filename or request.headers.get("x-filename", "")
    if not fn:
        ext = ".apk" if platform == "android" else ".exe"
        fn = f"OpenFlashStudio-{version}{ext}" if version else "OpenFlashStudio" + ext
    try:
        res = store.store_core_release(platform, version, data, fn, version_code=int(version_code or 0),
                                       notes=notes, actor=user["username"], role=user["role"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse({"ok": True, **res})


@app.post("/openflash/api/admin/core/{platform}/{version}/rollback")
def core_rollback(platform: str, version: str, user: dict[str, Any] = Depends(require_admin)) -> JSONResponse:
    try:
        manifest = store.publish_core(platform, version, user["username"], user["role"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse({"ok": True, "manifest": manifest})


# --------------------------------------------------------------------------- #
# 更新者账号（管理员）
# --------------------------------------------------------------------------- #
@app.post("/openflash/api/admin/users")
async def user_create(request: Request, user: dict[str, Any] = Depends(require_admin)) -> JSONResponse:
    try:
        body = await request.json()
        row = store.create_updater(body, user["username"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse({"ok": True, "user": row})


@app.post("/openflash/api/admin/users/{uid}")
async def user_update(uid: int, request: Request, user: dict[str, Any] = Depends(require_admin)) -> JSONResponse:
    try:
        body = await request.json()
        row = store.update_updater(uid, body, user["username"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return JSONResponse({"ok": True, "user": row})


@app.delete("/openflash/api/admin/users/{uid}")
def user_delete(uid: int, user: dict[str, Any] = Depends(require_admin)) -> JSONResponse:
    try:
        store.delete_updater(uid, user["username"])
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return JSONResponse({"ok": True})


# --------------------------------------------------------------------------- #
# GitHub 同步
# --------------------------------------------------------------------------- #
@app.get("/openflash/api/admin/sync/status")
def sync_status(user: dict[str, Any] = Depends(require_user)) -> JSONResponse:
    return JSONResponse({"ok": True, "state": store.github_state(), "repo": store.REPO, "branch": store.BRANCH})


@app.post("/openflash/api/admin/sync/run")
def sync_run(user: dict[str, Any] = Depends(require_user)) -> JSONResponse:
    lock = store.DATA_ROOT / "sync" / "sync.lock"
    if lock.exists():
        try:
            if time.time() - lock.stat().st_mtime < 300:
                raise HTTPException(status_code=409, detail="已有同步任务正在运行")
        except OSError:
            pass
    try:
        proc = subprocess.run(
            [sys.executable, str(HERE / "github_sync.py"), "--once"],
            cwd=str(HERE), capture_output=True, text=True, timeout=240,
            env={**os.environ, "OPENFLASH_DATA_ROOT": str(store.DATA_ROOT), "PYTHONUTF8": "1"},
        )
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        result: dict[str, Any]
        try:
            result = json.loads(out.splitlines()[-1]) if out else {}
        except Exception:
            result = {"raw": out[-2000:]}
        store.audit(user["username"], user["role"], "sync.run", f"rc={proc.returncode} {result.get('status', '')}")
        return JSONResponse({"ok": proc.returncode == 0, "returncode": proc.returncode, "result": result,
                             "stdout": out[-4000:], "stderr": err[-2000:]})
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=504, detail="GitHub 同步超时")
    except HTTPException:
        raise


# --------------------------------------------------------------------------- #
# 页面
# --------------------------------------------------------------------------- #
@app.get("/openflash", include_in_schema=False)
@app.get("/openflash/", include_in_schema=False)
def root_redirect() -> RedirectResponse:
    return RedirectResponse(url="/openflash/admin")


@app.get("/openflash/admin", include_in_schema=False)
@app.get("/openflash/admin/", include_in_schema=False)
def admin_page() -> FileResponse:
    p = HERE / "admin.html"
    if not p.is_file():
        raise HTTPException(status_code=404, detail="admin page missing")
    return FileResponse(p, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})
