"""兼容项目根目录的 python run.py 启动方式。"""

import runpy
import sys
from pathlib import Path

if __name__ == "__main__":
    app_dir = Path(__file__).resolve().parent / "app"
    sys.path.insert(0, str(app_dir))
    runpy.run_path(str(app_dir / "run.py"), run_name="__main__")
