"""合成 ZCode 库（§15.1 zcode_mini.sqlite），只造最小 schema 子集。"""

import json
import sqlite3

SCHEMA = """
CREATE TABLE session(
  id TEXT PRIMARY KEY, parent_id TEXT, directory TEXT, path TEXT, title TEXT,
  time_created INTEGER, time_updated INTEGER, time_deleted INTEGER);
CREATE TABLE message(
  id TEXT PRIMARY KEY, session_id TEXT, time_created INTEGER,
  time_updated INTEGER, data TEXT, sequence INTEGER);
CREATE TABLE part(
  id TEXT PRIMARY KEY, message_id TEXT, session_id TEXT,
  time_created INTEGER, time_updated INTEGER, data TEXT, sequence INTEGER);
CREATE TABLE tool_usage(
  id TEXT PRIMARY KEY, session_id TEXT, turn_id TEXT, tool_call_id TEXT,
  tool_name TEXT, status TEXT, started_at INTEGER, finished_at INTEGER);
"""


def _add_message(conn, mid, sid, ts_ms, role, text_parts, seq=0):
    conn.execute("INSERT INTO message VALUES (?,?,?,?,?,?)",
                 (mid, sid, ts_ms, ts_ms, json.dumps({"role": role}), seq))
    for i, text in enumerate(text_parts):
        conn.execute("INSERT INTO part VALUES (?,?,?,?,?,?,?)",
                     (f"{mid}-p{i}", mid, sid, ts_ms, ts_ms,
                      json.dumps({"type": "text", "text": text}, ensure_ascii=False), i))


def build(path) -> sqlite3.Connection:
    """跨日、子会话、删除标记、重复内容 part、工具事实。"""
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    MS = 1000
    d1 = 1787888400 * MS      # T0（本地时区）
    d2 = d1 + 24 * 3600 * MS  # T0+24h：作为窗口上界（不含）
    conn.executemany(
        "INSERT INTO session VALUES (?,?,?,?,?,?,?,?)",
        [("s1", None, "/w/a", None, "会话A", d1, d1 + 60 * MS, None),
         ("s2", "s1", "/w/a", None, "子会话", d1 + 30 * MS, d1 + 90 * MS, None),
         ("s3", None, "/w/b", None, "已删除", d1, d1 + 10 * MS, d1 + 20 * MS)])
    _add_message(conn, "m1", "s1", d1, "user", ["帮我看看接口超时"])
    _add_message(conn, "m2", "s1", d1 + 5 * MS, "assistant", ["已定位：连接池耗尽"])
    _add_message(conn, "m3", "s1", d2, "user", ["次日跟进：已恢复"])          # 跨日
    _add_message(conn, "m4", "s2", d1 + 40 * MS, "assistant", ["子会话消息"])
    # 重复内容 part：不同 id、同 message 同文本 → 提炼去重用例
    conn.execute("INSERT INTO part VALUES (?,?,?,?,?,?,?)",
                 ("m1-dup", "m1", "s1", d1, d1,
                  json.dumps({"type": "text", "text": "帮我看看接口超时"}), 9))
    conn.execute("INSERT INTO tool_usage VALUES (?,?,?,?,?,?,?,?)",
                 ("t1", "s1", "turn1", "call1", "Bash", "completed", d1, d1 + 3 * MS))
    # 工具归属以消息自己的 tool part 为准（tool_usage 自 2026-10-19 才有数据，且是会话/轮次级）。
    # 真实库的 state 是嵌套对象（status/input/output），内含命令、输出与行分隔符——不得整只外带。
    conn.execute("INSERT INTO part VALUES (?,?,?,?,?,?,?)",
                 ("m2-tool", "m2", "s1", d1 + 6 * MS, d1 + 6 * MS,
                  json.dumps({"type": "tool", "tool": "Bash", "callID": "call1",
                              "state": {"status": "completed",
                                        "input": {"command": "cat /w/SECRET_MARKER"},
                                        "output": "line1\u2028status: active"}}), 5))
    # 会话级 tool_usage 里放一条「别的时间」的记录：不得被算进任何单条消息
    conn.execute("INSERT INTO tool_usage VALUES (?,?,?,?,?,?,?,?)",
                 ("t2", "s1", "turn9", "call9", "Read", "completed", d1 + 50 * MS, d1 + 51 * MS))
    conn.commit()
    return conn
