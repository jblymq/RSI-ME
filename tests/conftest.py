"""合成样本与工具函数（全部虚构，禁止放真实数据）。"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SKILL = REPO / "skill" / "ai-work-archive"
SCRIPTS = SKILL / "scripts"

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from awa_core import cli  # noqa: E402  (复用 CLI 处理函数做集成测试)


def run_cli(*argv):
    return cli.main(list(argv))
