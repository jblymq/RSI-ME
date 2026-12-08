"""来源适配器注册表。每个适配器模块暴露：

SOURCE / ADAPTER_VERSION / PRECISION / LOCATOR
probe(loc) -> dict                      来源是否可读
iter_units(loc, since_ms, until_ms)     产出同构单元（见 common.make_unit）
expected_count(loc, since_ms, until_ms) 独立口径的条数（供回放审计对账）
可选 snapshot(src, dst)                 仅在线数据库来源需要（zcode）
"""

from __future__ import annotations

from . import claude, common, cursor, zcode


class UnknownSource(ValueError):
    pass


ADAPTERS = {
    zcode.SOURCE: zcode,
    claude.SOURCE: claude,
    cursor.SOURCE: cursor,
}


def get(source: str):
    try:
        return ADAPTERS[source]
    except KeyError:
        raise UnknownSource(source) from None
