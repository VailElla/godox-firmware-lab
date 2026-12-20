"""Local, resumable one-device update sessions. No USB access during preparation."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import time
import zipfile


class Halt(Exception):
    def __init__(self, code, **details):
        self.result = {"ok": False, "error": code, **details}
        hints = {
            "profile_required": "提供本机配置的路径、已有预设或成功的任务号。只有新配对才用 --new-pair。",
            "invalid_profile": "检查本机配置格式。不要把密钥发到聊天里。",
            "input_rejected": "文件内容与该版本不符。可用 identify 核对文件。",
            "mismatch": "已有文件校验不符。请先保留文件并核对来源。",
            "setup_required": "先运行 setup，再重试原命令。",
            "missing": "缺少该版本的基础文件，可用 --source 指定本机文件。",
            "busy": "有任务正在进行，等待结束后再操作。",
            "usb_missing": "请让目标设备进入升级模式并连接数据线，再重新预检。",
            "usb_multiple": "同时检测到多台升级设备。只连接本次要更新的一台再预检。",
            "usb_unavailable": "检查 USB 权限、驱动和数据线。G1/G2 还需要 libusb。",
            "device_changed": "设备发生变化。请重新预检并核对是同一台设备。",
            "incompatible": "设备与所选文件不兼容。核对型号、卡口和升级协议。",
            "transfer_failed": "传输未完成，不能据此判断版本。核实连接和升级模式后再考虑恢复。",
            "check_required": "先运行不带 --confirm 的同一命令预检设备。",
            "not_trial_pair": "仅支持 AD200 Pro 一代和 X2T-C/N/S 同一款的两个 G3 Legacy 分支。",
            "artifact_changed": "任务文件校验失败。保留原文件，重新准备任务。",
        }
        if code in hints:
            self.result.setdefault("message", hints[code])


# These pairs are a local troubleshooting choice, not a claim of hardware
# interchangeability. X2T-C Z02 is V2.0 and cannot participate in either order.
PAIRS = {
    "ad200pro": ("ad200", "ad200a"),
    "x2ts": ("x2ts_v1", "x2ts"),
    "x2tc": ("x2tc_v1", "x2tc_z01"),
    "x2tn": ("x2tn", "x2tn_z01"),
}
NAMES = {
    "ad200": "AD200 Pro 标准版", "ad200a": "AD200 Pro Ver.A",
    "x2ts_v1": "X2T-S 标准版", "x2tc_v1": "X2T-C 标准版", "x2tn": "X2T-N 标准版",
    "it32": "iT32 普通版", "ad600m": "AD600M/AD600BM (G1)", "v860iin": "V860II-N (G1)",
}


def pair_for(device):
    return next((p for p in PAIRS.values() if device in p), ())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def save(path, obj):
    # In particular, do not permit another write if the process dies after erase.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(encode(obj))
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


@contextlib.contextmanager
def exclusive(work):
    """Serialize update/feedback operations across CLI processes, even on Windows."""
    path = work / "update.lock"
    if path.is_symlink():
        raise Halt("unsafe_workspace")
    with path.open("a+b") as stream:
        try:
            if os.name == "nt":
                import msvcrt
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Halt("busy")
        yield


def load_json(path):
    try:
        if not path.is_symlink() and path.is_file() and path.stat().st_size <= 128 * 1024:
            data = json.loads(path.read_bytes())
            if isinstance(data, dict):
                return data
    except (ValueError, OSError):
        pass
    raise Halt("artifact_changed")


def connect():
    """Never invent a USB target, even for a preview."""
    from flasher.usb_transport import scan_devices

    warnings = []
    try:
        devs = scan_devices(probe_g3=True, force_probe=True, diagnostics=warnings)
    except Exception:
        raise Halt("usb_unavailable")
    if not devs:
        raise Halt("usb_missing", scan_warnings=len(warnings))
    if len(devs) != 1:
        raise Halt("usb_multiple", count=len(devs))
    dev = devs[0]
    if dev.driver_status != "ready" or not dev.path or dev.backend in ("none", "dry_run"):
        raise Halt("usb_unavailable")
    return dev


def usb_identity(dev):
    info = dev.to_dict()
    fields = ("id", "hardware_key", "protocol", "vid", "pid", "backend",
              "g3_device_id", "g3_v2", "serial_number", "path", "flash_layout")
    return sha(encode([info.get(k) for k in fields]))


def probe(dev, rows, root):
    from flasher.auto_match import match_connected_device

    match = match_connected_device(dev.to_dict(), rows, repo_root=str(root))
    return {"ok": True, "protocol": dev.protocol, "v2": dev.g3_v2,
            "confidence": match["confidence"], "device": match.get("matched_device_id"),
            "candidates": match.get("candidates") if match.get("hardware_verified") else [],
            "blocked": bool(match.get("blocked")), "flashed": False}


def compatible(fw, dev, rows, root, target, v2):
    from flasher.firmware_probe import check_compatibility

    if fw.expected_vid and fw.expected_vid != dev.vid or fw.expected_pid and fw.expected_pid != dev.pid:
        raise Halt("incompatible")
    if not check_compatibility(fw, dev, force=False, expected_g3_v2=v2)["compatible"]:
        raise Halt("incompatible")
    info = probe(dev, rows, root)
    if info["blocked"] or ((dev.g3_v2 or dev.g3_device_id) and target not in info["candidates"]):
        raise Halt("incompatible", detected=info["device"])
    return info


class Session:
    """Immutable artifacts and recipe, plus a separate local transfer journal."""

    @classmethod
    def create(cls, work, temp, plan):
        plan.update(nonce=secrets.token_hex(16), created=int(time.time()))
        job = sha(encode(plan))
        save(temp / "plan.json", plan)
        save(temp / "state.json", {"plan": job, "stage": "prepared", "index": 0, "attempts": []})
        temp.rename(work / job)
        return cls(work, job[:10])

    def __init__(self, work, job):
        if not re.fullmatch("[0-9a-f]{10}", job):
            raise Halt("invalid_job")
        paths = [p for p in work.glob(job + "*") if re.fullmatch("[0-9a-f]{64}", p.name)]
        if len(paths) != 1 or paths[0].is_symlink() or not paths[0].is_dir():
            raise Halt("ambiguous_job" if paths else "unknown_job")
        self.path, self.job = paths[0], job
        self.plan = load_json(self.path / "plan.json")
        if sha(encode(self.plan)) != self.path.name:
            raise Halt("artifact_changed")
        self.state = load_json(self.path / "state.json")
        self.variants = self.plan["variants"]
        ids = [v["id"] for v in self.variants]
        if not (len(ids) == 1 or len(ids) == 2 and set(ids) == set(pair_for(ids[0]))):
            raise Halt("not_trial_pair")
        index = self.state.get("index")
        attempts = self.state.get("attempts")
        if (self.state.get("plan") != self.path.name or type(index) is not int or not 0 <= index < len(ids)
                or not isinstance(attempts, list) or any(not isinstance(a, dict) for a in attempts)):
            raise Halt("artifact_changed")
        if index and (not attempts or attempts[0].get("device") != ids[0]
                      or attempts[0].get("result") != "transferred"
                      or attempts[0].get("action") != "flash" or attempts[0].get("feedback") != "abnormal"):
            raise Halt("artifact_changed")
        stage = self.state.get("stage")
        if stage == "prepared" and (index or attempts):
            raise Halt("artifact_changed")
        if stage == "alternate_ready" and (not index or len(attempts) != 1):
            raise Halt("artifact_changed")
        if stage not in ("prepared", "alternate_ready") and (
                not attempts or attempts[-1].get("device") != ids[index]):
            raise Halt("artifact_changed")
        if stage in ("awaiting_check", "working") and (
                attempts[-1].get("result") != "transferred" or attempts[-1].get("action") != "flash"
                or attempts[-1].get("feedback") != ("ok" if stage == "working" else None)):
            raise Halt("artifact_changed")
        self.record = self.variants[index]
        self.device = self.record["id"]

    def persist(self, **changes):
        self.state.update(changes)
        save(self.path / "state.json", self.state)

    def summary(self):
        stage = self.state["stage"]
        result = {"ok": True, "job": self.job, "stage": stage, "device": self.device,
                  "model": self.record["model"], "devices": [v["id"] for v in self.variants],
                  "trial": len(self.variants) == 2, "completed": stage == "working",
                  "attempts": self.state["attempts"], "content": self.plan["content"]}
        if stage in ("prepared", "alternate_ready"):
            result.update(next=f"flash {self.job}", flashed=False,
                          message="先预检连接。已备好校验过的定制文件和对应基础文件，尚未写入当前版本。")
        elif stage == "awaiting_check":
            mode = self.state["attempts"][-1]["verification"]
            verification = "设备逐块确认，未回读。" if mode == "ack" else "已回读校验。"
            result.update(flashed=True, on_success=f"feedback {self.job} ok",
                          on_failure=f"feedback {self.job} abnormal",
                          message="传输已结束。" + verification + "请让用户开机检查显示、背光、按键和引闪，再按实际结果反馈。")
        elif stage == "writing":
            result["message"] = "写入中或意外中断。先确认进程状态，不要拔线或重复写入。"
        elif stage == "transfer_error":
            result["message"] = "传输失败，不能判断版本。请用户检查连接和升级模式，停止写入。试版授权不含恢复。"
        elif stage == "needs_recovery":
            result["message"] = "停止换版。用户明确要求恢复基础文件且设备能进升级模式时，可用 restore 预检。"
        elif stage == "restored":
            result["flashed"] = True
            result["message"] = "已传输基础文件。仍需实机检查，未确认定制更新成功。"
        elif stage == "working":
            result["flashed"] = True
            result["message"] = "已记录这台设备实测可用的固件版本。未鉴定主板型号。下次更新同一台设备可用 --reuse 指定此任务。"
        if "progress" in self.state:
            result["progress"] = self.state["progress"]
        return result

    def feedback(self, outcome):
        if self.state["stage"] != "awaiting_check":
            raise Halt("no_pending_check")
        self.state["attempts"][-1]["feedback"] = outcome
        if outcome == "ok":
            self.persist(stage="working")
        elif outcome == "abnormal" and self.state["index"] == 0 and len(self.variants) == 2:
            self.state.pop("progress", None)
            self.persist(stage="alternate_ready", index=1)
        else:
            self.persist(stage="needs_recovery")
        return Session(self.path.parent, self.job).summary()

    def image(self, rows, restore):
        from flasher.firmware_probe import inspect_firmware

        rec = self.record
        row = next((r for r in rows if r["id"] == self.device), None)
        if not row or rec["stock"] != row["original_sha256"]:
            raise Halt("source_changed")
        stock = self.path / rec["recovery"]
        if stock.parent != self.path or stock.is_symlink() or not stock.is_file():
            raise Halt("artifact_changed")
        data = stock.read_bytes()
        if sha(data) != rec["stock"]:
            raise Halt("artifact_changed")
        filename = Path(row["firmware"]["path"]).name
        original = inspect_firmware(data, filename=filename)
        fw = original
        if not restore:
            archive = self.path / "all.zip"
            if archive.is_symlink() or not archive.is_file():
                raise Halt("artifact_changed")
            packed = archive.read_bytes()
            if sha(packed) != self.plan["zip"]:
                raise Halt("artifact_changed")
            with zipfile.ZipFile(io.BytesIO(packed)) as z:
                member = z.infolist()[rec["member"]]
                data = z.read(member)
            if sha(data) != rec["sha256"]:
                raise Halt("artifact_changed")
            fw = inspect_firmware(data, filename=member.filename)
        if not original.valid or not fw.valid or original.protocol != fw.protocol:
            raise Halt("artifact_changed")
        v2 = original.g3_is_v2_container if original.protocol == "G3" else None
        if len(self.variants) == 2 and (v2 is not False or fw.g3_is_v2_container):
            raise Halt("not_trial_pair")
        return fw, v2

    def transfer(self, rows, root, *, restore, confirm):
        from flasher.engine import flash_firmware

        action = "restore" if restore else "flash"
        stage = self.state["stage"]
        allowed = (("awaiting_check", "alternate_ready", "transfer_error", "needs_recovery", "working", "writing")
                   if restore else ("prepared", "alternate_ready"))
        if stage not in allowed:
            raise Halt("wrong_stage", stage=stage)
        # While the second image is merely queued, recovery targets the image
        # actually attempted. Previewing recovery must not change the queue.
        index = 0 if restore and stage == "alternate_ready" else self.state["index"]
        self.record = self.variants[index]
        self.device = self.record["id"]
        preview = self.state.get("preview") or {}
        if preview:
            self.persist(preview=None)
        if confirm is not None and confirm != self.device:
            raise Halt("wrong_confirmation", device=self.device)
        if confirm and (preview.get("action") != action or preview.get("device") != self.device
                        or not 0 <= time.time() - preview.get("at", 0) <= 600):
            raise Halt("check_required")
        fw, v2 = self.image(rows, restore)
        dev = connect()
        identity = usb_identity(dev)
        serial = sha(dev.serial_number.encode()) if dev.serial_number else None
        expected_serial = self.state.get("serial") or self.plan.get("serial")
        if expected_serial and serial != expected_serial:
            raise Halt("device_changed")
        if confirm and identity != preview["identity"]:
            raise Halt("device_changed")
        detected = compatible(fw, dev, rows, root, self.device, v2)
        if not confirm:
            flash_firmware(fw, dev, force=False, dry_run=True, expected_g3_v2=v2)
            self.persist(preview={"action": action, "identity": identity,
                                  "at": time.time(), "device": self.device})
            prompt = ("恢复将覆盖定制设置。只有用户明确要求恢复基础文件时才继续。试版授权不含恢复。"
                      if restore else "核对同一台设备、型号和卡口。用户已授权本次写入才继续。")
            return {"ok": True, "job": self.job, "stage": "preview", "device": self.device,
                    "model": self.record["model"], "action": action, "trial": len(self.variants) == 2,
                    "protocol": fw.protocol, "v2": v2, "confidence": detected["confidence"],
                    "hardware_identified": detected["device"] == self.device,
                    "sha256": fw.sha256, "bytes": fw.payload_size, "flashed": False,
                    "completed": False, "next": f"{action} {self.job} --confirm {self.device}",
                    "message": "预检通过。" + prompt}

        # Hold the input bytes in memory across preflight and transport. A
        # confirmed operation consumes its preview even when the transfer fails.
        attempts = self.state["attempts"]
        attempt = {"device": self.device, "action": action, "sha256": fw.sha256,
                   "started": int(time.time()), "result": "started"}
        attempts.append(attempt)
        self.persist(stage="writing", index=index, serial=serial, preview=None, progress={"stage": "open"})
        last = 0.0

        def progress(p):
            nonlocal last
            now = time.monotonic()
            if self.state["progress"]["stage"] != p.stage or now - last >= 0.5:
                last = now
                try:
                    self.persist(progress={"stage": p.stage, "percent": p.percent})
                except OSError:
                    # Never interrupt USB solely because the progress log is full.
                    pass

        try:
            stats = flash_firmware(fw, dev, force=False, dry_run=False, verify=fw.protocol != "G3",
                                   expected_g3_v2=v2, progress_cb=progress)
            if (stats.get("dry_run") is not False or stats["bytes_written"] != fw.payload_size
                    or fw.protocol != "G3" and stats.get("verified") != fw.payload_size):
                raise Halt("incomplete_transfer")
        except (Exception, KeyboardInterrupt):
            attempt.update(result="transfer_error")
            self.persist(stage="transfer_error")
            raise Halt("transfer_failed", job=self.job, stage="transfer_error", completed=False)
        attempt.update(result="transferred", bytes=stats["bytes_written"],
                       verification="ack" if fw.protocol == "G3" else "readback")
        self.persist(stage="restored" if restore else "awaiting_check",
                     progress={"stage": "done", "percent": 100})
        return self.summary()
