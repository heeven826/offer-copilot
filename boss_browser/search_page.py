"""关键词搜索采集（REQ-04，2026-11-30 实测校准）。

实测结论：
- 搜索页 URL：/web/geek/job?query=<词>&city=<城市代码>&page=<页码>（page 参数有效）
- 数据接口：POST /wapi/zpgeek/search/joblist.json，返回明文 jobList
  字段与期望页一致（salaryDesc/encryptJobId/bossName/brandName/securityId…）

策略：打开搜索页并监听接口（共享 api_stream），不解析 DOM；
监听生命周期按"一批查询"管理，避免每词 attach/detach。
"""
from urllib.parse import quote

from loguru import logger

from .api_stream import capture_joblist, dedupe_jobs, log_capture
from .human import sleep_range
from .risk import check_risk

SEARCH_API = "/wapi/zpgeek/search/joblist.json"
SEARCH_BASE = "https://www.zhipin.com/web/geek/job"


def search_url(query: str, city: str, page: int = 1) -> str:
    return f"{SEARCH_BASE}?query={quote(query)}&city={city}&page={page}"


class SearchNavigator:
    def __init__(self, tab, cfg: dict):
        self.tab = tab
        self.cfg = cfg

    def collect_many(self, queries: list, pages: int = 1, limit: int = None):
        """按一批查询词采集，逐条 yield (query, raws)。

        - 监听只 start/stop 一次（一批查询共用）
        - 每个查询前 clear 队列，避免上一查询的残留包
        - 查询之间的间隔只在"还有下一条"时等待
        - 跨查询按 encryptJobId 去重（同一职位常被多个词搜到）
        """
        s = self.cfg.get("search") or {}
        city = s.get("city", "100010000")
        interval = s.get("query_interval", [90, 180])
        queries = queries[:limit] if limit else queries
        seen = set()
        self.tab.listen.start(SEARCH_API)
        try:
            for i, q in enumerate(queries):
                raws = []
                for page in range(1, pages + 1):
                    try:
                        self.tab.listen.clear()
                    except Exception:
                        pass
                    logger.info(f"搜索[{q}] 第{page}页")
                    self.tab.get(search_url(q, city, page))
                    check_risk(self.tab)
                    jobs, _, has_more = capture_joblist(self.tab)
                    log_capture(f"搜索[{q}]", len(jobs), page, has_more)
                    if not jobs:
                        break
                    for j in jobs:
                        jid = j.get("encryptJobId")
                        if jid and jid not in seen:
                            seen.add(jid)
                            j["_source_query"] = q
                            raws.append(j)
                    if not has_more:
                        break
                logger.info(f"搜索[{q}] 新增 {len(raws)} 个职位 "
                            f"({i + 1}/{len(queries)})")
                yield q, raws
                if i < len(queries) - 1:
                    # R37-3：批量采集时给出等待提示（间隔可在 config.search.query_interval 调）
                    logger.info(f"等待 {interval[0]}~{interval[1]}s 后执行第 {i + 2}/{len(queries)} 个查询"
                                "（config.search.query_interval 可调，[0,0] 关闭等待）")
                    sleep_range(*interval, "查询间隔")
        finally:
            try:
                self.tab.listen.stop()
            except Exception:
                pass

    def collect(self, query: str, pages: int = 1) -> list:
        """单查询便捷入口（内部走 collect_many）。"""
        for _, raws in self.collect_many([query], pages=pages):
            return raws
        return []
