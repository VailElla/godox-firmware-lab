"""桌面模拟。只在临时目录编译和执行本地测试，所有蓝牙 API 均为 mock。"""

import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    folder = Path(__file__).resolve().parent / "prototype"
    with TemporaryDirectory() as temp:
        binary = Path(temp) / "verify"
        subprocess.run(
            [
                "cc",
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-Imock",
                "verify_bridge.c",
                "bg22_bridge.c",
                "bg22_gc150.c",
                "bg22_ota.c",
                "x3_inkee.c",
                "-o",
                str(binary),
            ],
            check=True,
            cwd=folder,
        )
        subprocess.run([str(binary)], check=True)
