"""列表接口的共享抓包层（REQ-04 清理）。

期望页与搜索页共用同一数据契约（zpData.jobList + hasMore），
解析/超时/页码提取只应有这一份实现；两个 Navigator 只负责"怎么打开页面"。
"""
import re

from loguru import logger


def capture_joblist(tab, timeout: float = 8, default_page: int = 1) -> tuple:
    """从监听队列取一包职位列表 → (jobs, page_no, has_more)。超时返回 ([], page, False)。"""
    for packet in tab.listen.steps(timeout=timeout):
        try:
            zp = (packet.response.body or {}).get("zpData") or {}
            jobs = zp.get("jobList") or []
        except Exception:
            continue
        if not jobs:
            continue
        m = re.search(r"[?&]page=(\d+)", packet.url or "")
        return jobs, (int(m.group(1)) if m else default_page), bool(zp.get("hasMore"))
    return [], default_page, False


def dedupe_jobs(raws: list, key: str = "encryptJobId") -> list:
    """按职位 id 去重（保序）。"""
    out, seen = [], set()
    for r in raws:
        jid = r.get(key)
        if jid and jid not in seen:
            seen.add(jid)
            out.append(r)
    return out


def log_capture(source: str, count: int, page: int = 0, has_more: bool = False):
    if count:
        logger.info(f"{source} 捕获: {count} 个职位 (第{page}页, hasMore={has_more})")
    else:
        logger.warning(f"{source} 未捕获到职位数据")
