# -*- coding: utf-8 -*-
"""OpenFlash Update Center — 存储、签名、内容包构建与发布核心逻辑（服务端）。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

DATA_ROOT = Path(os.environ.get("OPENFLASH_DATA_ROOT", "/opt/zero-studio/shared/openflash")).resolve()
ENV_FILE = Path(os.environ.get("OPENFLASH_ENV_FILE", "/opt/zero-studio/.env"))
PUBLIC_BASE = os.environ.get("OPENFLASH_PUBLIC_BASE", "https://studio.zero-ai.cloud/openflash").rstrip("/")
REPO = os.environ.get("OPENFLASH_GITHUB_REPO", "shengmojiaogexing/godox-firmware-lab")
BRANCH = os.environ.get("OPENFLASH_GITHUB_BRANCH", "main")
# 内容包要求的最低 Core 版本（与客户端 openflash_update.py 对应）
MIN_CORE = {
    "windows": os.environ.get("OPENFLASH_MIN_CORE_WINDOWS", "9.1.2-r6"),
    "android": os.environ.get("OPENFLASH_MIN_CORE_ANDROID", "4.4.0"),
}
CHANNEL = "stable"
PACK_SCHEMA = 1
SESSION_HOURS = 12
AUDIT_LIMIT = 200

_HERE = Path(__file__).resolve().parent
_SESSION_CACHE: dict[str, Any] = {}


# --------------------------------------------------------------------------- #
# 配置 / 路径
# --------------------------------------------------------------------------- #
def ensure_dirs() -> None:
    for d in ("signing", "content/packs", "core/windows", "core/android", "logs", "sync", "tmp"):
        (DATA_ROOT / d).mkdir(parents=True, exist_ok=True)


def env_values() -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        for line in ENV_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.lstrip("\ufeff").strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    for k in ("ADMIN_USER", "ADMIN_PASSWORD", "GITHUB_TOKEN"):
        if os.environ.get(k):
            out[k] = os.environ[k]
    return out


def admin_credentials() -> tuple[str, str]:
    env = env_values()
    return env.get("ADMIN_USER") or "admin", env.get("ADMIN_PASSWORD") or ""


def github_token() -> str:
    return env_values().get("GITHUB_TOKEN", "")


def private_key_path() -> Path:
    return DATA_ROOT / "signing" / "private.pem"


def session_secret() -> bytes:
    p = DATA_ROOT / "signing" / "session_secret"
    if p.is_file():
        return p.read_text(encoding="utf-8").strip().encode("utf-8")
    ensure_dirs()
    val = secrets.token_hex(32)
    p.write_text(val, encoding="utf-8")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    return val.encode("utf-8")


def db_path() -> Path:
    return DATA_ROOT / "openflash.db"


def db() -> sqlite3.Connection:
    ensure_dirs()
    con = sqlite3.connect(str(db_path()), timeout=20)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    return con


def init_db() -> None:
    with db() as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'updater',
                display_name TEXT DEFAULT '',
                disabled INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                created_by TEXT DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS announcements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                body TEXT NOT NULL DEFAULT '',
                severity TEXT NOT NULL DEFAULT 'info',
                pinned INTEGER NOT NULL DEFAULT 0,
                published INTEGER NOT NULL DEFAULT 1,
                platform TEXT NOT NULL DEFAULT '',
                channel TEXT NOT NULL DEFAULT 'stable',
                source TEXT NOT NULL DEFAULT 'manual',
                created_by TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS content_releases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                version TEXT UNIQUE NOT NULL,
                filename TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                size INTEGER NOT NULL,
                min_core_json TEXT NOT NULL DEFAULT '{}',
                commit_sha TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'published',
                published_at TEXT NOT NULL,
                created_by TEXT NOT NULL DEFAULT '',
                created_by_role TEXT NOT NULL DEFAULT '',
                pack_sha256 TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS core_releases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                platform TEXT NOT NULL,
                version TEXT NOT NULL,
                version_code INTEGER NOT NULL DEFAULT 0,
                filename TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                size INTEGER NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                published_at TEXT NOT NULL,
                created_by TEXT NOT NULL DEFAULT '',
                UNIQUE(platform, version)
            );
            CREATE TABLE IF NOT EXISTS audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                actor TEXT NOT NULL,
                role TEXT NOT NULL,
                action TEXT NOT NULL,
                detail TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )


# --------------------------------------------------------------------------- #
# 通用工具
# --------------------------------------------------------------------------- #
def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def canonical_json(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _ver_key(v: str) -> tuple:
    v = (v or "").strip().lower().lstrip("v")
    main, _, rev = v.partition("-r")
    nums = []
    for part in main.replace("_", ".").split("."):
        try:
            nums.append(int(part))
        except ValueError:
            return ()
    while len(nums) < 3:
        nums.append(0)
    try:
        r = int(rev) if rev else 0
    except ValueError:
        r = 0
    return (nums[0], nums[1], nums[2], r)


def version_ge(current: str, required: str) -> bool:
    if not required:
        return True
    c, r = _ver_key(current), _ver_key(required)
    if not c or not r:
        return True
    return c >= r


def state_get(key: str, default: str = "") -> str:
    with db() as con:
        row = con.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def state_set(key: str, value: str) -> None:
    with db() as con:
        con.execute("INSERT INTO state(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def audit(actor: str, role: str, action: str, detail: str = "") -> None:
    try:
        with db() as con:
            con.execute(
                "INSERT INTO audit(ts,actor,role,action,detail) VALUES(?,?,?,?,?)",
                (now_iso(), actor or "system", role or "system", action, detail[:2000]),
            )
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# 密码 / 会话
# --------------------------------------------------------------------------- #
def hash_password(password: str, iterations: int = 200_000) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return "pbkdf2_sha256$%d$%s$%s" % (iterations, salt.hex(), dk.hex())


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt_hex, hash_hex = stored.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iters))
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


def authenticate(username: str, password: str) -> dict[str, Any] | None:
    """管理员使用控制台 ADMIN_USER/ADMIN_PASSWORD；更新者账号在本地 DB。"""
    username = (username or "").strip()
    if not username or not password:
        return None
    admin_user, admin_pass = admin_credentials()
    if admin_pass and username == admin_user and hmac.compare_digest(password, admin_pass):
        return {"username": username, "role": "admin", "display_name": "管理员", "source": "env"}
    with db() as con:
        row = con.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    if row and not row["disabled"] and verify_password(password, row["password_hash"]):
        return {"username": row["username"], "role": row["role"], "display_name": row["display_name"] or row["username"], "source": "db", "id": row["id"]}
    return None


def make_session(user: dict[str, Any]) -> str:
    payload = {"u": user["username"], "r": user["role"], "d": user.get("display_name", ""), "exp": int(time.time()) + SESSION_HOURS * 3600}
    body = base64.urlsafe_b64encode(canonical_json(payload)).decode("ascii").rstrip("=")
    sig = hmac.new(session_secret(), body.encode("ascii"), hashlib.sha256).hexdigest()
    return body + "." + sig


def parse_session(token: str) -> dict[str, Any] | None:
    try:
        body, sig = token.split(".", 1)
        expect = hmac.new(session_secret(), body.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expect):
            return None
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode("utf-8"))
        if int(payload.get("exp", 0)) < time.time():
            return None
        return {
            "username": str(payload.get("u") or ""),
            "role": str(payload.get("r") or ""),
            "display_name": str(payload.get("d") or ""),
            "exp": payload.get("exp"),
        }
    except Exception:
        return None


# --------------------------------------------------------------------------- #
# RSA 签名
# --------------------------------------------------------------------------- #
def _private_key():
    if "key" not in _SESSION_CACHE:
        from cryptography.hazmat.primitives import serialization

        _SESSION_CACHE["key"] = serialization.load_pem_private_key(private_key_path().read_bytes(), password=None)
    return _SESSION_CACHE["key"]


def sign_bytes(data: bytes) -> str:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding

    sig = _private_key().sign(data, padding.PKCS1v15(), hashes.SHA256())
    return base64.b64encode(sig).decode("ascii")


# --------------------------------------------------------------------------- #
# 内容包：构建、校验、发布
# --------------------------------------------------------------------------- #
CONTENT_EXCLUDE_TOP = {"verify_%", "selftest.py", "call_harness.py", "KEY.txt", "KEY.example.txt"}


def _is_content_file(rel: str) -> bool:
    rel = rel.replace("\\", "/")
    if "__pycache__" in rel or rel.endswith((".pyc", ".pyo", ".bak")):
        return False
    if not rel.startswith("keypatch/"):
        return False
    rest = rel[len("keypatch/"):]
    if rest.startswith("dev/") or rest.startswith("out/"):
        return False
    if "/" in rest:
        if rest.startswith(("devices/", "families/")):
            return rest.endswith(".py")
        return False
    name = rest
    if name.startswith("verify_") or name in ("selftest.py", "call_harness.py", "KEY.txt", "KEY.example.txt"):
        return False
    return name.endswith(".py")


def validate_keypatch_tree(tree_dir: Path, timeout: int = 180) -> tuple[bool, str]:
    """在源码树中做静态编译 + 设备注册表加载校验，不依赖原厂固件。"""
    try:
        r1 = subprocess.run(
            [sys.executable, "-m", "compileall", "-q", "keypatch"],
            cwd=str(tree_dir), capture_output=True, text=True, timeout=timeout,
            env={**os.environ, "PYTHONUTF8": "1"},
        )
        if r1.returncode != 0:
            return False, ("compileall failed: " + (r1.stdout or "") + (r1.stderr or ""))[-4000:]
        r2 = subprocess.run(
            [sys.executable, "keypatch/keypatch.py", "list"],
            cwd=str(tree_dir), capture_output=True, text=True, timeout=timeout,
            env={**os.environ, "PYTHONUTF8": "1"},
        )
        if r2.returncode != 0:
            return False, ("registry load failed: " + (r2.stdout or "") + (r2.stderr or ""))[-4000:]
        out = (r2.stdout or "")
        if "已实现补丁的设备" not in out:
            return False, "unexpected registry output: " + out[-1000:]
        return True, "compileall + registry ok"
    except subprocess.TimeoutExpired:
        return False, "validation timeout"
    except Exception as exc:
        return False, f"validation error: {exc}"


def _collect_content(tree_dir: Path) -> dict[str, bytes]:
    kp = tree_dir / "keypatch"
    if not kp.is_dir():
        raise ValueError("content tree has no keypatch/ directory")
    files: dict[str, bytes] = {}
    for p in sorted(kp.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(tree_dir).as_posix()
        if not _is_content_file(rel):
            continue
        files[rel] = p.read_bytes()
    if "keypatch/common.py" not in files or "keypatch/devices/__init__.py" not in files:
        raise ValueError("content tree missing keypatch/common.py or keypatch/devices/__init__.py")
    return files


def build_content_pack(tree_dir: Path, *, version: str, notes: str = "", commit: str = "",
                       min_core: dict[str, str] | None = None, channel: str = CHANNEL) -> dict[str, Any]:
    """从源码树生成签名内容包（不发布）。返回 metadata 并写入 data_root/content/packs。"""
    ensure_dirs()
    version = (version or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{2,63}", version):
        raise ValueError("invalid content version")
    min_core = dict(min_core or MIN_CORE)
    files = _collect_content(Path(tree_dir))
    file_hashes = {rel: sha256_bytes(data) for rel, data in files.items()}
    pack = {
        "schema": PACK_SCHEMA,
        "kind": "content",
        "version": version,
        "channel": channel,
        "created_at": now_iso(),
        "commit": commit or "",
        "notes": notes or "",
        "min_core": min_core,
        "files": file_hashes,
    }
    pack_bytes = json.dumps(pack, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")
    sig = sign_bytes(pack_bytes)
    filename = f"openflash-content-{version}.zip"
    dest = DATA_ROOT / "content" / "packs" / filename
    tmp = DATA_ROOT / "tmp" / (filename + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("openflash-pack.json", pack_bytes)
        zf.writestr("openflash-pack.sig", sig)
        for rel, data in files.items():
            zf.writestr(rel, data)
    os.replace(tmp, dest)
    zip_sha = sha256_file(dest)
    size = dest.stat().st_size
    with db() as con:
        con.execute(
            """INSERT INTO content_releases(version,filename,sha256,size,min_core_json,commit_sha,notes,status,published_at,created_by,created_by_role,pack_sha256)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(version) DO UPDATE SET filename=excluded.filename,sha256=excluded.sha256,size=excluded.size,
                 min_core_json=excluded.min_core_json,commit_sha=excluded.commit_sha,notes=excluded.notes,published_at=excluded.published_at,
                 pack_sha256=excluded.pack_sha256""",
            (version, filename, zip_sha, size, json.dumps(min_core, ensure_ascii=False), commit or "", notes or "", "ready",
             now_iso(), "", "", sha256_bytes(pack_bytes)),
        )
    return {"version": version, "filename": filename, "sha256": zip_sha, "size": size,
            "min_core": min_core, "commit": commit or "", "notes": notes or "",
            "pack_sha256": sha256_bytes(pack_bytes)}


def content_url(version: str, filename: str) -> str:
    return f"{PUBLIC_BASE}/files/content/{version}/{filename}"


def publish_content(version: str, actor: str, role: str) -> dict[str, Any]:
    with db() as con:
        row = con.execute("SELECT * FROM content_releases WHERE version=?", (version,)).fetchone()
    if not row:
        raise ValueError("content release not found")
    if not (DATA_ROOT / "content" / "packs" / row["filename"]).is_file():
        raise ValueError("content pack file missing on disk")
    state_set("content_current", version)
    with db() as con:
        con.execute("UPDATE content_releases SET status='published', published_at=? WHERE version=?", (now_iso(), version))
        con.execute("UPDATE content_releases SET status='superseded' WHERE version<>? AND status='published'", (version,))
    audit(actor, role, "content.publish", version)
    return {"version": version}


def rollback_content(version: str, actor: str) -> dict[str, Any]:
    return publish_content(version, actor, "admin")


def current_content() -> dict[str, Any] | None:
    version = state_get("content_current")
    if not version:
        return None
    with db() as con:
        row = con.execute("SELECT * FROM content_releases WHERE version=?", (version,)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["min_core"] = json.loads(d.get("min_core_json") or "{}")
    d["url"] = content_url(d["version"], d["filename"])
    d["published_at"] = d.get("published_at") or now_iso()
    return d


def content_manifest_for(platform: str, core_version: str) -> dict[str, Any] | None:
    cur = current_content()
    if not cur:
        return None
    req = (cur.get("min_core") or {}).get(platform) or ""
    if req and not version_ge(core_version, req):
        return None
    return {
        "version": cur["version"],
        "sha256": cur["sha256"],
        "size": cur["size"],
        "url": cur["url"],
        "commit": cur.get("commit_sha", ""),
        "notes": cur.get("notes", ""),
        "published_at": cur.get("published_at", ""),
        "min_core": cur.get("min_core", {}),
    }


def list_content() -> list[dict[str, Any]]:
    cur = state_get("content_current")
    with db() as con:
        rows = [dict(r) for r in con.execute("SELECT * FROM content_releases ORDER BY id DESC LIMIT 100").fetchall()]
    out = []
    for r in rows:
        r["current"] = r["version"] == cur
        r["min_core"] = json.loads(r.get("min_core_json") or "{}")
        r["url"] = content_url(r["version"], r["filename"])
        out.append(r)
    return out


# --------------------------------------------------------------------------- #
# Core 发布（Windows 安装器 / Android APK）
# --------------------------------------------------------------------------- #
CORE_PLATFORMS = ("windows", "android")


def _core_public_dir(platform: str) -> Path:
    return DATA_ROOT / "core" / platform


def core_manifest_url(platform: str) -> str:
    return f"{PUBLIC_BASE}/files/core/{platform}/openflash-core-{platform}.json"


def core_file_url(platform: str, filename: str) -> str:
    return f"{PUBLIC_BASE}/files/core/{platform}/{filename}"


def write_core_manifest(platform: str, release: dict[str, Any]) -> dict[str, Any]:
    info = {
        "schema": 1,
        "platform": platform,
        "core": {
            "version": release["version"],
            "version_code": int(release.get("version_code") or 0),
            "filename": release["filename"],
            "url": core_file_url(platform, release["filename"]),
            "sha256": release["sha256"],
            "size": int(release["size"]),
            "notes": release.get("notes", ""),
        },
        "published_at": now_iso(),
    }
    unsigned_bytes = canonical_json(info)
    sig = sign_bytes(unsigned_bytes)
    signed = dict(info)
    signed["signature"] = sig
    d = _core_public_dir(platform)
    d.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(signed, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")
    (d / f"openflash-core-{platform}.json").write_bytes(payload)
    (d / f"openflash-core-{platform}.sig").write_text(sig, encoding="utf-8")
    state_set(f"core_current_{platform}", release["version"])
    return signed


def publish_core(platform: str, version: str, actor: str, role: str) -> dict[str, Any]:
    if platform not in CORE_PLATFORMS:
        raise ValueError("bad platform")
    with db() as con:
        row = con.execute("SELECT * FROM core_releases WHERE platform=? AND version=?", (platform, version)).fetchone()
    if not row:
        raise ValueError("core release not found")
    release = dict(row)
    if not (_core_public_dir(platform) / release["filename"]).is_file():
        raise ValueError("core file missing")
    manifest = write_core_manifest(platform, release)
    audit(actor, role, "core.publish", f"{platform}:{version}")
    return manifest


def store_core_release(platform: str, version: str, data: bytes, filename: str, *, version_code: int = 0,
                       notes: str = "", actor: str = "", role: str = "admin") -> dict[str, Any]:
    if platform not in CORE_PLATFORMS:
        raise ValueError("bad platform")
    filename = os.path.basename(filename or "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{2,120}", filename):
        raise ValueError("bad filename")
    version = (version or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{1,40}", version):
        raise ValueError("bad version")
    if not data:
        raise ValueError("empty file")
    d = _core_public_dir(platform)
    d.mkdir(parents=True, exist_ok=True)
    dest = d / filename
    tmp = d / (filename + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, dest)
    sha = sha256_bytes(data)
    published = now_iso()
    with db() as con:
        con.execute(
            """INSERT INTO core_releases(platform,version,version_code,filename,sha256,size,notes,published_at,created_by)
               VALUES(?,?,?,?,?,?,?,?,?)
               ON CONFLICT(platform,version) DO UPDATE SET version_code=excluded.version_code,filename=excluded.filename,
                 sha256=excluded.sha256,size=excluded.size,notes=excluded.notes,published_at=excluded.published_at,created_by=excluded.created_by""",
            (platform, version, int(version_code or 0), filename, sha, len(data), notes or "", published, actor or ""),
        )
    with db() as con:
        row = dict(con.execute("SELECT * FROM core_releases WHERE platform=? AND version=?", (platform, version)).fetchone())
    manifest = write_core_manifest(platform, row)
    audit(actor, role, "core.upload", f"{platform}:{version} ({filename}, {len(data)} B)")
    return {"release": row, "manifest": manifest}


def list_core() -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    with db() as con:
        for platform in CORE_PLATFORMS:
            cur = state_get(f"core_current_{platform}")
            rows = [dict(r) for r in con.execute("SELECT * FROM core_releases WHERE platform=? ORDER BY id DESC LIMIT 50", (platform,)).fetchall()]
            for r in rows:
                r["current"] = r["version"] == cur
                r["url"] = core_file_url(platform, r["filename"])
            out[platform] = rows
    return out


def core_manifest_for(platform: str) -> dict[str, Any] | None:
    version = state_get(f"core_current_{platform}")
    if not version:
        return None
    with db() as con:
        row = con.execute("SELECT * FROM core_releases WHERE platform=? AND version=?", (platform, version)).fetchone()
    if not row:
        return None
    r = dict(row)
    return {
        "version": r["version"],
        "version_code": int(r["version_code"] or 0),
        "filename": r["filename"],
        "sha256": r["sha256"],
        "size": int(r["size"]),
        "notes": r["notes"],
        "url": core_file_url(platform, r["filename"]),
        "manifest_url": core_manifest_url(platform),
    }


# --------------------------------------------------------------------------- #
# 公告 / GitHub 状态 / 审计 / 用户管理
# --------------------------------------------------------------------------- #
def announcement_rows(published_only: bool = False, platform: str = "", channel: str = "", limit: int = 100,
                      include_all: bool = False) -> list[dict[str, Any]]:
    q = "SELECT * FROM announcements"
    conds, args = [], []
    if published_only:
        conds.append("published=1")
    if platform:
        conds.append("(platform='' OR platform=?)")
        args.append(platform)
    if channel and not include_all:
        conds.append("(channel='' OR channel=?)")
        args.append(channel)
    if conds:
        q += " WHERE " + " AND ".join(conds)
    q += " ORDER BY pinned DESC, id DESC LIMIT ?"
    args.append(int(limit))
    with db() as con:
        rows = [dict(r) for r in con.execute(q, args).fetchall()]
    for r in rows:
        r["pinned"] = bool(r["pinned"])
        r["published"] = bool(r["published"])
    return rows


def create_announcement(payload: dict[str, Any], actor: str, role: str, source: str = "manual") -> dict[str, Any]:
    title = str(payload.get("title") or "").strip()
    body = str(payload.get("body") or "").strip()
    if not title:
        raise ValueError("公告标题不能为空")
    if len(title) > 160:
        raise ValueError("标题过长")
    severity = str(payload.get("severity") or "info")
    if severity not in ("info", "important", "critical"):
        severity = "info"
    platform = str(payload.get("platform") or "")
    if platform and platform not in ("windows", "android"):
        platform = ""
    channel = str(payload.get("channel") or "stable")
    pinned = 1 if payload.get("pinned") else 0
    published = 1 if payload.get("published", True) else 0
    ts = now_iso()
    with db() as con:
        cur = con.execute(
            "INSERT INTO announcements(title,body,severity,pinned,published,platform,channel,source,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (title, body, severity, pinned, published, platform, channel, source, actor, ts, ts),
        )
        aid = cur.lastrowid
    audit(actor, role, "announcement.create", f"#{aid} {title}")
    return get_announcement(aid)


def get_announcement(aid: int) -> dict[str, Any]:
    with db() as con:
        row = con.execute("SELECT * FROM announcements WHERE id=?", (aid,)).fetchone()
    if not row:
        raise ValueError("announcement not found")
    d = dict(row)
    d["pinned"] = bool(d["pinned"])
    d["published"] = bool(d["published"])
    return d


def update_announcement(aid: int, payload: dict[str, Any], actor: str, role: str) -> dict[str, Any]:
    cur = get_announcement(aid)
    title = str(payload.get("title", cur["title"]) or "").strip()
    if not title:
        raise ValueError("公告标题不能为空")
    body = str(payload.get("body", cur["body"]) or "")
    severity = str(payload.get("severity", cur["severity"]) or "info")
    if severity not in ("info", "important", "critical"):
        severity = "info"
    platform = str(payload.get("platform", cur["platform"]) or "")
    if platform and platform not in ("windows", "android"):
        platform = ""
    channel = str(payload.get("channel", cur["channel"]) or "stable")
    pinned = 1 if payload.get("pinned", cur["pinned"]) else 0
    published = 1 if payload.get("published", cur["published"]) else 0
    with db() as con:
        con.execute(
            "UPDATE announcements SET title=?,body=?,severity=?,pinned=?,published=?,platform=?,channel=?,updated_at=? WHERE id=?",
            (title, body, severity, pinned, published, platform, channel, now_iso(), aid),
        )
    audit(actor, role, "announcement.update", f"#{aid} {title}")
    return get_announcement(aid)


def delete_announcement(aid: int, actor: str, role: str) -> None:
    get_announcement(aid)
    with db() as con:
        con.execute("DELETE FROM announcements WHERE id=?", (aid,))
    audit(actor, role, "announcement.delete", f"#{aid}")


def github_state() -> dict[str, Any]:
    keys = ["github_last_sha", "github_last_sync_at", "github_last_result", "github_last_error", "github_last_version"]
    return {k: state_get(k) for k in keys}


def set_github_state(**kw: str) -> None:
    for k, v in kw.items():
        state_set(k, v)


def audit_rows(limit: int = 100) -> list[dict[str, Any]]:
    with db() as con:
        return [dict(r) for r in con.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()]


def list_users() -> list[dict[str, Any]]:
    with db() as con:
        rows = [dict(r) for r in con.execute("SELECT id,username,role,display_name,disabled,created_at,created_by FROM users ORDER BY id").fetchall()]
    return rows


def create_updater(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    username = str(payload.get("username") or "").strip()
    password = str(payload.get("password") or "")
    display = str(payload.get("display_name") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{2,32}", username):
        raise ValueError("用户名需为 3-32 位字母/数字/._-")
    if len(password) < 8:
        raise ValueError("密码至少 8 位")
    with db() as con:
        try:
            cur = con.execute(
                "INSERT INTO users(username,password_hash,role,display_name,disabled,created_at,created_by) VALUES(?,?,?,?,0,?,?)",
                (username, hash_password(password), "updater", display, now_iso(), actor),
            )
        except sqlite3.IntegrityError:
            raise ValueError("用户名已存在")
        uid = cur.lastrowid
    audit(actor, "admin", "user.create", f"{username} (role=updater)")
    return {"id": uid, "username": username, "role": "updater", "display_name": display}


def update_updater(uid: int, payload: dict[str, Any], actor: str) -> dict[str, Any]:
    with db() as con:
        row = con.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not row:
        raise ValueError("账号不存在")
    sets, args = [], []
    if "password" in payload and payload["password"]:
        if len(str(payload["password"])) < 8:
            raise ValueError("密码至少 8 位")
        sets.append("password_hash=?"); args.append(hash_password(str(payload["password"])))
    if "display_name" in payload:
        sets.append("display_name=?"); args.append(str(payload["display_name"] or "").strip())
    if "disabled" in payload:
        sets.append("disabled=?"); args.append(1 if payload["disabled"] else 0)
    if sets:
        args.append(uid)
        with db() as con:
            con.execute(f"UPDATE users SET {', '.join(sets)} WHERE id=?", args)
    audit(actor, "admin", "user.update", f"#{uid} {row['username']}")
    return {"id": uid, "username": row["username"]}


def delete_updater(uid: int, actor: str) -> None:
    with db() as con:
        row = con.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not row:
            raise ValueError("账号不存在")
        con.execute("DELETE FROM users WHERE id=?", (uid,))
    audit(actor, "admin", "user.delete", f"#{uid} {row['username']}")


# --------------------------------------------------------------------------- #
# 公开 Manifest
# --------------------------------------------------------------------------- #
def build_manifest(platform: str, core_version: str, channel: str = CHANNEL) -> dict[str, Any]:
    platform = platform if platform in CORE_PLATFORMS else "windows"
    return {
        "schema": 1,
        "server_time": now_iso(),
        "platform": platform,
        "core_version": core_version,
        "channel": channel or CHANNEL,
        "content": content_manifest_for(platform, core_version),
        "core": {p: core_manifest_for(p) for p in CORE_PLATFORMS},
        "announcements": announcement_rows(published_only=True, platform=platform, channel=channel or CHANNEL, limit=20),
    }
