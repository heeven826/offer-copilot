"""搜索页接口校准（只读）：抓 /web/geek/job 搜索结果的 API 结构。

用法：.venv/Scripts/python.exe tools/calibrate_search.py
"""
import json
import sys
import time
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import yaml
from boss_browser.browser import BossBrowser

QUERY = "AI技术总监"
CITY = "101010100"


def main():
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    b = BossBrowser(cfg, ROOT)
    tab = b.connect()

    tab.listen.start("zhipin.com/wapi")
    url = f"https://www.zhipin.com/web/geek/job?query={quote(QUERY)}&city={CITY}"
    print("打开搜索页:", url)
    tab.get(url)
    time.sleep(6)

    hits = {}
    for packet in tab.listen.steps(timeout=12):
        u = packet.url.split("?")[0]
        if "search" not in u and "job" not in u:
            continue
        try:
            body = packet.response.body
        except Exception:
            continue
        s = json.dumps(body, ensure_ascii=False)
        if "salaryDesc" in s or "jobName" in s:
            hits[u] = body
    tab.listen.stop()

    out = ROOT / "samples" / "search_api_calib.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({k: v for k, v in hits.items()}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    print(f"\n命中接口 {len(hits)} 个，已存 {out}")
    for u, body in hits.items():
        zp = (body or {}).get("zpData") or {}
        lst = zp.get("jobList") or zp.get("list") or []
        print(f"\n--- {u}\n    zpData keys: {list(zp.keys())[:12]}\n    职位数: {len(lst)}")
        if lst:
            j = lst[0]
            print("    首条字段:", ", ".join(list(j.keys())[:22]))
            for k in ("jobName", "salaryDesc", "encryptJobId", "bossName", "bossTitle",
                      "brandName", "cityName", "jobExperience", "skills", "securityId"):
                if k in j:
                    print(f"      {k} = {str(j[k])[:50]}")


if __name__ == "__main__":
    main()
