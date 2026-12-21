#!/usr/bin/env python3
"""
Career Atlas 每日国内校招 JD 全动态自动抓取脚本 (v2 - 多企业覆盖)
- 运行环境：GitHub Actions (每日北京时间 07:00 自动触发，支持手动触发)
- 覆盖国内校招企业：美团、腾讯、字节跳动、小米、百度（单源异常隔离，互不影响）
- 可选增强：若配置 DEEPSEEK_API_KEY，自动调用 DeepSeek 复核岗位归类
"""

import json
import os
import re
import sys
import time
from datetime import datetime, timezone, timedelta
from typing import Dict, List
from urllib.parse import unquote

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
    ("product-manager", "产品经理", r"产品经理|产品策划|b端产品|c端产品|策略产品|商业化产品|产品"),
    ("business-analyst", "商业分析 / 策略分析", r"商业分析|商分|策略分析|经营分析|数据分析师|商业化"),
    ("user-ops", "用户 / 增长运营", r"运营|增长|内容运营|产品运营|生态运营|市场"),
    ("solution-sales", "大客户技术销售 / 解决方案销售", r"大客户销售|技术销售|客户经理|商务拓展|解决方案销售|\bbd\b|销售"),
    ("overseas-sales", "海外销售 / 出海拓展", r"海外.*销售|出海|国际.*商务|海外.*拓展|国际化"),
    ("chip-sales", "芯片销售 / 市场拓展", r"芯片.*销售|半导体.*销售"),
    ("solutions-architect", "解决方案架构师", r"解决方案|售前|架构师|\bsa\b"),
    ("fae", "FAE 现场应用工程师", r"\bfae\b|现场应用|技术支持工程师"),
    ("embedded-eng", "嵌入式软件工程师", r"嵌入式|单片机|stm32|rtos|驱动开发|bsp|固件|底层软件|车控"),
    ("digital-ic", "数字 IC 设计工程师", r"数字ic|数字前端|rtl|verilog|芯片设计|soc设计|芯片"),
    ("ic-verif", "IC 验证工程师", r"ic验证|芯片验证|uvm|数字验证"),
    ("fpga-eng", "FPGA 开发工程师", r"\bfpga\b"),
    ("analog-ic", "模拟 IC 设计工程师", r"模拟ic|模拟芯片|模拟电路设计"),
    ("rf-ic", "射频 IC / 射频硬件工程师", r"射频|天线|\brf\b"),
    ("pcb-hw", "硬件开发工程师", r"硬件工程师|硬件开发|单板硬件|pcb|结构|电源|电子工程"),
    ("ai-infra", "AI Infra 工程师", r"ai\s*infra|算力|推理加速|cuda|分布式训练|大模型系统|引擎"),
    ("llm-algo", "大模型算法工程师", r"大模型算法|llm|nlp|多模态|aigc.*算法|深度学习|机器学习|算法"),
    ("cv-algo", "计算机视觉算法工程师", r"计算机视觉|视觉算法|图像算法|cv算法|感知"),
    ("backend-dev", "后端开发工程师", r"后端|服务端|golang|java|c\+\+|系统开发|全栈|研发|开发"),
    ("frontend-dev", "前端开发工程师", r"前端|web|客户端|ios|android|鸿蒙|flutter"),
    ("qa-sdet", "测试开发工程师", r"测试开发|测开|质量保障|\bqa\b|测试"),
    ("devops-sre", "运维 / SRE 工程师", r"运维|sre|云原生|基础设施|平台工程"),
    ("sec-eng", "安全工程师", r"安全工程师|网络安全|信息安全|安全研究|安全"),
    ("data-analyst", "数据开发 / 数据工程", r"数据研发|数据仓库|数仓|大数据|数据工程"),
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
    if not raw_text or not isinstance(raw_text, str):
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


def fetch_meituan_campus(limit: int = 40) -> List[Dict]:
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
            if not isinstance(p, dict):
                continue
            pid = str(p.get("jobUnionId") or "").strip()
            title = str(p.get("name") or "").strip()
            if not pid or not title:
                continue
            city_list = p.get("cityList") or []
            city = (
                "、".join([str(c.get("name", "")) for c in city_list[:2] if isinstance(c, dict)])
                or "北京/上海/成都"
            )
            desc = str(p.get("jobDuty") or "")
            req = str(p.get("jobRequirement") or "")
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


def fetch_tencent_campus(limit: int = 35) -> List[Dict]:
    results = []
    try:
        ts = int(time.time() * 1000)
        url = f"https://join.qq.com/api/v1/position/searchPosition?timestamp={ts}"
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
        body = r.json()
        data_node = body.get("data") if isinstance(body, dict) else None
        posts = data_node.get("positionList") if isinstance(data_node, dict) else []
        if not isinstance(posts, list):
            posts = []
        today = datetime.now(BJ_TZ).strftime("%Y-%m-%d")
        for p in posts:
            if not isinstance(p, dict):
                continue
            pid = str(p.get("postId") or "").strip()
            title = str(p.get("positionTitle") or "").strip()
            if not pid or not title:
                continue
            raw_cities = p.get("workCities")
            if isinstance(raw_cities, list):
                city = "、".join([str(x) for x in raw_cities[:3]]) or "深圳/国内多城市"
            elif isinstance(raw_cities, str) and raw_cities.strip():
                city = raw_cities.strip()[:24]
            else:
                city = "深圳/国内多城市"
            fam = str(p.get("positionFamily") or "校招岗位")
            proj = str(p.get("projectName") or "腾讯校园招聘")
            cid, cname = classify_career(title, fam)
            results.append(
                {
                    "jdId": f"TX-{pid[-5:]}",
                    "careerId": cid,
                    "careerName": cname,
                    "company": "腾讯",
                    "title": title,
                    "city": city,
                    "url": f"https://join.qq.com/post_detail.html?postid={pid}",
                    "responsibilities": [f"所属方向：{fam}，详见腾讯校招原页岗位职责"],
                    "concreteRequirements": [f"招聘项目：{proj}，面向海内外高校应届生/实习生"],
                    "crawledDate": today,
                }
            )
        print(f"[Tencent] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[Tencent] skipped due to error: {e}", file=sys.stderr)
    return results


def fetch_bytedance_campus(limit: int = 35) -> List[Dict]:
    results = []
    try:
        sess = requests.Session()
        base_headers = {
            **HEADERS,
            "Origin": "https://jobs.bytedance.com",
            "Referer": "https://jobs.bytedance.com/campus/position",
            "website-path": "campus",
        }
        # Step 1: Acquire CSRF token cookie
        tk_resp = sess.post(
            "https://jobs.bytedance.com/api/v1/csrf/token",
            json={"portal_entrance": 1},
            headers=base_headers,
            timeout=12,
        )
        csrf_token = ""
        if tk_resp.ok:
            try:
                csrf_token = (tk_resp.json().get("data") or {}).get("token") or ""
            except Exception:
                pass
        if not csrf_token:
            csrf_token = unquote(sess.cookies.get("atsx-csrf-token", ""))

        req_headers = {**base_headers}
        if csrf_token:
            req_headers["x-csrf-token"] = csrf_token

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
        r = sess.post(url, json=payload, headers=req_headers, timeout=15)
        r.raise_for_status()
        data = r.json()
        posts = (data.get("data") or {}).get("job_post_list") or []
        today = datetime.now(BJ_TZ).strftime("%Y-%m-%d")
        for p in posts:
            if not isinstance(p, dict):
                continue
            pid = str(p.get("id") or "").strip()
            title = str(p.get("title") or "").strip()
            if not pid or not title:
                continue
            city = str((p.get("city_info") or {}).get("name") or "国内多城市")
            desc = str(p.get("description") or "")
            req = str(p.get("requirement") or "")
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


def fetch_xiaomi_campus(limit: int = 30) -> List[Dict]:
    results = []
    try:
        url = "https://hr.xiaomi.com/api/campus/position/positionList"
        r = requests.get(
            url,
            params={"page": 1, "limit": limit, "keyword": ""},
            headers={**HEADERS, "Referer": "https://hr.xiaomi.com/website/campus.html"},
            timeout=15,
        )
        r.raise_for_status()
        body = r.json()
        data_node = body.get("data") if isinstance(body, dict) else None
        posts = (
            data_node.get("list")
            if isinstance(data_node, dict) and isinstance(data_node.get("list"), list)
            else (data_node if isinstance(data_node, list) else [])
        )
        today = datetime.now(BJ_TZ).strftime("%Y-%m-%d")
        for p in posts:
            if not isinstance(p, dict):
                continue
            pid = str(p.get("id") or p.get("postId") or "").strip()
            title = str(p.get("name") or p.get("postName") or "").strip()
            if not pid or not title:
                continue
            city = str(p.get("cityName") or p.get("workPlace") or "北京/武汉/南京/深圳")[:24]
            desc = str(p.get("duty") or p.get("description") or "")
            req = str(p.get("requirement") or "")
            cid, cname = classify_career(title, desc)
            results.append(
                {
                    "jdId": f"XM-{pid[-5:]}",
                    "careerId": cid,
                    "careerName": cname,
                    "company": "小米",
                    "title": title,
                    "city": city,
                    "url": "https://hr.xiaomi.com/website/campus.html",
                    "responsibilities": split_bullets(desc, 3) or ["详见小米校招官网岗位职责"],
                    "concreteRequirements": split_bullets(req, 3) or ["详见小米校招官网任职要求"],
                    "crawledDate": today,
                }
            )
        print(f"[Xiaomi] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[Xiaomi] skipped due to error: {e}", file=sys.stderr)
    return results


def fetch_baidu_campus(limit: int = 30) -> List[Dict]:
    results = []
    try:
        url = "https://talent.baidu.com/httservice/getPostListNew"
        payload = {
            "recruitType": "GRADUATE",
            "pageSize": limit,
            "curPage": 1,
            "keyWord": "",
            "projectType": "",
        }
        r = requests.post(
            url,
            data=payload,
            headers={**HEADERS, "Origin": "https://talent.baidu.com", "Referer": "https://talent.baidu.com/jobs/"},
            timeout=15,
        )
        r.raise_for_status()
        body = r.json()
        data_node = body.get("data") if isinstance(body, dict) else None
        posts = data_node.get("list") if isinstance(data_node, dict) and isinstance(data_node.get("list"), list) else []
        today = datetime.now(BJ_TZ).strftime("%Y-%m-%d")
        for p in posts:
            if not isinstance(p, dict):
                continue
            pid = str(p.get("postId") or "").strip()
            title = str(p.get("name") or "").strip()
            if not pid or not title:
                continue
            city = str(p.get("workPlace") or "北京/上海/深圳")[:24]
            desc = str(p.get("workContent") or "")
            req = str(p.get("serviceCondition") or "")
            cid, cname = classify_career(title, desc)
            results.append(
                {
                    "jdId": f"DU-{pid[-5:]}",
                    "careerId": cid,
                    "careerName": cname,
                    "company": "百度",
                    "title": title,
                    "city": city,
                    "url": f"https://talent.baidu.com/jobs/detail/GRADUATE/{pid}",
                    "responsibilities": split_bullets(desc, 3) or ["详见百度校招原页岗位职责"],
                    "concreteRequirements": split_bullets(req, 3) or ["详见百度校招原页任职要求"],
                    "crawledDate": today,
                }
            )
        print(f"[Baidu] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[Baidu] skipped due to error: {e}", file=sys.stderr)
    return results


def optional_deepseek_refine(jds: List[Dict]) -> List[Dict]:
    api_key = (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    if not api_key or not jds:
        return jds
    try:
        sample = [
            {"idx": i, "company": j["company"], "title": j["title"], "cur": j["careerId"]}
            for i, j in enumerate(jds[:30])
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
        ("美团", fetch_meituan_campus),
        ("腾讯", fetch_tencent_campus),
        ("字节跳动", fetch_bytedance_campus),
        ("小米", fetch_xiaomi_campus),
        ("百度", fetch_baidu_campus),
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
        "jds": deduped[:180],
    }

    os.makedirs(os.path.dirname(OUT_FILE), exist_ok=True)
    with open(OUT_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"Saved {len(payload['jds'])} live campus JDs from {sources} to {OUT_FILE}")


if __name__ == "__main__":
    main()
