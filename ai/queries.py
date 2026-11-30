"""搜索查询词生成（REQ-04）：从画像生成一组有区分度的搜索词。

输出示例：["AI技术总监", "大模型应用负责人", "Agent平台负责人", "FDE 交付", ...]
查询词存 data/queries.json（不写 config.yaml，避免覆盖用户注释），
支持按命中率周迭代（cli.py queries --refresh 重新生成）。
"""
import json
import os
from datetime import datetime
from pathlib import Path

from loguru import logger

from .client import chat_json

SYSTEM_PROMPT = """你是资深求职策略顾问。根据候选人的求职画像，生成一组用于招聘平台
「关键词搜索」的查询词，目标是用尽量少的查询覆盖其最匹配的岗位。

要求：
- 生成 10-15 条，每条 2-8 个字，是招聘平台上常见的职位名/方向词组合；
- 覆盖不同维度：核心方向词 × 职级词（总监/负责人/专家/架构师/合伙人）、
  技术栈词（大模型/Agent/RAG/算法/平台）、业务场景词（政务/教育/金融/企业服务）；
- 避免过于宽泛的词（如"技术"、"开发"），也避免过于长尾的整句；
- 结合画像里的目标职位与量化亮点，优先能搜到"对口且薪资合适"岗位的词；
- 只输出 JSON：{"queries": ["词1", "词2", ...]}，不要解释。"""


def queries_path(project_root: Path) -> Path:
    return project_root / "data" / "queries.json"


def load_queries(project_root: Path, cfg: dict) -> list:
    """读取查询词：data/queries.json 优先，其次 config.search.queries。"""
    p = queries_path(project_root)
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            qs = data.get("queries") or []
            if qs:
                return [str(q) for q in qs]
        except Exception as e:
            logger.warning(f"读取 queries.json 失败: {e}")
    return [str(q) for q in ((cfg.get("search") or {}).get("queries") or [])]


def generate_queries(profile: dict, existing: list = None) -> list:
    """调用 AI 生成查询词；失败时返回现有列表。"""
    user = json.dumps({"profile": profile, "existing_queries": existing or []},
                      ensure_ascii=False)
    try:
        res = chat_json(SYSTEM_PROMPT, user, temperature=0.5)
        qs = [str(q).strip() for q in (res.get("queries") or []) if str(q).strip()]
        # 去重保序，限制数量
        seen, out = set(), []
        for q in qs:
            if q not in seen:
                seen.add(q)
                out.append(q)
        return out[:15]
    except Exception as e:
        logger.warning(f"AI 生成查询词失败: {e}")
        return existing or []


def save_queries(project_root: Path, queries: list, meta: dict = None):
    p = queries_path(project_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {"queries": queries,
               "updated": datetime.now().isoformat(timespec="seconds"),
               "meta": meta or {}}
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    logger.info(f"已保存 {len(queries)} 条查询词 → {p}")
