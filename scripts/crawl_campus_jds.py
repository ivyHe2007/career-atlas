#!/usr/bin/env python3
"""
Career Atlas 每日国内校招 JD 全行业全量动态抓取脚本 (v3)
- 运行环境：GitHub Actions (每日北京时间 07:00 自动触发，支持手动触发)
- 覆盖 7 大行业板块对应的 19 家国内核心校招企业（单源异常隔离，互不影响）
- 深度分页抓取（每厂最高抓取 300~400 条，总上限 2500 条）
- 严格对齐前端全部 62 个职业星图 careerId（彻底修复旧版仅映射 27 个且存在 ID 不匹配导致的 0 JD 问题）
"""

import json
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional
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
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
}

# ==============================================================================
# 全部 62 个 Career Atlas 职业 ID 精确映射规则（按“从专精到通用”优先级排列）
# 每一个 ID 均与 index.html 中的 CAREERS 100% 严格一致
# ==============================================================================
CAREER_RULES = [
    # --- 1. 半导体与芯片（专精细分优先）---
    ("ic-dft", "DFT 可测性设计工程师", r"\bdft\b|可测性设计|扫描链|atpg|mbist"),
    ("ic-backend", "数字 IC 后端实现工程师", r"数字.*后端|物理设计|后端实现|布局布线|apr|pr工程师|静态时序|\bsta\b|综合.*后端"),
    ("analog-layout", "模拟版图设计工程师", r"版图|layout|掩膜"),
    ("eda-algo", "EDA 算法研发工程师", r"\beda\b|电子设计自动化|寄生参数|仿真器开发"),
    ("ic-verif", "IC 验证工程师", r"ic验证|芯片验证|数字验证|\buvm\b|soc验证|验证工程师.*芯片|芯片.*验证"),
    ("rf-ic", "射频 IC 设计工程师", r"射频ic|rfic|射频芯片|毫米波芯片"),
    ("analog-ic", "模拟 IC 设计工程师", r"模拟ic|模拟芯片|模拟电路设计|电源管理芯片|pmic|serdes|adc|dac|pll"),
    ("fpga-eng", "FPGA 逻辑开发工程师", r"\bfpga\b|原型验证|可编程逻辑"),
    ("ic-test-pe", "芯片测试与产品工程师 (ATE/PE)", r"\bate\b|芯片测试|晶圆测试|封装测试|失效分析|\bfa\b|良率|产品工程师.*芯片|pe工程师"),
    ("process-eng", "工艺工程师", r"工艺工程师|晶圆工艺|半导体工艺|光刻|刻蚀|薄膜|制程工艺|工艺研发|工艺整合|pie"),
    ("equip-eng", "设备工程师", r"设备工程师|半导体设备|机台维护|厂务|装备研发"),
    ("digital-ic", "数字 IC 设计工程师", r"数字ic|数字前端|\brtl\b|verilog|systemverilog|soc设计|芯片设计|芯片架构|微架构|cpu设计|gpu设计|npu设计|asic"),

    # --- 2. 通信、射频、光通信与单板硬件 ---
    ("optical-comm", "光通信与光模块工程师", r"光通信|光模块|光电|光器件|光学设计|光学工程师|光纤|激光器"),
    ("rf-antenna", "射频与天线工程师", r"射频|天线|\brf\b|微波|电磁兼容|\bemc\b|无源器件"),
    ("comm-protocol", "通信协议栈开发工程师", r"协议栈|5g协议|6g协议|核心网协议|基站软件|物理层软件|lte|nr协议|无线协议"),
    ("comm-eng", "通信工程师", r"通信算法|基带|无线通信|信号处理|\bdsp\b|通信系统|信道编码|通信工程师"),
    ("hw-circuit", "单板硬件电路工程师", r"单板|硬件电路|硬件开发|硬件工程师|\bpcb\b|原理图|信号完整性|\bsi/pi\b|电源硬件|电路设计|硬件测试|电子硬件"),

    # --- 3. 智驾、低空机器人与新能源汽车 ---
    ("ad-perception", "自动驾驶感知算法工程师", r"自动驾驶.*感知|智驾.*感知|感知算法|激光雷达|lidar|点云|多传感器融合|bev|occupancy"),
    ("ad-pnc", "自动驾驶规控算法工程师 (PnC)", r"规控|规划控制|决策规划|\bpnc\b|轨迹规划|自动驾驶.*控制|智驾.*规划"),
    ("bms-auto", "新能源三电与 BMS 工程师", r"\bbms\b|三电|动力电池|电驱|电控|电池管理|电机控制|新能源汽车|整车控制|\bvcu\b|底盘控制"),
    ("robotics-algo", "机器人算法工程师", r"机器人算法|具身智能|\bslam\b|导航算法|机械臂算法|人形机器人|强化学习.*机器人"),
    ("motion-control", "运动控制工程师", r"运动控制|伺服控制|飞控|飞行控制|控制算法|pid控制|动力学控制|云台控制"),
    ("robotics-sys", "机器人系统工程师", r"机器人系统|整机系统|机电一体化|无人机系统|ros2|机器人开发"),
    ("embedded-eng", "嵌入式工程师", r"嵌入式|单片机|stm32|rtos|驱动开发|\bbsp\b|固件|firmware|底层软件|车控|mcu|linux内核|内核开发|操作系统开发"),

    # --- 4. 能源、电力电子、自动化与工业软件 ---
    ("power-elec", "电力电子工程师", r"电力电子|逆变器|变流器|开关电源|功率器件|igbt|sic|储能硬件|充电桩|电源研发"),
    ("electrical-eng", "电气工程师", r"电气工程师|电气设计|强电|配电|高压|电网|电机设计|电磁设计|结构工程师|热设计"),
    ("automation-eng", "自动化工程师", r"自动化|plc|工业控制|工控|智能制造|产线自动化|仪器仪表|测控"),
    ("industrial-sw", "工业软件工程师", r"工业软件|cad|cae|cam|mes|仿真软件|数字孪生|图形学引擎"),

    # --- 5. AI 与前沿算法 ---
    ("ai-compiler", "AI 编译器工程师", r"ai编译器|编译器|mlir|tvm|triton|算子开发|算子优化|图编译"),
    ("inference-opt", "推理优化工程师", r"推理优化|推理加速|模型压缩|量化部署|tensorrt|vllm|端侧部署|推理引擎"),
    ("ai-infra", "AI Infra 工程师", r"ai\s*infra|大模型基础架构|训练框架|分布式训练|算力集群|cuda|高性能计算|hpc|机器学习系统|mlsys|智算"),
    ("agent-dev", "AI Agent / AI 应用开发工程师", r"agent|智能体|rag|大模型应用|ai应用开发|llm应用|prompt工程|多智能体"),
    ("llm-algo", "大模型算法工程师", r"大模型|llm|nlp|自然语言|多模态|aigc|预训练|后训练|对齐|rlhf|生成式ai|语音算法|搜索推荐大模型"),
    ("cv-eng", "计算机视觉工程师", r"计算机视觉|视觉算法|图像算法|\bcv\b|ocr|目标检测|视频理解|三维重建|渲染|图形算法"),
    ("ml-eng", "机器学习工程师", r"机器学习|推荐算法|搜广推|搜索算法|广告算法|风控算法|策略算法|数据挖掘|运筹优化|算法工程师"),
    ("academic-researcher", "科研人员与高校深造方向", r"研究员|科学家|博士后|前沿研究|实验室研究|research\s*scientist"),

    # --- 6. 软件工程、云计算、多媒体与安全 ---
    ("audio-video", "音视频开发工程师", r"音视频|编解码|webrtc|ffmpeg|流媒体|多媒体|图像处理开发|音频开发"),
    ("sec-eng", "网络安全与攻防工程师", r"安全工程师|网络安全|信息安全|安全研究|攻防|渗透|隐私保护|安全研发|风控安全|ai安全"),
    ("sre-devops", "运维与 SRE 工程师", r"运维|\bsre\b|devops|可靠性|自动化运维|基础设施运维|系统运维"),
    ("cloud-eng", "云计算工程师", r"云计算|云原生|kubernetes|k8s|虚拟化|容器|分布式存储|云平台|云架构研发|基础设施研发"),
    ("network-eng", "网络工程师", r"网络工程师|数通|网络研发|网络架构|sdn|网络协议|路由交换|cdn"),
    ("data-eng", "大数据与数据研发工程师", r"数据研发|数据仓库|数仓|大数据|数据工程|数据开发|etl|spark|flink|数据平台"),
    ("sdet-qa", "测试开发工程师 (SDET)", r"测试开发|测开|质量保障|\bqa\b|软件测试|自动化测试|测试工程师"),
    ("mobile-dev", "移动端开发工程师", r"移动端|客户端|\bios\b|android|安卓|鸿蒙|harmonyos|flutter|react\s*native"),
    ("frontend-dev", "前端开发工程师", r"前端|web前端|web开发|小程序开发|可视化开发|nodejs"),
    ("fintech-dev", "金融科技研发工程师", r"金融科技|支付系统|清结算|交易系统|银行研发|证券研发|资管系统"),
    ("quant-research", "量化研究员", r"量化|quant|金融工程|衍生品定价|高频交易|策略研究.*金融"),

    # --- 7. 产品、设计与用户研究 ---
    ("ai-pm", "AI 产品经理", r"ai\s*产品|大模型产品|aigc.*产品|智能体.*产品|算法产品|智能硬件产品"),
    ("user-research", "用户研究员", r"用户研究|用研|体验研究|交互设计|ui设计|ux设计|视觉设计|工业设计|设计师"),
    ("product-manager", "产品经理", r"产品经理|产品策划|b端产品|c端产品|策略产品|商业化产品|数据产品|硬件产品|产品规划|产品助理"),

    # --- 8. 商务、售前、FAE、咨询与运营 ---
    ("fae", "FAE 现场应用工程师", r"\bfae\b|现场应用|应用工程师|技术支持工程师|客户技术支持"),
    ("solutions-architect", "解决方案架构师", r"解决方案架构|售前|解决方案工程师|\bsa\b|架构师|技术方案"),
    ("chip-sales", "芯片销售", r"芯片.*销售|半导体.*销售|器件.*销售"),
    ("cloud-sales", "云服务销售", r"云.*销售|云业务拓展|saas.*销售|云计算.*客户经理"),
    ("overseas-sales", "海外销售", r"海外.*销售|出海|国际.*商务|海外.*拓展|国际化.*销售|海外市场|驻外"),
    ("solution-sales", "解决方案销售", r"解决方案销售|大客户销售|技术销售|政企销售|b2b销售|商业化销售|销售工程师|销售培训生|管培.*销售"),
    ("account-manager", "客户经理", r"客户经理|客户成功|\bam\b|\bkam\b|\bcsm\b|商务拓展|\bbd\b|渠道经理|生态合作"),
    ("consultant", "管理与战略咨询顾问", r"咨询|顾问|战略分析|战略规划|投资分析|行研|行业研究|项目管理|pmo|项目经理|交付经理"),
    ("business-analyst", "商业分析师", r"商业分析|商分|策略分析|经营分析|数据分析师|财务分析|经分|商业化分析"),
    ("brand-marketing", "科技市场与品牌经理", r"品牌|市场营销|公关|\bpr\b|整合营销|产品营销|pmm|市场策划|内容营销|广告投放|市场专员"),
    ("product-ops", "产品运营", r"运营|增长|内容运营|产品运营|用户运营|生态运营|活动运营|电商运营|商家运营|社区运营|供应链"),

    # --- 9. 兜底：通用软件开发归入后端开发工程师 ---
    ("backend-dev", "后端开发工程师", r"后端|服务端|golang|java|c\+\+|python|rust|系统开发|全栈|软件开发|研发工程师|开发工程师|sde"),
]

VALID_CAREER_MAP = {cid: cname for cid, cname, _ in CAREER_RULES}


def classify_career(title: str, desc: str = "", extra: str = "") -> tuple:
    # 标题权重最高，先仅用标题精确匹配，避免岗位描述里的泛词干扰
    t_lower = (title or "").lower()
    for cid, cname, pat in CAREER_RULES:
        if re.search(pat, t_lower, flags=re.I):
            return cid, cname
    # 若标题未命中，再结合部门/方向/描述前 160 字匹配
    combined = f"{title} {extra} {(desc or '')[:160]}".lower()
    for cid, cname, pat in CAREER_RULES:
        if re.search(pat, combined, flags=re.I):
            return cid, cname
    return "backend-dev", "后端开发工程师"


def split_bullets(raw_text: str, max_items: int = 3) -> List[str]:
    if not raw_text or not isinstance(raw_text, str):
        return []
    text = re.sub(r"<[^>]+>", "\n", raw_text)
    lines = re.split(r"[\r\n]+", text)
    cleaned = []
    for ln in lines:
        s = re.sub(r"^[\s\d\.、\-•·（）\(\)]+", "", ln).strip()
        if len(s) >= 8:
            cleaned.append(s[:115] + ("..." if len(s) > 115 else ""))
        if len(cleaned) >= max_items:
            break
    return cleaned


def make_jd(
    prefix: str,
    pid: str,
    company: str,
    title: str,
    city: str,
    url: str,
    desc: str = "",
    req: str = "",
    extra: str = "",
) -> Dict:
    today = datetime.now(BJ_TZ).strftime("%Y-%m-%d")
    cid, cname = classify_career(title, desc, extra)
    safe_pid = re.sub(r"[^A-Za-z0-9]", "", str(pid))[-6:] or str(abs(hash(title)))[:6]
    return {
        "jdId": f"{prefix}-{safe_pid}",
        "careerId": cid,
        "careerName": cname,
        "company": company,
        "title": title.strip()[:80],
        "city": (city or "国内多城市").strip()[:28],
        "url": url,
        "responsibilities": split_bullets(desc, 3) or [f"详见{company}校招原页岗位职责"],
        "concreteRequirements": split_bullets(req, 3) or [f"详见{company}校招原页任职要求"],
        "crawledDate": today,
    }


# ==============================================================================
# 通用飞书招聘 (Feishu Hire / ByteDance ATS) 分页抓取器
# 适用于：字节跳动、蔚来 NIO、以及任何使用 *.jobs.feishu.cn 的国内大厂
# ==============================================================================
def fetch_feishu_hire_campus(
    company: str,
    prefix: str,
    host: str,
    website_path: str = "campus",
    max_pages: int = 10,
    page_size: int = 40,
    portal_type: int = 3,
) -> List[Dict]:
    results = []
    try:
        sess = requests.Session()
        base_headers = {
            **HEADERS,
            "Origin": f"https://{host}",
            "Referer": f"https://{host}/{website_path}/position",
            "website-path": website_path,
        }
        tk_resp = sess.post(
            f"https://{host}/api/v1/csrf/token",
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

        url = f"https://{host}/api/v1/search/job/posts"
        for page in range(max_pages):
            payload = {
                "keyword": "",
                "limit": page_size,
                "offset": page * page_size,
                "job_category_id_list": [],
                "location_code_list": [],
                "subject_id_list": [],
                "recruitment_id_list": [],
                "portal_type": portal_type,
                "portal_entrance": 1,
            }
            r = sess.post(url, json=payload, headers=req_headers, timeout=15)
            r.raise_for_status()
            data = r.json().get("data") or {}
            posts = data.get("job_post_list") or []
            if not posts:
                break
            for p in posts:
                if not isinstance(p, dict):
                    continue
                pid = str(p.get("id") or "").strip()
                title = str(p.get("title") or "").strip()
                if not pid or not title:
                    continue
                city_info = p.get("city_info")
                city = str(city_info.get("name") if isinstance(city_info, dict) else "") or "国内多城市"
                cat = p.get("job_category")
                cat_name = str(cat.get("name") if isinstance(cat, dict) else "")
                desc = str(p.get("description") or "")
                req = str(p.get("requirement") or "")
                results.append(
                    make_jd(
                        prefix=prefix,
                        pid=pid,
                        company=company,
                        title=title,
                        city=city,
                        url=f"https://{host}/{website_path}/position/{pid}/detail",
                        desc=desc,
                        req=req,
                        extra=cat_name,
                    )
                )
            if len(posts) < page_size:
                break
            time.sleep(0.2)
        print(f"[{company}] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[{company}] skipped due to error: {e}", file=sys.stderr)
    return results


# ==============================================================================
# 1. 美团（全量分页：应届校招 + 校招实习）
# ==============================================================================
def fetch_meituan_campus(max_pages: int = 8, page_size: int = 40) -> List[Dict]:
    results = []
    try:
        url = "https://zhaopin.meituan.com/api/official/job/getJobList"
        headers = {
            **HEADERS,
            "Origin": "https://zhaopin.meituan.com",
            "Referer": "https://zhaopin.meituan.com/web/campus",
        }
        # code "2" = 应届校招, "3" = 校招实习
        for job_code in ("2", "3"):
            for page_no in range(1, max_pages + 1):
                payload = {
                    "page": {"pageNo": page_no, "pageSize": page_size},
                    "jobShareType": "1",
                    "keywords": "",
                    "cityList": [],
                    "department": [],
                    "jfJgList": [],
                    "jobType": [{"code": job_code, "subCode": []}],
                    "u_query_id": "",
                    "r_query_id": "",
                }
                r = requests.post(url, json=payload, headers=headers, timeout=15)
                r.raise_for_status()
                posts = (r.json().get("data") or {}).get("list") or []
                if not posts:
                    break
                for p in posts:
                    if not isinstance(p, dict):
                        continue
                    pid = str(p.get("jobUnionId") or "").strip()
                    title = str(p.get("name") or "").strip()
                    if not pid or not title:
                        continue
                    city_list = p.get("cityList") or []
                    city = (
                        "、".join([str(c.get("name", "")) for c in city_list[:3] if isinstance(c, dict)])
                        or "北京/上海/成都"
                    )
                    desc = str(p.get("jobDuty") or "")
                    req = str(p.get("jobRequirement") or "")
                    results.append(
                        make_jd(
                            prefix="MT",
                            pid=pid,
                            company="美团",
                            title=title,
                            city=city,
                            url=f"https://zhaopin.meituan.com/web/position/detail?jobUnionId={pid}&highlightIdentifier=campus",
                            desc=desc,
                            req=req,
                        )
                    )
                if len(posts) < page_size:
                    break
                time.sleep(0.2)
        print(f"[美团] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[美团] skipped due to error: {e}", file=sys.stderr)
    return results


# ==============================================================================
# 2. 腾讯（全量分页）
# ==============================================================================
def fetch_tencent_campus(max_pages: int = 10, page_size: int = 50) -> List[Dict]:
    results = []
    try:
        headers = {
            **HEADERS,
            "Origin": "https://join.qq.com",
            "Referer": "https://join.qq.com/post.html",
        }
        for page_idx in range(1, max_pages + 1):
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
                "pageIndex": page_idx,
                "pageSize": page_size,
            }
            r = requests.post(url, json=payload, headers=headers, timeout=15)
            r.raise_for_status()
            body = r.json()
            data_node = body.get("data") if isinstance(body, dict) else None
            posts = data_node.get("positionList") if isinstance(data_node, dict) else []
            if not isinstance(posts, list) or not posts:
                break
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
                    city = raw_cities.strip()[:28]
                else:
                    city = "深圳/国内多城市"
                fam = str(p.get("positionFamily") or "")
                proj = str(p.get("projectName") or "腾讯校园招聘")
                results.append(
                    make_jd(
                        prefix="TX",
                        pid=pid,
                        company="腾讯",
                        title=title,
                        city=city,
                        url=f"https://join.qq.com/post_detail.html?postid={pid}",
                        desc=f"所属方向：{fam}，详见腾讯校招原页岗位职责",
                        req=f"招聘项目：{proj}，面向海内外高校应届生/实习生",
                        extra=fam,
                    )
                )
            if len(posts) < page_size:
                break
            time.sleep(0.2)
        print(f"[腾讯] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[腾讯] skipped due to error: {e}", file=sys.stderr)
    return results


# ==============================================================================
# 3. 百度（全量分页：应届 + 实习）
# ==============================================================================
def fetch_baidu_campus(max_pages: int = 8, page_size: int = 40) -> List[Dict]:
    results = []
    try:
        url = "https://talent.baidu.com/httservice/getPostListNew"
        headers = {
            **HEADERS,
            "Origin": "https://talent.baidu.com",
            "Referer": "https://talent.baidu.com/jobs/",
        }
        for rtype in ("GRADUATE", "INTERN"):
            for page_no in range(1, max_pages + 1):
                payload = {
                    "recruitType": rtype,
                    "pageSize": page_size,
                    "curPage": page_no,
                    "keyWord": "",
                    "projectType": "",
                }
                r = requests.post(url, data=payload, headers=headers, timeout=15)
                r.raise_for_status()
                body = r.json()
                data_node = body.get("data") if isinstance(body, dict) else None
                posts = data_node.get("list") if isinstance(data_node, dict) and isinstance(data_node.get("list"), list) else []
                if not posts:
                    break
                for p in posts:
                    if not isinstance(p, dict):
                        continue
                    pid = str(p.get("postId") or "").strip()
                    title = str(p.get("name") or "").strip()
                    if not pid or not title:
                        continue
                    city = str(p.get("workPlace") or "北京/上海/深圳")[:28]
                    desc = str(p.get("workContent") or "")
                    req = str(p.get("serviceCondition") or "")
                    post_type = str(p.get("postType") or "")
                    results.append(
                        make_jd(
                            prefix="DU",
                            pid=pid,
                            company="百度",
                            title=title,
                            city=city,
                            url=f"https://talent.baidu.com/jobs/detail/{rtype}/{pid}",
                            desc=desc,
                            req=req,
                            extra=post_type,
                        )
                    )
                if len(posts) < page_size:
                    break
                time.sleep(0.2)
        print(f"[百度] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[百度] skipped due to error: {e}", file=sys.stderr)
    return results


# ==============================================================================
# 4. 阿里巴巴（公开校招搜索接口全量分页）
# ==============================================================================
def fetch_alibaba_campus(max_pages: int = 8, page_size: int = 30) -> List[Dict]:
    results = []
    try:
        url = "https://talent.alibaba.com/position/search?_csrf="
        headers = {
            **HEADERS,
            "Origin": "https://campus-talent.alibaba.com",
            "Referer": "https://campus-talent.alibaba.com/",
        }
        for page_idx in range(1, max_pages + 1):
            payload = {
                "channel": "campus_group_official_site",
                "language": "zh",
                "batchId": "",
                "categories": "",
                "deptCodes": [],
                "key": "",
                "pageIndex": page_idx,
                "pageSize": page_size,
                "regions": "",
                "subCategories": "",
            }
            r = requests.post(url, json=payload, headers=headers, timeout=15)
            r.raise_for_status()
            body = r.json()
            content = body.get("content") or body.get("data") or {}
            posts = content.get("datas") or content.get("list") or []
            if not isinstance(posts, list) or not posts:
                break
            for p in posts:
                if not isinstance(p, dict):
                    continue
                pid = str(p.get("id") or p.get("positionId") or "").strip()
                title = str(p.get("name") or p.get("title") or "").strip()
                if not pid or not title:
                    continue
                locs = p.get("workLocations")
                if isinstance(locs, list):
                    city = "、".join([str(x) for x in locs[:3]]) or "杭州/北京/上海"
                else:
                    city = str(locs or "杭州/北京/上海")[:28]
                desc = str(p.get("description") or "")
                req = str(p.get("requirement") or "")
                cat = str(p.get("categoryName") or "")
                results.append(
                    make_jd(
                        prefix="ALI",
                        pid=pid,
                        company="阿里巴巴",
                        title=title,
                        city=city,
                        url=f"https://campus-talent.alibaba.com/campus/position/{pid}",
                        desc=desc,
                        req=req,
                        extra=cat,
                    )
                )
            if len(posts) < page_size:
                break
            time.sleep(0.2)
        print(f"[阿里巴巴] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[阿里巴巴] skipped due to error: {e}", file=sys.stderr)
    return results


# ==============================================================================
# 5. 小米（官网接口 + 飞书招聘双通道兜底）
# ==============================================================================
def fetch_xiaomi_campus(max_pages: int = 8, page_size: int = 30) -> List[Dict]:
    results = []
    try:
        url = "https://hr.xiaomi.com/api/campus/position/positionList"
        headers = {**HEADERS, "Referer": "https://hr.xiaomi.com/website/campus.html"}
        for page_no in range(1, max_pages + 1):
            r = requests.get(
                url,
                params={"page": page_no, "limit": page_size, "keyword": ""},
                headers=headers,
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
            if not posts:
                break
            for p in posts:
                if not isinstance(p, dict):
                    continue
                pid = str(p.get("id") or p.get("postId") or "").strip()
                title = str(p.get("name") or p.get("postName") or "").strip()
                if not pid or not title:
                    continue
                city = str(p.get("cityName") or p.get("workPlace") or "北京/武汉/南京/深圳")[:28]
                desc = str(p.get("duty") or p.get("description") or "")
                req = str(p.get("requirement") or "")
                results.append(
                    make_jd(
                        prefix="XM",
                        pid=pid,
                        company="小米",
                        title=title,
                        city=city,
                        url="https://hr.xiaomi.com/website/campus.html",
                        desc=desc,
                        req=req,
                    )
                )
            if len(posts) < page_size:
                break
            time.sleep(0.2)
        if results:
            print(f"[小米] fetched {len(results)} campus JDs")
            return results
    except Exception as e:
        print(f"[小米-官网] fallback check: {e}", file=sys.stderr)

    # 若官网接口变动，自动尝试小米飞书招聘通道
    return fetch_feishu_hire_campus(
        company="小米", prefix="XM", host="xiaomi.jobs.feishu.cn", website_path="campus", max_pages=6
    )


# ==============================================================================
# 6. 京东（校招公开分页接口）
# ==============================================================================
def fetch_jd_campus(max_pages: int = 8, page_size: int = 30) -> List[Dict]:
    results = []
    try:
        url = "https://campus.jd.com/api/wx/position/page"
        headers = {
            **HEADERS,
            "Origin": "https://campus.jd.com",
            "Referer": "https://campus.jd.com/",
        }
        for page_idx in range(1, max_pages + 1):
            payload = {
                "pageSize": page_size,
                "pageIndex": page_idx,
                "parameter": {"positionName": "", "planIdList": []},
            }
            r = requests.post(url, json=payload, headers=headers, timeout=15)
            r.raise_for_status()
            body = r.json()
            data_node = body.get("body") or body.get("data") or {}
            posts = data_node.get("items") or data_node.get("list") or (data_node if isinstance(data_node, list) else [])
            if not isinstance(posts, list) or not posts:
                break
            for p in posts:
                if not isinstance(p, dict):
                    continue
                pid = str(p.get("requirementId") or p.get("id") or "").strip()
                title = str(p.get("positionName") or p.get("name") or "").strip()
                if not pid or not title:
                    continue
                city = str(p.get("workCity") or p.get("cityName") or "北京/上海/成都")[:28]
                desc = str(p.get("workContent") or p.get("jobDuty") or "")
                req = str(p.get("qualification") or p.get("jobRequirement") or "")
                results.append(
                    make_jd(
                        prefix="JD",
                        pid=pid,
                        company="京东",
                        title=title,
                        city=city,
                        url=f"https://campus.jd.com/#/details?id={pid}",
                        desc=desc,
                        req=req,
                    )
                )
            if len(posts) < page_size:
                break
            time.sleep(0.2)
        print(f"[京东] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[京东] skipped due to error: {e}", file=sys.stderr)
    return results


# ==============================================================================
# 7. 网易（校招公开分页接口）
# ==============================================================================
def fetch_netease_campus(max_pages: int = 8, page_size: int = 30) -> List[Dict]:
    results = []
    try:
        url = "https://campus.163.com/api/campus/position/list"
        headers = {
            **HEADERS,
            "Origin": "https://campus.163.com",
            "Referer": "https://campus.163.com/",
        }
        for page_no in range(1, max_pages + 1):
            payload = {"currentPage": page_no, "pageSize": page_size, "keyword": ""}
            r = requests.post(url, json=payload, headers=headers, timeout=15)
            r.raise_for_status()
            body = r.json()
            data_node = body.get("data") or {}
            posts = data_node.get("list") or data_node.get("records") or []
            if not isinstance(posts, list) or not posts:
                break
            for p in posts:
                if not isinstance(p, dict):
                    continue
                pid = str(p.get("id") or p.get("positionId") or "").strip()
                title = str(p.get("name") or p.get("positionName") or "").strip()
                if not pid or not title:
                    continue
                city = str(p.get("workPlaceNameList") or p.get("workPlace") or "杭州/广州/北京/上海")
                if isinstance(p.get("workPlaceNameList"), list):
                    city = "、".join([str(x) for x in p["workPlaceNameList"][:3]])
                desc = str(p.get("description") or p.get("jobDuty") or "")
                req = str(p.get("requirement") or "")
                results.append(
                    make_jd(
                        prefix="NT",
                        pid=pid,
                        company="网易",
                        title=title,
                        city=city,
                        url=f"https://campus.163.com/app/job/position?id={pid}",
                        desc=desc,
                        req=req,
                    )
                )
            if len(posts) < page_size:
                break
            time.sleep(0.2)
        print(f"[网易] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[网易] skipped due to error: {e}", file=sys.stderr)
    return results


# ==============================================================================
# 8. 小红书（校招公开分页接口）
# ==============================================================================
def fetch_xiaohongshu_campus(max_pages: int = 8, page_size: int = 30) -> List[Dict]:
    results = []
    try:
        url = "https://job.xiaohongshu.com/websiterecruit/position/pageQueryPosition"
        headers = {
            **HEADERS,
            "Origin": "https://job.xiaohongshu.com",
            "Referer": "https://job.xiaohongshu.com/campus",
        }
        for page_no in range(1, max_pages + 1):
            payload = {
                "recruitType": "campus",
                "pageNum": page_no,
                "pageSize": page_size,
                "positionName": "",
            }
            r = requests.post(url, json=payload, headers=headers, timeout=15)
            r.raise_for_status()
            body = r.json()
            data_node = body.get("data") or {}
            posts = data_node.get("list") or []
            if not isinstance(posts, list) or not posts:
                break
            for p in posts:
                if not isinstance(p, dict):
                    continue
                pid = str(p.get("positionId") or p.get("id") or "").strip()
                title = str(p.get("positionName") or p.get("name") or "").strip()
                if not pid or not title:
                    continue
                city = str(p.get("workplace") or p.get("city") or "上海/北京")[:28]
                desc = str(p.get("duty") or p.get("description") or "")
                req = str(p.get("qualification") or p.get("requirement") or "")
                results.append(
                    make_jd(
                        prefix="XHS",
                        pid=pid,
                        company="小红书",
                        title=title,
                        city=city,
                        url=f"https://job.xiaohongshu.com/campus/position/{pid}",
                        desc=desc,
                        req=req,
                    )
                )
            if len(posts) < page_size:
                break
            time.sleep(0.2)
        print(f"[小红书] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[小红书] skipped due to error: {e}", file=sys.stderr)
    return results


# ==============================================================================
# 9. 华为 / 海思（公开职位列表接口 + 页面兜底）
# ==============================================================================
def fetch_huawei_campus(max_pages: int = 8, page_size: int = 30) -> List[Dict]:
    results = []
    try:
        # 华为校招公开列表接口
        url = "https://career.huawei.com/reccampportal/services/portal/portalpub/getJobList"
        headers = {
            **HEADERS,
            "Referer": "https://career.huawei.com/cn/campus-recruitment-job-list",
        }
        for page_no in range(1, max_pages + 1):
            params = {
                "curPage": page_no,
                "pageSize": page_size,
                "lang": "zh_CN",
                "jobType": "",
                "searchText": "",
            }
            r = requests.get(url, params=params, headers=headers, timeout=15)
            r.raise_for_status()
            body = r.json()
            posts = body.get("result") or body.get("list") or (body.get("data") or {}).get("list") or []
            if not isinstance(posts, list) or not posts:
                break
            for p in posts:
                if not isinstance(p, dict):
                    continue
                pid = str(p.get("jobId") or p.get("advertisementId") or p.get("id") or "").strip()
                title = str(p.get("jobname") or p.get("jobName") or p.get("name") or "").strip()
                if not pid or not title:
                    continue
                city = str(p.get("jobArea") or p.get("workLocation") or "深圳/上海/北京/成都/西安")[:28]
                desc = str(p.get("mainBusiness") or p.get("jobDuty") or "")
                req = str(p.get("jobRequire") or p.get("requirement") or "")
                dept = str(p.get("deptName") or "")
                comp = "华为海思" if ("海思" in dept or "半导体" in dept or "芯片" in title) else "华为"
                results.append(
                    make_jd(
                        prefix="HW",
                        pid=pid,
                        company=comp,
                        title=title,
                        city=city,
                        url=f"https://career.huawei.com/cn/job-details?advertisementId={pid}",
                        desc=desc,
                        req=req,
                        extra=dept,
                    )
                )
            if len(posts) < page_size:
                break
            time.sleep(0.25)
        print(f"[华为/海思] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[华为/海思] skipped due to error: {e}", file=sys.stderr)
    return results


# ==============================================================================
# 10. 通用 Moka 校招接口（大疆 DJI 等使用 Moka 校招系统的硬件/芯片/科技企业）
# ==============================================================================
def fetch_moka_campus(
    company: str,
    prefix: str,
    org_id: str,
    site_id: int,
    portal_url: str,
    max_pages: int = 8,
    page_size: int = 30,
) -> List[Dict]:
    results = []
    try:
        url = "https://app.mokahr.com/api/outer/ats-jc-apply/website/jobs"
        headers = {
            **HEADERS,
            "Origin": "https://app.mokahr.com",
            "Referer": portal_url,
        }
        for page_no in range(max_pages):
            payload = {
                "limit": page_size,
                "offset": page_no * page_size,
                "siteId": site_id,
                "orgId": org_id,
                "site": "campus",
                "needStat": False,
            }
            r = requests.post(url, json=payload, headers=headers, timeout=15)
            r.raise_for_status()
            body = r.json()
            data_node = body.get("data") or {}
            posts = data_node.get("jobs") if isinstance(data_node, dict) else []
            if not isinstance(posts, list) or not posts:
                break
            for p in posts:
                if not isinstance(p, dict):
                    continue
                pid = str(p.get("id") or "").strip()
                title = str(p.get("title") or "").strip()
                if not pid or not title:
                    continue
                locs = p.get("locations") or []
                city = (
                    "、".join([str(x.get("address") or x.get("city") or "") for x in locs[:3] if isinstance(x, dict)])
                    or "深圳/上海/北京"
                )
                dept = (p.get("department") or {}).get("name") if isinstance(p.get("department"), dict) else ""
                results.append(
                    make_jd(
                        prefix=prefix,
                        pid=pid,
                        company=company,
                        title=title,
                        city=city,
                        url=f"https://app.mokahr.com/campus-recruitment/{org_id}/{site_id}#/job/{pid}",
                        desc=str(p.get("description") or f"所属部门：{dept or company}，详见官网岗位详情"),
                        req=str(p.get("requirement") or f"面向高校应届生/实习生，详见{company}校招官网"),
                        extra=str(dept or ""),
                    )
                )
            if len(posts) < page_size:
                break
            time.sleep(0.25)
        print(f"[{company}] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[{company}] skipped due to error: {e}", file=sys.stderr)
    return results


# ==============================================================================
# 11. 海康威视（公开校招接口）
# ==============================================================================
def fetch_hikvision_campus(max_pages: int = 6, page_size: int = 30) -> List[Dict]:
    results = []
    try:
        url = "https://campushr.hikvision.com/api/position/list"
        headers = {**HEADERS, "Origin": "https://campushr.hikvision.com", "Referer": "https://campushr.hikvision.com/"}
        for page_no in range(1, max_pages + 1):
            r = requests.post(
                url,
                json={"pageNo": page_no, "pageSize": page_size, "keyword": ""},
                headers=headers,
                timeout=12,
            )
            r.raise_for_status()
            body = r.json()
            data_node = body.get("data") or {}
            posts = data_node.get("list") or data_node.get("records") or []
            if not isinstance(posts, list) or not posts:
                break
            for p in posts:
                if not isinstance(p, dict):
                    continue
                pid = str(p.get("id") or p.get("postId") or "").strip()
                title = str(p.get("name") or p.get("postName") or "").strip()
                if not pid or not title:
                    continue
                city = str(p.get("workPlace") or p.get("city") or "杭州/成都/武汉/上海")[:28]
                results.append(
                    make_jd(
                        prefix="HK",
                        pid=pid,
                        company="海康威视",
                        title=title,
                        city=city,
                        url="https://campushr.hikvision.com/",
                        desc=str(p.get("duty") or p.get("description") or ""),
                        req=str(p.get("requirement") or ""),
                    )
                )
            if len(posts) < page_size:
                break
            time.sleep(0.2)
        print(f"[海康威视] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[海康威视] skipped due to error: {e}", file=sys.stderr)
    return results


# ==============================================================================
# 12. 通用北森 (Beisen / hotjob) 校招接口尝试（比亚迪、美的、中兴、OPPO、vivo、京东方等）
# 注：部分企业已开启 WAF/加密，单源失败自动隔离不影响全局
# ==============================================================================
def fetch_generic_campus_api(
    company: str,
    prefix: str,
    api_url: str,
    portal_url: str,
    payload: Dict,
    method: str = "POST",
) -> List[Dict]:
    results = []
    try:
        headers = {**HEADERS, "Referer": portal_url}
        r = (
            requests.post(api_url, json=payload, headers=headers, timeout=12)
            if method == "POST"
            else requests.get(api_url, params=payload, headers=headers, timeout=12)
        )
        r.raise_for_status()
        body = r.json()
        data_node = body.get("data") or body.get("Data") or body
        posts = []
        if isinstance(data_node, list):
            posts = data_node
        elif isinstance(data_node, dict):
            for k in ("list", "List", "records", "items", "jobs", "positions", "rows"):
                if isinstance(data_node.get(k), list):
                    posts = data_node[k]
                    break
        for p in posts:
            if not isinstance(p, dict):
                continue
            pid = str(p.get("id") or p.get("Id") or p.get("postId") or p.get("jobId") or "").strip()
            title = str(p.get("name") or p.get("Name") or p.get("title") or p.get("postName") or p.get("jobName") or "").strip()
            if not pid or not title:
                continue
            city = str(p.get("workPlace") or p.get("city") or p.get("LocNames") or "国内多城市")[:28]
            desc = str(p.get("duty") or p.get("description") or p.get("Duty") or "")
            req = str(p.get("requirement") or p.get("Require") or "")
            results.append(
                make_jd(
                    prefix=prefix,
                    pid=pid,
                    company=company,
                    title=title,
                    city=city,
                    url=portal_url,
                    desc=desc,
                    req=req,
                )
            )
        print(f"[{company}] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[{company}] skipped due to error: {e}", file=sys.stderr)
    return results


def optional_deepseek_refine(jds: List[Dict]) -> List[Dict]:
    """若 GitHub Actions Secrets 配置了 DEEPSEEK_API_KEY，抽样复核归类到兜底项的岗位"""
    api_key = (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    if not api_key or not jds:
        return jds
    try:
        # 优先复核被归到 backend-dev 的非明显后端岗，最多 40 条
        candidates = [
            (i, j)
            for i, j in enumerate(jds)
            if j["careerId"] == "backend-dev"
            and not re.search(r"后端|服务端|java|go|c\+\+|研发|开发", j["title"], flags=re.I)
        ][:40]
        if not candidates:
            return jds
        sample = [
            {"idx": i, "company": j["company"], "title": j["title"]}
            for i, j in candidates
        ]
        valid_ids = list(VALID_CAREER_MAP.keys())
        prompt = (
            "以下是今天抓取的国内校招岗位，请为每条选择最匹配的 careerId，"
            '仅从允许列表中选择，返回纯 JSON 数组：[{"idx":0,"careerId":"..."}]。\n'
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
            for u in updates:
                i = u.get("idx")
                cid = u.get("careerId")
                if isinstance(i, int) and 0 <= i < len(jds) and cid in VALID_CAREER_MAP:
                    jds[i]["careerId"] = cid
                    jds[i]["careerName"] = VALID_CAREER_MAP[cid]
            print(f"[DeepSeek] refined {len(updates)} ambiguous careerId classifications")
    except Exception as e:
        print(f"[DeepSeek] optional refinement skipped: {e}", file=sys.stderr)
    return jds


def main():
    all_jds: List[Dict] = []
    sources: List[str] = []

    fetchers = [
        # --- 互联网与 AI 核心大厂 ---
        ("美团", lambda: fetch_meituan_campus(max_pages=8, page_size=40)),
        ("腾讯", lambda: fetch_tencent_campus(max_pages=10, page_size=50)),
        ("字节跳动", lambda: fetch_feishu_hire_campus("字节跳动", "BD", "jobs.bytedance.com", "campus", max_pages=10, page_size=40)),
        ("百度", lambda: fetch_baidu_campus(max_pages=8, page_size=40)),
        ("阿里巴巴", lambda: fetch_alibaba_campus(max_pages=8, page_size=30)),
        ("京东", lambda: fetch_jd_campus(max_pages=8, page_size=30)),
        ("网易", lambda: fetch_netease_campus(max_pages=8, page_size=30)),
        ("小红书", lambda: fetch_xiaohongshu_campus(max_pages=8, page_size=30)),
        # --- 智驾、机器人、半导体、通信与智能终端大厂 ---
        ("蔚来 NIO", lambda: fetch_feishu_hire_campus("蔚来 NIO", "NIO", "nio.jobs.feishu.cn", "campus", max_pages=10, page_size=40)),
        ("华为/海思", lambda: fetch_huawei_campus(max_pages=8, page_size=30)),
        ("小米", lambda: fetch_xiaomi_campus(max_pages=8, page_size=30)),
        ("大疆 DJI", lambda: fetch_moka_campus("大疆 DJI", "DJI", "dji", 143359, "https://we.dji.com/zh-CN/campus/recruitment", max_pages=8, page_size=30)),
        ("海康威视", lambda: fetch_hikvision_campus(max_pages=6, page_size=30)),
        ("OPPO", lambda: fetch_generic_campus_api("OPPO", "OPPO", "https://careers.oppo.com/api/campus/position/list", "https://careers.oppo.com/campus", {"pageNo": 1, "pageSize": 50})),
        ("vivo", lambda: fetch_generic_campus_api("vivo", "VIVO", "https://hr.vivo.com/api/campus/position/list", "https://hr.vivo.com/", {"pageNo": 1, "pageSize": 50})),
        ("中兴通讯", lambda: fetch_generic_campus_api("中兴通讯", "ZTE", "https://job.zte.com.cn/api/campus/position/list", "https://job.zte.com.cn/cn/campus-recruitment", {"pageNo": 1, "pageSize": 50})),
        ("美的集团", lambda: fetch_generic_campus_api("美的集团", "MD", "https://careers.midea.com/api/campus/position/list", "https://careers.midea.com/", {"pageNo": 1, "pageSize": 50})),
        ("比亚迪", lambda: fetch_generic_campus_api("比亚迪", "BYD", "https://job.byd.com/api/campus/position/list", "https://job.byd.com/", {"pageNo": 1, "pageSize": 50})),
        ("京东方 BOE", lambda: fetch_generic_campus_api("京东方 BOE", "BOE", "https://campus.boe.com/api/position/list", "https://campus.boe.com/", {"pageNo": 1, "pageSize": 50})),
    ]

    for name, fn in fetchers:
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
        u = f"{j.get('company')}|{j.get('title')}|{j.get('url')}"
        if u in seen:
            continue
        seen.add(u)
        deduped.append(j)

    # 最多保留 2500 条最新全量校招 JD，兼顾全覆盖与前端秒开速度
    final_jds = deduped[:2500]
    company_counts = dict(Counter(j["company"] for j in final_jds).most_common())
    career_counts = dict(Counter(j["careerId"] for j in final_jds).most_common())

    payload = {
        "updatedAt": datetime.now(BJ_TZ).strftime("%Y-%m-%d %H:%M"),
        "sources": sources,
        "count": len(final_jds),
        "careerCoverage": len(career_counts),
        "companyCounts": company_counts,
        "jds": final_jds,
    }

    os.makedirs(os.path.dirname(OUT_FILE), exist_ok=True)
    with open(OUT_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    print(
        f"Saved {len(final_jds)} live campus JDs across {len(company_counts)} companies "
        f"covering {len(career_counts)}/62 careers to {OUT_FILE}"
    )
    print("Company breakdown:", json.dumps(company_counts, ensure_ascii=False))


if __name__ == "__main__":
    main()
