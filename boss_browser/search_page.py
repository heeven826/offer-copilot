"""关键词搜索采集（REQ-04，2026-11-30 实测校准）。

实测结论：
- 搜索页 URL：/web/geek/job?query=<词>&city=<城市代码>&page=<页码>（page 参数有效）
- 数据接口：POST /wapi/zpgeek/search/joblist.json，返回明文 jobList
  字段与期望页一致（salaryDesc/encryptJobId/bossName/brandName/securityId…）
- 每页 15 条，hasMore 指示是否还有更多

策略：打开搜索页并监听接口（与期望页同一套路），不解析 DOM。
"""
from urllib.parse import quote

from loguru import logger

from .human import sleep_range
from .risk import check_risk

SEARCH_API = "/wapi/zpgeek/search/joblist.json"
SEARCH_BASE = "https://www.zhipin.com/web/geek/job"


class SearchNavigator:
    def __init__(self, tab, cfg: dict):
        self.tab = tab
        self.cfg = cfg
        self._listening = False

    def start(self):
        if not self._listening:
            self.tab.listen.start(SEARCH_API)
            self._listening = True

    def close(self):
        if self._listening:
            try:
                self.tab.listen.stop()
            except Exception:
                pass
            self._listening = False

    def _capture(self, timeout: float = 8) -> tuple:
        """取一包搜索结果 → (jobList, hasMore)。"""
        for packet in self.tab.listen.steps(timeout=timeout):
            try:
                zp = (packet.response.body or {}).get("zpData") or {}
                jobs = zp.get("jobList") or []
                if jobs:
                    return jobs, bool(zp.get("hasMore"))
            except Exception:
                continue
        return [], False

    def collect(self, query: str, pages: int = 1) -> list:
        """采集单个查询词的结果（原始 dict 列表，按 encryptJobId 去重）。"""
        city = (self.cfg.get("search") or {}).get("city", "100010000")
        interval = (self.cfg.get("search") or {}).get("query_interval", [90, 180])
        self.start()
        collected, seen = [], set()
        try:
            for page in range(1, pages + 1):
                url = f"{SEARCH_BASE}?query={quote(query)}&city={city}&page={page}"
                logger.info(f"搜索[{query}] 第{page}页")
                self.tab.get(url)
                check_risk(self.tab)
                sleep_range(2.5, 4.5, "等待搜索结果")
                jobs, has_more = self._capture()
                if not jobs:
                    logger.warning(f"搜索[{query}] 第{page}页未捕获到数据")
                    break
                for j in jobs:
                    jid = j.get("encryptJobId")
                    if jid and jid not in seen:
                        seen.add(jid)
                        j["_source_query"] = query
                        collected.append(j)
                if not has_more or page >= pages:
                    break
                sleep_range(*interval, "查询翻页间隔")
        finally:
            self.close()
        logger.info(f"搜索[{query}] 共采集 {len(collected)} 个职位")
        return collected
