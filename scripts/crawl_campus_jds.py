#!/usr/bin/env python3
"""
Career Atlas 每日国内校招 JD 自动抓取脚本
- 运行环境：GitHub Actions (每日北京时间 07:00 自动触发，也支持手动触发)
- 数据来源：国内大厂公开校招 ATS JSON 接口（字节跳动、腾讯、美团）
- 可选增强：若在 GitHub Secrets 配置了 DEEPSEEK_API_KEY，则自动调用 DeepSeek 复核岗位归类；
           未配置时自动启用内置规则分类器，保证流水线稳定产出。
"""

import json
import os
import re
import sys
from datetime import datetime, timezone, timedelta
from typing import Dict, List

import requests

OUT_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "live_jds.json",
)
BJ_TZ = timezone(timedelta(hours=8))

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
}

CAREER_RULES = [
    ("ai-pm", "AI 产品经理", r"ai\s*产品|大模型产品|aigc.*产品|智能体.*产品|算法产品"),
    ("product-manager", "产品经理", r"产品经理|产品策划|b端产品|c端产品|策略产品|商业化产品"),
    ("business-analyst", "商业分析 / 策略分析", r"商业分析|商分|策略分析|经营分析|数据分析师"),
    ("user-ops", "用户 / 增长运营", r"运营|增长|内容运营|产品运营|生态运营"),
    ("solution-sales", "大客户技术销售 / 解决方案销售", r"大客户销售|技术销售|客户经理|商务拓展|解决方案销售|\bbd\b"),
    ("overseas-sales", "海外销售 / 出海拓展", r"海外.*销售|出海|国际.*商务|海外.*拓展"),
    ("chip-sales", "芯片销售 / 市场拓展", r"芯片.*销售|半导体.*销售"),
    ("solutions-architect", "解决方案架构师", r"解决方案|售前|架构师|\bsa\b"),
    ("fae", "FAE 现场应用工程师", r"\bfae\b|现场应用|技术支持工程师"),
    ("embedded-eng", "嵌入式软件工程师", r"嵌入式|单片机|stm32|rtos|驱动开发|bsp|固件"),
    ("digital-ic", "数字 IC 设计工程师", r"数字ic|数字前端|rtl|verilog|芯片设计|soc设计"),
    ("ic-verif", "IC 验证工程师", r"ic验证|芯片验证|uvm|数字验证"),
    ("fpga-eng", "FPGA 开发工程师", r"\bfpga\b"),
    ("analog-ic", "模拟 IC 设计工程师", r"模拟ic|模拟芯片|模拟电路设计"),
    ("rf-ic", "射频 IC / 射频硬件工程师", r"射频|天线|\brf\b"),
    ("pcb-hw", "硬件开发工程师", r"硬件工程师|硬件开发|单板硬件|pcb"),
    ("ai-infra", "AI Infra 工程师", r"ai\s*infra|算力|推理加速|cuda|分布式训练|大模型系统"),
    ("llm-algo", "大模型算法工程师", r"大模型算法|llm|nlp|多模态|aigc.*算法|深度学习|机器学习|算法工程师"),
    ("cv-algo", "计算机视觉算法工程师", r"计算机视觉|视觉算法|图像算法|cv算法"),
    ("backend-dev", "后端开发工程师", r"后端|服务端|golang|java开发|c\+\+开发|系统开发"),
    ("frontend-dev", "前端开发工程师", r"前端|web开发|客户端|ios|android|鸿蒙"),
    ("qa-sdet", "测试开发工程师", r"测试开发|测开|质量保障|\bqa\b"),
    ("devops-sre", "运维 / SRE 工程师", r"运维|sre|云原生|基础设施"),
    ("sec-eng", "安全工程师", r"安全工程师|网络安全|信息安全|安全研究"),
    ("data-analyst", "数据开发 / 数据工程", r"数据研发|数据仓库|数仓|大数据开发"),
    ("tech-consulting", "科技咨询 / 行业顾问", r"咨询|顾问|战略分析"),
    ("pmo-delivery", "项目管理 / 交付经理", r"项目管理|pmo|项目经理|交付"),
]


def classify_career(title: str, desc: str = "") -> tuple:
    text = f"{title} {desc[:120]}".lower()
    for cid, cname, pat in CAREER_RULES:
        if re.search(pat, text, flags=re.I):
            return cid, cname
    return "backend-dev", "后端开发工程师"


def split_bullets(raw_text: str, max_items: int = 3) -> List[str]:
    if not raw_text:
        return []
    lines = re.split(r"[\r\n]+", raw_text)
    cleaned = []
    for ln in lines:
        s = re.sub(r"^[\s\d\.、\-•·（）\(\)]+", "", ln).strip()
        if len(s) >= 8:
            cleaned.append(s[:110] + ("..." if len(s) > 110 else ""))
        if len(cleaned) >= max_items:
            break
    return cleaned


def fetch_bytedance_campus(limit: int = 30) -> List[Dict]:
    results = []
    try:
        url = "https://jobs.bytedance.com/api/v1/search/job/posts"
        payload = {
            "keyword": "",
            "limit": limit,
            "offset": 0,
            "job_category_id_list": [],
            "location_code_list": [],
            "subject_id_list": [],
            "recruitment_id_list": [],
            "portal_type": 3,
            "portal_entrance": 1,
        }
        r = requests.post(
            url,
            json=payload,
            headers={
                **HEADERS,
                "Origin": "https://jobs.bytedance.com",
                "Referer": "https://jobs.bytedance.com/campus/position",
            },
            timeout=15,
        )
        r.raise_for_status()
        data = r.json()
        posts = (data.get("data") or {}).get("job_post_list") or []
        today = datetime.now(BJ_TZ).strftime("%Y-%m-%d")
        for p in posts:
            pid = str(p.get("id") or "").strip()
            title = (p.get("title") or "").strip()
            if not pid or not title:
                continue
            city = ((p.get("city_info") or {}).get("name")) or "国内多城市"
            desc = p.get("description") or ""
            req = p.get("requirement") or ""
            cid, cname = classify_career(title, desc)
            results.append(
                {
                    "jdId": f"BD-{pid[-5:]}",
                    "careerId": cid,
                    "careerName": cname,
                    "company": "字节跳动",
                    "title": title,
                    "city": city,
                    "url": f"https://jobs.bytedance.com/campus/position/{pid}/detail",
                    "responsibilities": split_bullets(desc, 3) or ["详见字节跳动校招原页岗位职责"],
                    "concreteRequirements": split_bullets(req, 3) or ["详见字节跳动校招原页任职要求"],
                    "crawledDate": today,
                }
            )
        print(f"[ByteDance] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[ByteDance] skipped due to error: {e}", file=sys.stderr)
    return results


def fetch_tencent_campus(limit: int = 25) -> List[Dict]:
    results = []
    try:
        url = "https://join.qq.com/api/v1/position/searchPosition"
        payload = {
            "projectIdList": [],
            "projectMappingIdList": [1, 2, 14],
            "keyword": "",
            "bgList": [],
            "workCountryType": 0,
            "workCityList": [],
            "recruitCityList": [],
            "positionFidList": [],
            "pageIndex": 1,
            "pageSize": limit,
        }
        r = requests.post(
            url,
            json=payload,
            headers={
                **HEADERS,
                "Origin": "https://join.qq.com",
                "Referer": "https://join.qq.com/post.html",
            },
            timeout=15,
        )
        r.raise_for_status()
        data = r.json()
        posts = (data.get("data") or {}).get("positionList") or []
        today = datetime.now(BJ_TZ).strftime("%Y-%m-%d")
        for p in posts:
            pid = str(p.get("postId") or "").strip()
            title = (p.get("positionTitle") or "").strip()
            if not pid or not title:
                continue
            cities = p.get("workCities") or ""
            city = cities if isinstance(cities, str) and cities else "深圳/国内多城市"
            cid, cname = classify_career(title, p.get("positionFamily") or "")
            results.append(
                {
                    "jdId": f"TX-{pid[-5:]}",
                    "careerId": cid,
                    "careerName": cname,
                    "company": "腾讯",
                    "title": title,
                    "city": city[:24],
                    "url": f"https://join.qq.com/post_detail.html?postid={pid}",
                    "responsibilities": [
                        f"所属方向：{p.get('positionFamily') or '校招岗位'}，详见腾讯校招原页职责说明"
                    ],
                    "concreteRequirements": [
                        f"招聘项目：{p.get('projectName') or '腾讯校园招聘'}，面向海内外应届毕业生/实习生"
                    ],
                    "crawledDate": today,
                }
            )
        print(f"[Tencent] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[Tencent] skipped due to error: {e}", file=sys.stderr)
    return results


def fetch_meituan_campus(limit: int = 25) -> List[Dict]:
    results = []
    try:
        url = "https://zhaopin.meituan.com/api/official/job/getJobList"
        payload = {
            "page": {"pageNo": 1, "pageSize": limit},
            "jobShareType": "1",
            "keywords": "",
            "cityList": [],
            "department": [],
            "jfJgList": [],
            "jobType": [{"code": "2", "subCode": []}],
            "u_query_id": "",
            "r_query_id": "",
        }
        r = requests.post(
            url,
            json=payload,
            headers={
                **HEADERS,
                "Origin": "https://zhaopin.meituan.com",
                "Referer": "https://zhaopin.meituan.com/web/campus",
            },
            timeout=15,
        )
        r.raise_for_status()
        data = r.json()
        posts = (data.get("data") or {}).get("list") or []
        today = datetime.now(BJ_TZ).strftime("%Y-%m-%d")
        for p in posts:
            pid = str(p.get("jobUnionId") or "").strip()
            title = (p.get("name") or "").strip()
            if not pid or not title:
                continue
            city_list = p.get("cityList") or []
            city = (
                "、".join([c.get("name", "") for c in city_list[:2] if isinstance(c, dict)])
                or "北京/上海/成都"
            )
            desc = p.get("jobDuty") or ""
            req = p.get("jobRequirement") or ""
            cid, cname = classify_career(title, desc)
            results.append(
                {
                    "jdId": f"MT-{pid[-5:]}",
                    "careerId": cid,
                    "careerName": cname,
                    "company": "美团",
                    "title": title,
                    "city": city,
                    "url": f"https://zhaopin.meituan.com/web/position/detail?jobUnionId={pid}&highlightIdentifier=campus",
                    "responsibilities": split_bullets(desc, 3) or ["详见美团校招原页岗位职责"],
                    "concreteRequirements": split_bullets(req, 3) or ["详见美团校招原页任职要求"],
                    "crawledDate": today,
                }
            )
        print(f"[Meituan] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[Meituan] skipped due to error: {e}", file=sys.stderr)
    return results


def optional_deepseek_refine(jds: List[Dict]) -> List[Dict]:
    api_key = (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    if not api_key or not jds:
        return jds
    try:
        sample = [
            {"idx": i, "company": j["company"], "title": j["title"], "cur": j["careerId"]}
            for i, j in enumerate(jds[:25])
        ]
        valid_ids = [r[0] for r in CAREER_RULES]
        prompt = (
            '以下是今天抓取的国内校招岗位，请核对每个岗位的 careerId 是否准确，'
            '仅从允许列表中选择最匹配的一个，返回纯 JSON 数组：[{"idx":0,"careerId":"..."}]。\n'
            f"允许的 careerId：{', '.join(valid_ids)}\n"
            f"岗位列表：{json.dumps(sample, ensure_ascii=False)}"
        )
        resp = requests.post(
            "https://api.deepseek.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": "deepseek-chat",
                "temperature": 0.1,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=25,
        )
        if resp.ok:
            content = resp.json()["choices"][0]["message"]["content"].strip()
            content = re.sub(r"^```json\s*|```$", "", content, flags=re.I).strip()
            updates = json.loads(content)
            id_to_name = {r[0]: r[1] for r in CAREER_RULES}
            for u in updates:
                i = u.get("idx")
                cid = u.get("careerId")
                if isinstance(i, int) and 0 <= i < len(jds) and cid in id_to_name:
                    jds[i]["careerId"] = cid
                    jds[i]["careerName"] = id_to_name[cid]
            print("[DeepSeek] refined careerId classifications successfully")
    except Exception as e:
        print(f"[DeepSeek] optional refinement skipped: {e}", file=sys.stderr)
    return jds


def main():
    all_jds: List[Dict] = []
    sources: List[str] = []

    for name, fn in [
        ("字节跳动", fetch_bytedance_campus),
        ("腾讯", fetch_tencent_campus),
        ("美团", fetch_meituan_campus),
    ]:
        items = fn()
        if items:
            all_jds.extend(items)
            sources.append(name)

    if not all_jds:
        print("No live JDs fetched today; keeping existing data/live_jds.json untouched.")
        return

    all_jds = optional_deepseek_refine(all_jds)

    deduped = []
    seen = set()
    for j in all_jds:
        u = j.get("url") or f"{j['company']}_{j['title']}"
        if u in seen:
            continue
        seen.add(u)
        deduped.append(j)

    payload = {
        "updatedAt": datetime.now(BJ_TZ).strftime("%Y-%m-%d %H:%M"),
        "sources": sources,
        "count": len(deduped),
        "jds": deduped[:80],
    }

    os.makedirs(os.path.dirname(OUT_FILE), exist_ok=True)
    with open(OUT_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"Saved {len(payload['jds'])} live campus JDs to {OUT_FILE}")


if __name__ == "__main__":
    main()
