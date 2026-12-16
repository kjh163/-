"""生成不依赖启动目录的 Windows 单文件版，构建过程不修改系统的 PyInstaller。"""

import hashlib
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from urllib.request import urlopen

root = Path(__file__).resolve().parents[2]
build = root / "build"
build.mkdir(exist_ok=True)
package = "pyinstaller-6.21.0"
archive = build / f"{package}.tar.gz"
if not archive.exists():
    url = f"https://files.pythonhosted.org/packages/source/p/pyinstaller/{archive.name}"
    with urlopen(url, timeout=60) as response:
        archive.write_bytes(response.read())
if hashlib.sha256(archive.read_bytes()).hexdigest() != "bb9fab705983e393a2d1cac77d6972513057ad800215fd861dc15ff5272e98fd":
    raise ValueError(f"打包工具校验失败，请删除 {archive} 后重新构建")

# 临时目录必须在 Python 解释器启动之前选好，因此需要编译 Windows 启动程序。
with tempfile.TemporaryDirectory(dir=build) as work:
    source = Path(work) / package
    with tarfile.open(archive) as tar:
        tar.extractall(work, filter="data")
    # Windows 检出时可能使用 CRLF，官方源码包内始终为 LF。
    patch = Path(__file__).with_name("windows-temp.patch").read_bytes().replace(b"\r\n", b"\n")
    subprocess.run(
        ["git", "apply", "--directory=" + source.relative_to(root).as_posix(), "-"],
        cwd=root, input=patch, check=True,
    )
    subprocess.run(
        [sys.executable, "waf", "configure", "--no-tests", "install_releasew"],
        cwd=source / "bootloader", check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--distpath", root / "dist",
         "--workpath", build, root / "app/packaging/声速测量上位机.spec"],
        cwd=source, check=True,
    )
