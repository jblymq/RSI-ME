"""个人 AI 工作档案 CLI 入口。用法：python3 awa.py <probe|status|lint|render|version>"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from awa_core.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
