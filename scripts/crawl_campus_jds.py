#!/usr/bin/env python3
"""
Career Atlas 每日国内校招 JD 全行业精准对齐抓取脚本 (v4)
- 运行环境：GitHub Actions (每日北京时间 07:00 自动触发，支持手动触发)
- 彻底解决“半导体/通信/智驾全是阿里美团”的两大核心改进：
  1. 接入真实可用的半导体/硬件/终端/车企官方 ATS 接口：
     - 北森 Beisen (GetJobAdPageList 无鉴权直连)：中芯国际、vivo、京东方 BOE、奕斯伟芯片、晶晨半导体、芯海科技
     - 飞书招聘 Feishu Hire：小米 (mi.jobs.feishu.cn)、蔚来 NIO、小鹏汽车、字节跳动
     - 开源官方接口桥接 (@ha7ch/job-pro，GitHub Actions 自带 Node/npx)：华为、比亚迪、海康威视、OPPO、宇树科技、中金等
     - 直连官网接口：美团、腾讯、百度、阿里巴巴、京东、网易、小红书、大疆 DJI (Moka)
  2. 严格行业-企业归属防火墙：禁止互联网公司非芯片/非硬件岗位误归入“半导体与芯片”“通信与智能终端”“能源工业”板块，并优先保留硬核实体产业 JD。
"""

import json
import os
import re
import shutil
import subprocess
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

# 纯互联网公司集合（用于防止其通用运营/供应链/研发岗误落入半导体、通信硬件、能源板块）
INTERNET_COMPANIES = {"美团", "腾讯", "字节跳动", "阿里巴巴", "京东", "网易", "小红书", "百度"}

# 半导体专属职业 ID（纯互联网公司除非标题明确含芯片/IC/RTL/FPGA/SoC/平头哥，否则禁止归入）
SEMI_CAREER_IDS = {
    "digital-ic", "ic-verif", "ic-backend", "ic-dft", "analog-ic", "analog-layout",
    "rf-ic", "fpga-eng", "eda-algo", "process-eng", "equip-eng", "ic-test-pe", "chip-sales",
}
STRICT_CHIP_TITLE_RE = re.compile(
    r"芯片|半导体|\bic\b|\brtl\b|\basic\b|\bfpga\b|\bsoc\b|晶圆|光刻|\beda\b|平头哥|微电子|封测|版图|\bdft\b",
    flags=re.I,
)

# 通信/能源强实体职业 ID（纯互联网公司除非标题强匹配，否则不误归）
HARDWARE_ENERGY_CAREER_IDS = {
    "comm-eng", "comm-protocol", "rf-antenna", "optical-comm", "hw-circuit",
    "power-elec", "electrical-eng", "automation-eng", "bms-auto",
}

# ==============================================================================
# 全部 62 个 Career Atlas 职业 ID 精确映射规则（与 index.html 100% 一致）
# ==============================================================================
CAREER_RULES = [
    # --- 1. 半导体与芯片 ---
    ("ic-dft", "DFT 可测性设计工程师", r"\bdft\b|可测性设计|扫描链|atpg|mbist"),
    ("ic-backend", "数字 IC 后端实现工程师", r"数字.*后端|物理设计|后端实现|布局布线|\bapr\b|静态时序|\bsta\b|综合.*后端"),
    ("analog-layout", "模拟版图设计工程师", r"版图|layout|掩膜"),
    ("eda-algo", "EDA 算法研发工程师", r"\beda\b|电子设计自动化|寄生参数|仿真器开发"),
    ("ic-verif", "IC 验证工程师", r"ic验证|芯片验证|数字验证|\buvm\b|soc验证|验证工程师.*芯片|芯片.*验证"),
    ("rf-ic", "射频 IC 设计工程师", r"射频ic|rfic|射频芯片|毫米波芯片"),
    ("analog-ic", "模拟 IC 设计工程师", r"模拟ic|模拟芯片|模拟电路设计|电源管理芯片|pmic|serdes|\badc\b|\bdac\b|\bpll\b"),
    ("fpga-eng", "FPGA 逻辑开发工程师", r"\bfpga\b|原型验证|可编程逻辑"),
    ("ic-test-pe", "芯片测试与产品工程师 (ATE/PE)", r"\bate\b|芯片测试|晶圆测试|封装测试|失效分析|良率|产品工程师.*芯片|晶圆.*pe"),
    ("process-eng", "工艺工程师", r"晶圆工艺|半导体工艺|光刻|刻蚀|薄膜|制程工艺|工艺整合|\bpie\b|工艺工程师|工艺研发"),
    ("equip-eng", "设备工程师", r"半导体设备|机台维护|厂务|装备研发|设备工程师|制程设备"),
    ("digital-ic", "数字 IC 设计工程师", r"数字ic|数字前端|\brtl\b|verilog|systemverilog|soc设计|芯片设计|芯片架构|微架构|cpu设计|gpu设计|npu设计|\basic\b|tcon芯片"),

    # --- 2. 通信、射频、光通信与单板硬件 ---
    ("optical-comm", "光通信与光模块工程师", r"光通信|光模块|光电|光器件|光学设计|光学工程师|光纤|激光器|显示光学"),
    ("rf-antenna", "射频与天线工程师", r"射频|天线|\brf\b|微波|电磁兼容|\bemc\b|无源器件"),
    ("comm-protocol", "通信协议栈开发工程师", r"协议栈|5g协议|6g协议|核心网协议|基站软件|物理层软件|lte|nr协议|无线协议"),
    ("comm-eng", "通信工程师", r"通信算法|基带|无线通信|信号处理|\bdsp\b|通信系统|信道编码|通信工程师|调制解调"),
    ("hw-circuit", "单板硬件电路工程师", r"单板|硬件电路|硬件开发|硬件工程师|\bpcb\b|原理图|信号完整性|电源硬件|电路设计|硬件测试|电子硬件|主板硬件"),

    # --- 3. 智驾、低空机器人与新能源汽车 ---
    ("ad-perception", "自动驾驶感知算法工程师", r"自动驾驶.*感知|智驾.*感知|感知算法|激光雷达|lidar|点云|多传感器融合|\bbev\b|occupancy"),
    ("ad-pnc", "自动驾驶规控算法工程师 (PnC)", r"规控|规划控制|决策规划|\bpnc\b|轨迹规划|自动驾驶.*控制|智驾.*规划"),
    ("bms-auto", "新能源三电与 BMS 工程师", r"\bbms\b|三电|动力电池|电驱|电控|电池管理|电机控制|新能源汽车|整车控制|\bvcu\b|底盘控制|热管理"),
    ("robotics-algo", "机器人算法工程师", r"机器人算法|具身智能|\bslam\b|导航算法|机械臂算法|人形机器人|强化学习.*机器人"),
    ("motion-control", "运动控制工程师", r"运动控制|伺服控制|飞控|飞行控制|控制算法|pid控制|动力学控制|云台控制"),
    ("robotics-sys", "机器人系统工程师", r"机器人系统|整机系统|机电一体化|无人机系统|ros2|机器人开发|机器人硬件"),
    ("embedded-eng", "嵌入式工程师", r"嵌入式|单片机|stm32|rtos|驱动开发|\bbsp\b|固件|firmware|底层软件|车控|\bmcu\b|linux内核|内核开发|操作系统开发|ddr软件"),

    # --- 4. 能源、电力电子、自动化与工业软件 ---
    ("power-elec", "电力电子工程师", r"电力电子|逆变器|变流器|开关电源|功率器件|igbt|\bsic\b|储能硬件|充电桩|电源研发"),
    ("electrical-eng", "电气工程师", r"电气工程师|电气设计|强电|配电|高压|电网|电机设计|电磁设计|结构工程师|热设计"),
    ("automation-eng", "自动化工程师", r"自动化|plc|工业控制|工控|智能制造|产线自动化|仪器仪表|测控"),
    ("industrial-sw", "工业软件工程师", r"工业软件|\bcad\b|\bcae\b|\bcam\b|\bmes\b|仿真软件|数字孪生|图形学引擎"),

    # --- 5. AI 与前沿算法 ---
    ("ai-compiler", "AI 编译器工程师", r"ai编译器|编译器|mlir|tvm|triton|算子开发|算子优化|图编译"),
    ("inference-opt", "推理优化工程师", r"推理优化|推理加速|模型压缩|量化部署|tensorrt|vllm|端侧部署|推理引擎"),
    ("ai-infra", "AI Infra 工程师", r"ai\s*infra|大模型基础架构|训练框架|分布式训练|算力集群|cuda|高性能计算|\bhpc\b|机器学习系统|mlsys|智算"),
    ("agent-dev", "AI Agent / AI 应用开发工程师", r"agent|智能体|\brag\b|大模型应用|ai应用开发|llm应用|prompt工程|多智能体"),
    ("llm-algo", "大模型算法工程师", r"大模型|\bllm\b|\bnlp\b|自然语言|多模态|aigc|预训练|后训练|对齐|rlhf|生成式ai|语音算法"),
    ("cv-eng", "计算机视觉工程师", r"计算机视觉|视觉算法|图像算法|\bcv\b|ocr|目标检测|视频理解|三维重建|渲染|图形算法"),
    ("ml-eng", "机器学习工程师", r"机器学习|推荐算法|搜广推|搜索算法|广告算法|风控算法|策略算法|数据挖掘|运筹优化|算法工程师"),
    ("academic-researcher", "科研人员与高校深造方向", r"研究员|科学家|博士后|前沿研究|实验室研究|research\s*scientist"),

    # --- 6. 软件工程、云计算、多媒体与安全 ---
    ("audio-video", "音视频开发工程师", r"音视频|编解码|webrtc|ffmpeg|流媒体|多媒体|图像处理开发|音频开发"),
    ("sec-eng", "网络安全与攻防工程师", r"安全工程师|网络安全|信息安全|安全研究|攻防|渗透|隐私保护|安全研发|风控安全|ai安全"),
    ("sre-devops", "运维与 SRE 工程师", r"运维|\bsre\b|devops|可靠性|自动化运维|基础设施运维|系统运维"),
    ("cloud-eng", "云计算工程师", r"云计算|云原生|kubernetes|\bk8s\b|虚拟化|容器|分布式存储|云平台|云架构研发|基础设施研发"),
    ("network-eng", "网络工程师", r"网络工程师|数通|网络研发|网络架构|\bsdn\b|网络协议|路由交换|\bcdn\b"),
    ("data-eng", "大数据与数据研发工程师", r"数据研发|数据仓库|数仓|大数据|数据工程|数据开发|\betl\b|spark|flink|数据平台"),
    ("sdet-qa", "测试开发工程师 (SDET)", r"测试开发|测开|质量保障|\bqa\b|软件测试|自动化测试|测试工程师"),
    ("mobile-dev", "移动端开发工程师", r"移动端|客户端|\bios\b|android|安卓|鸿蒙|harmonyos|flutter|react\s*native"),
    ("frontend-dev", "前端开发工程师", r"前端|web前端|web开发|小程序开发|可视化开发|nodejs"),
    ("fintech-dev", "金融科技研发工程师", r"金融科技|支付系统|清结算|交易系统|银行研发|证券研发|资管系统|金融研发"),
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

    # --- 9. 兜底 ---
    ("backend-dev", "后端开发工程师", r"后端|服务端|golang|java|c\+\+|python|rust|系统开发|全栈|软件开发|研发工程师|开发工程师|sde"),
]

VALID_CAREER_MAP = {cid: cname for cid, cname, _ in CAREER_RULES}


def classify_career(company: str, title: str, desc: str = "", extra: str = "") -> tuple:
    is_internet = company in INTERNET_COMPANIES
    t_lower = (title or "").lower()
    combined = f"{title} {extra} {(desc or '')[:140]}".lower()

    def allowed(cid: str) -> bool:
        if not is_internet:
            return True
        # 纯互联网公司：除非标题明确包含芯片/半导体词，否则不允许落入半导体板块
        if cid in SEMI_CAREER_IDS:
            return bool(STRICT_CHIP_TITLE_RE.search(title or ""))
        # 纯互联网公司：禁止仅靠正文描述误归入通信/能源硬件板块，必须标题本身匹配
        if cid in HARDWARE_ENERGY_CAREER_IDS:
            return False
        return True

    # 1. 优先标题精确匹配
    for cid, cname, pat in CAREER_RULES:
        if re.search(pat, t_lower, flags=re.I):
            if cid in SEMI_CAREER_IDS and is_internet and not STRICT_CHIP_TITLE_RE.search(title or ""):
                continue
            return cid, cname

    # 2. 次选结合部门与描述前 140 字匹配（受行业防火墙约束）
    for cid, cname, pat in CAREER_RULES:
        if not allowed(cid):
            continue
        if re.search(pat, combined, flags=re.I):
            return cid, cname

    # 3. 按企业属性合理兜底（避免芯片厂/制造业非软件岗全落进后端开发）
    if company in {"中芯国际", "奕斯伟芯片", "晶晨半导体", "芯海科技", "紫光展锐"}:
        return "digital-ic", "数字 IC 设计工程师"
    if company in {"京东方 BOE"}:
        return "process-eng", "工艺工程师"
    if company in {"比亚迪", "蔚来 NIO", "小鹏汽车"}:
        return "bms-auto", "新能源三电与 BMS 工程师"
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
    cid, cname = classify_career(company, title, desc, extra)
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
# 通道 A：北森 Beisen 官方公开接口 (POST /api/Jobad/GetJobAdPageList，无鉴权直连)
# 覆盖：中芯国际、vivo、京东方 BOE、奕斯伟芯片、晶晨半导体、芯海科技
# ==============================================================================
def fetch_beisen_campus(
    company: str,
    prefix: str,
    host: str,
    detail_base: str,
    categories: List[str] = None,
    max_pages: int = 8,
    page_size: int = 30,
) -> List[Dict]:
    results = []
    cats = categories or ["2", "3"]  # 2=校园招聘, 3=实习生招聘
    url = f"https://{host}/api/Jobad/GetJobAdPageList"
    headers = {
        **HEADERS,
        "Origin": f"https://{host}",
        "Referer": f"https://{host}/campus/jobs",
    }
    try:
        for cat in cats:
            for page_idx in range(max_pages):
                payload = {
                    "PageIndex": page_idx,
                    "PageSize": page_size,
                    "Category": [cat],
                    "KeyWords": "",
                    "SpecialType": 0,
                    "PortalBrand": "",
                    "Sort": 0,
                }
                r = requests.post(url, json=payload, headers=headers, timeout=15)
                r.raise_for_status()
                body = r.json()
                posts = body.get("Data") or body.get("data") or []
                if isinstance(posts, dict):
                    posts = posts.get("List") or posts.get("list") or posts.get("Items") or []
                if not isinstance(posts, list) or not posts:
                    break
                for p in posts:
                    if not isinstance(p, dict):
                        continue
                    pid = str(p.get("Id") or p.get("JobAdId") or "").strip()
                    title = str(p.get("JobAdName") or p.get("Name") or "").strip()
                    if not pid or not title:
                        continue
                    locs = p.get("LocNames")
                    if isinstance(locs, list):
                        city = "、".join([str(x) for x in locs[:3]]) or "国内多城市"
                    else:
                        city = str(locs or p.get("WorkPlace") or "国内多城市")
                    desc = str(p.get("Duty") or p.get("JobDuty") or "")
                    req = str(p.get("Require") or p.get("JobRequire") or "")
                    dept = str(p.get("ClassificationOne") or p.get("DeptName") or "")
                    results.append(
                        make_jd(
                            prefix=prefix,
                            pid=pid,
                            company=company,
                            title=title,
                            city=city,
                            url=f"{detail_base}?jobAdId={pid}",
                            desc=desc,
                            req=req,
                            extra=dept,
                        )
                    )
                if len(posts) < page_size:
                    break
                time.sleep(0.2)
        print(f"[Beisen:{company}] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[Beisen:{company}] skipped due to error: {e}", file=sys.stderr)
    return results


# ==============================================================================
# 通道 B：飞书招聘 Feishu Hire 公开分页接口
# 覆盖：小米 (mi.jobs.feishu.cn)、蔚来 NIO、小鹏汽车、字节跳动
# ==============================================================================
def fetch_feishu_hire_campus(
    company: str,
    prefix: str,
    host: str,
    website_path: str = "campus",
    max_pages: int = 8,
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
        print(f"[Feishu:{company}] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[Feishu:{company}] skipped due to error: {e}", file=sys.stderr)
    return results


# ==============================================================================
# 通道 C：@ha7ch/job-pro 官方公开接口桥接（GitHub Actions 自带 Node/npx）
# 专攻：华为/海思、比亚迪、海康威视、OPPO、小米、vivo、蔚来、宇树科技、中金
# ==============================================================================
def fetch_via_job_pro(
    company: str,
    prefix: str,
    slug: str,
    fallback_url: str,
    max_items: int = 180,
) -> List[Dict]:
    if not shutil.which("npx"):
        return []
    results = []
    try:
        cmd = ["npx", "-y", "@ha7ch/job-pro@latest", slug, "all", "--scope", "campus"]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=65)
        raw = (proc.stdout or "").strip()
        if not raw:
            return []
        # 提取 JSON 对象或数组
        start_idx = min([i for i in (raw.find("{"), raw.find("[")) if i != -1], default=-1)
        if start_idx == -1:
            return []
        parsed = json.loads(raw[start_idx:])
        posts = []
        if isinstance(parsed, list):
            posts = parsed
        elif isinstance(parsed, dict):
            for k in ("jobs", "data", "items", "list", "results", "positions"):
                if isinstance(parsed.get(k), list):
                    posts = parsed[k]
                    break
            if not posts and isinstance(parsed.get("data"), dict):
                for k in ("jobs", "items", "list", "results", "positions"):
                    if isinstance(parsed["data"].get(k), list):
                        posts = parsed["data"][k]
                        break
        for p in posts[:max_items]:
            if not isinstance(p, dict):
                continue
            pid = str(p.get("id") or p.get("jobId") or p.get("postId") or "").strip()
            title = str(p.get("title") or p.get("name") or p.get("positionName") or "").strip()
            if not title:
                continue
            city = p.get("location") or p.get("city") or p.get("locations") or "国内多城市"
            if isinstance(city, list):
                city = "、".join([str(x) for x in city[:3]])
            url = str(p.get("url") or p.get("applyUrl") or p.get("detailUrl") or fallback_url)
            desc = str(p.get("description") or p.get("duty") or p.get("summary") or "")
            req = str(p.get("requirement") or p.get("requirements") or "")
            dept = str(p.get("department") or p.get("category") or "")
            comp_name = company
            if company == "华为" and ("海思" in dept or "芯片" in title or "半导体" in dept):
                comp_name = "华为海思"
            results.append(
                make_jd(
                    prefix=prefix,
                    pid=pid or title,
                    company=comp_name,
                    title=title,
                    city=str(city),
                    url=url,
                    desc=desc,
                    req=req,
                    extra=dept,
                )
            )
        print(f"[job-pro:{company}] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[job-pro:{company}] skipped due to error: {e}", file=sys.stderr)
    return results


# ==============================================================================
# 通道 D：Moka 校招接口（大疆 DJI）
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
        headers = {**HEADERS, "Origin": "https://app.mokahr.com", "Referer": portal_url}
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
            data_node = r.json().get("data") or {}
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
        print(f"[Moka:{company}] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[Moka:{company}] skipped due to error: {e}", file=sys.stderr)
    return results


# ==============================================================================
# 通道 E：已验证互联网大厂直连接口（美团、腾讯、百度、阿里巴巴、京东、网易、小红书）
# ==============================================================================
def fetch_meituan_campus(max_pages: int = 5, page_size: int = 40) -> List[Dict]:
    results = []
    try:
        url = "https://zhaopin.meituan.com/api/official/job/getJobList"
        headers = {**HEADERS, "Origin": "https://zhaopin.meituan.com", "Referer": "https://zhaopin.meituan.com/web/campus"}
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
                    city = "、".join([str(c.get("name", "")) for c in city_list[:3] if isinstance(c, dict)]) or "北京/上海/成都"
                    results.append(
                        make_jd(
                            prefix="MT",
                            pid=pid,
                            company="美团",
                            title=title,
                            city=city,
                            url=f"https://zhaopin.meituan.com/web/position/detail?jobUnionId={pid}&highlightIdentifier=campus",
                            desc=str(p.get("jobDuty") or ""),
                            req=str(p.get("jobRequirement") or ""),
                        )
                    )
                if len(posts) < page_size:
                    break
                time.sleep(0.2)
        print(f"[美团] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[美团] skipped due to error: {e}", file=sys.stderr)
    return results


def fetch_tencent_campus(max_pages: int = 6, page_size: int = 50) -> List[Dict]:
    results = []
    try:
        headers = {**HEADERS, "Origin": "https://join.qq.com", "Referer": "https://join.qq.com/post.html"}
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
            data_node = (r.json() or {}).get("data")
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


def fetch_baidu_campus(max_pages: int = 5, page_size: int = 40) -> List[Dict]:
    results = []
    try:
        url = "https://talent.baidu.com/httservice/getPostListNew"
        headers = {**HEADERS, "Origin": "https://talent.baidu.com", "Referer": "https://talent.baidu.com/jobs/"}
        for rtype in ("GRADUATE", "INTERN"):
            for page_no in range(1, max_pages + 1):
                payload = {"recruitType": rtype, "pageSize": page_size, "curPage": page_no, "keyWord": "", "projectType": ""}
                r = requests.post(url, data=payload, headers=headers, timeout=15)
                r.raise_for_status()
                data_node = (r.json() or {}).get("data")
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
                    results.append(
                        make_jd(
                            prefix="DU",
                            pid=pid,
                            company="百度",
                            title=title,
                            city=str(p.get("workPlace") or "北京/上海/深圳")[:28],
                            url=f"https://talent.baidu.com/jobs/detail/{rtype}/{pid}",
                            desc=str(p.get("workContent") or ""),
                            req=str(p.get("serviceCondition") or ""),
                            extra=str(p.get("postType") or ""),
                        )
                    )
                if len(posts) < page_size:
                    break
                time.sleep(0.2)
        print(f"[百度] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[百度] skipped due to error: {e}", file=sys.stderr)
    return results


def fetch_alibaba_campus(max_pages: int = 5, page_size: int = 30) -> List[Dict]:
    results = []
    try:
        url = "https://talent.alibaba.com/position/search?_csrf="
        headers = {**HEADERS, "Origin": "https://campus-talent.alibaba.com", "Referer": "https://campus-talent.alibaba.com/"}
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
                city = "、".join([str(x) for x in locs[:3]]) if isinstance(locs, list) else str(locs or "杭州/北京/上海")
                results.append(
                    make_jd(
                        prefix="ALI",
                        pid=pid,
                        company="阿里巴巴",
                        title=title,
                        city=city,
                        url=f"https://campus-talent.alibaba.com/campus/position/{pid}",
                        desc=str(p.get("description") or ""),
                        req=str(p.get("requirement") or ""),
                        extra=str(p.get("categoryName") or ""),
                    )
                )
            if len(posts) < page_size:
                break
            time.sleep(0.2)
        print(f"[阿里巴巴] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[阿里巴巴] skipped due to error: {e}", file=sys.stderr)
    return results


def fetch_jd_campus(max_pages: int = 5, page_size: int = 30) -> List[Dict]:
    results = []
    try:
        url = "https://campus.jd.com/api/wx/position/page"
        headers = {**HEADERS, "Origin": "https://campus.jd.com", "Referer": "https://campus.jd.com/"}
        for page_idx in range(1, max_pages + 1):
            r = requests.post(
                url,
                json={"pageSize": page_size, "pageIndex": page_idx, "parameter": {"positionName": "", "planIdList": []}},
                headers=headers,
                timeout=15,
            )
            r.raise_for_status()
            data_node = (r.json() or {}).get("body") or (r.json() or {}).get("data") or {}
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
                results.append(
                    make_jd(
                        prefix="JD",
                        pid=pid,
                        company="京东",
                        title=title,
                        city=str(p.get("workCity") or p.get("cityName") or "北京/上海/成都")[:28],
                        url=f"https://campus.jd.com/#/details?id={pid}",
                        desc=str(p.get("workContent") or p.get("jobDuty") or ""),
                        req=str(p.get("qualification") or p.get("jobRequirement") or ""),
                    )
                )
            if len(posts) < page_size:
                break
            time.sleep(0.2)
        print(f"[京东] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[京东] skipped due to error: {e}", file=sys.stderr)
    return results


def fetch_netease_campus(max_pages: int = 5, page_size: int = 30) -> List[Dict]:
    results = []
    try:
        url = "https://campus.163.com/api/campus/position/list"
        headers = {**HEADERS, "Origin": "https://campus.163.com", "Referer": "https://campus.163.com/"}
        for page_no in range(1, max_pages + 1):
            r = requests.post(url, json={"currentPage": page_no, "pageSize": page_size, "keyword": ""}, headers=headers, timeout=15)
            r.raise_for_status()
            data_node = (r.json() or {}).get("data") or {}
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
                wp = p.get("workPlaceNameList")
                city = "、".join([str(x) for x in wp[:3]]) if isinstance(wp, list) else str(p.get("workPlace") or "杭州/广州/北京/上海")
                results.append(
                    make_jd(
                        prefix="NT",
                        pid=pid,
                        company="网易",
                        title=title,
                        city=city,
                        url=f"https://campus.163.com/app/job/position?id={pid}",
                        desc=str(p.get("description") or p.get("jobDuty") or ""),
                        req=str(p.get("requirement") or ""),
                    )
                )
            if len(posts) < page_size:
                break
            time.sleep(0.2)
        print(f"[网易] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[网易] skipped due to error: {e}", file=sys.stderr)
    return results


def fetch_xiaohongshu_campus(max_pages: int = 5, page_size: int = 30) -> List[Dict]:
    results = []
    try:
        url = "https://job.xiaohongshu.com/websiterecruit/position/pageQueryPosition"
        headers = {**HEADERS, "Origin": "https://job.xiaohongshu.com", "Referer": "https://job.xiaohongshu.com/campus"}
        for page_no in range(1, max_pages + 1):
            r = requests.post(
                url,
                json={"recruitType": "campus", "pageNum": page_no, "pageSize": page_size, "positionName": ""},
                headers=headers,
                timeout=15,
            )
            r.raise_for_status()
            posts = ((r.json() or {}).get("data") or {}).get("list") or []
            if not isinstance(posts, list) or not posts:
                break
            for p in posts:
                if not isinstance(p, dict):
                    continue
                pid = str(p.get("positionId") or p.get("id") or "").strip()
                title = str(p.get("positionName") or p.get("name") or "").strip()
                if not pid or not title:
                    continue
                results.append(
                    make_jd(
                        prefix="XHS",
                        pid=pid,
                        company="小红书",
                        title=title,
                        city=str(p.get("workplace") or p.get("city") or "上海/北京")[:28],
                        url=f"https://job.xiaohongshu.com/campus/position/{pid}",
                        desc=str(p.get("duty") or p.get("description") or ""),
                        req=str(p.get("qualification") or p.get("requirement") or ""),
                    )
                )
            if len(posts) < page_size:
                break
            time.sleep(0.2)
        print(f"[小红书] fetched {len(results)} campus JDs")
    except Exception as e:
        print(f"[小红书] skipped due to error: {e}", file=sys.stderr)
    return results


def fetch_with_fallback(primary_fn, fallback_fn) -> List[Dict]:
    items = primary_fn()
    if items:
        return items
    return fallback_fn()


def main():
    # 第一优先级：半导体、通信、硬件、智驾、新能源实体产业大厂（确保永远不会被互联网海量 JD 挤掉截断）
    hardware_fetchers = [
        # 半导体与芯片（北森 Beisen 官方直连）
        ("中芯国际", lambda: fetch_beisen_campus("中芯国际", "SMIC", "smics.zhiye.com", "https://smics.zhiye.com/campus/detail", max_pages=8)),
        ("奕斯伟芯片", lambda: fetch_beisen_campus("奕斯伟芯片", "ESW", "eswin.zhiye.com", "https://eswin.zhiye.com/campus/detail", max_pages=6)),
        ("晶晨半导体", lambda: fetch_beisen_campus("晶晨半导体", "AML", "amlogicsh.zhiye.com", "https://amlogicsh.zhiye.com/campus/detail", max_pages=6)),
        ("芯海科技", lambda: fetch_beisen_campus("芯海科技", "CS", "chipsea.zhiye.com", "https://chipsea.zhiye.com/campus/detail", max_pages=4)),
        # 通信与智能终端（北森 + 飞书 + job-pro）
        ("vivo", lambda: fetch_with_fallback(
            lambda: fetch_beisen_campus("vivo", "VIVO", "hr-campus.vivo.com", "https://hr-campus.vivo.com/campus/detail", max_pages=8),
            lambda: fetch_beisen_campus("vivo", "VIVO", "vivocareer.zhiye.com", "https://vivocareer.zhiye.com/campus/detail", max_pages=8),
        )),
        ("京东方 BOE", lambda: fetch_beisen_campus("京东方 BOE", "BOE", "boe.zhiye.com", "https://boe.zhiye.com/campus/detail", max_pages=8)),
        ("小米", lambda: fetch_with_fallback(
            lambda: fetch_feishu_hire_campus("小米", "XM", "mi.jobs.feishu.cn", "campus", max_pages=8, page_size=40),
            lambda: fetch_via_job_pro("小米", "XM", "xiaomi", "https://hr.xiaomi.com/website/campus.html"),
        )),
        ("华为/海思", lambda: fetch_via_job_pro("华为", "HW", "huawei", "https://career.huawei.com/cn/campus-recruitment")),
        ("OPPO", lambda: fetch_via_job_pro("OPPO", "OPPO", "oppo", "https://careers.oppo.com/campus")),
        ("海康威视", lambda: fetch_via_job_pro("海康威视", "HK", "hikvision", "https://campushr.hikvision.com/")),
        # 智驾、低空机器人与新能源汽车
        ("蔚来 NIO", lambda: fetch_with_fallback(
            lambda: fetch_feishu_hire_campus("蔚来 NIO", "NIO", "nio.jobs.feishu.cn", "campus", max_pages=8, page_size=40),
            lambda: fetch_via_job_pro("蔚来 NIO", "NIO", "nio", "https://campus.nio.com/"),
        )),
        ("小鹏汽车", lambda: fetch_feishu_hire_campus("小鹏汽车", "XP", "xiaopeng.jobs.feishu.cn", "campus", max_pages=6, page_size=40)),
        ("比亚迪", lambda: fetch_via_job_pro("比亚迪", "BYD", "byd", "https://job.byd.com/")),
        ("大疆 DJI", lambda: fetch_moka_campus("大疆 DJI", "DJI", "dji", 143359, "https://we.dji.com/zh-CN/campus/recruitment", max_pages=8)),
        ("宇树科技", lambda: fetch_via_job_pro("宇树科技", "UT", "unitree", "https://www.unitree.com/")),
        # 金融科技与商业
        ("中金公司", lambda: fetch_via_job_pro("中金公司", "CICC", "cicc", "https://cicc.com/")),
    ]

    # 第二优先级：互联网与 AI 大厂（每家均衡抓取，避免单一公司霸屏）
    internet_fetchers = [
        ("字节跳动", lambda: fetch_feishu_hire_campus("字节跳动", "BD", "jobs.bytedance.com", "campus", max_pages=6, page_size=40)),
        ("腾讯", lambda: fetch_tencent_campus(max_pages=6, page_size=50)),
        ("美团", lambda: fetch_meituan_campus(max_pages=4, page_size=40)),
        ("阿里巴巴", lambda: fetch_alibaba_campus(max_pages=5, page_size=30)),
        ("百度", lambda: fetch_baidu_campus(max_pages=4, page_size=40)),
        ("京东", lambda: fetch_with_fallback(
            lambda: fetch_jd_campus(max_pages=5, page_size=30),
            lambda: fetch_via_job_pro("京东", "JD", "jd", "https://campus.jd.com/"),
        )),
        ("网易", lambda: fetch_with_fallback(
            lambda: fetch_netease_campus(max_pages=5, page_size=30),
            lambda: fetch_via_job_pro("网易", "NT", "netease", "https://campus.163.com/"),
        )),
        ("小红书", lambda: fetch_with_fallback(
            lambda: fetch_xiaohongshu_campus(max_pages=5, page_size=30),
            lambda: fetch_via_job_pro("小红书", "XHS", "xiaohongshu", "https://campus.xiaohongshu.com/"),
        )),
    ]

    all_jds: List[Dict] = []
    sources: List[str] = []

    for name, fn in hardware_fetchers + internet_fetchers:
        items = fn()
        if items:
            all_jds.extend(items)
            sources.append(name)

    if not all_jds:
        print("No live JDs fetched today; keeping existing data/live_jds.json untouched.")
        return

    deduped = []
    seen = set()
    for j in all_jds:
        u = f"{j.get('company')}|{j.get('title')}|{j.get('url')}"
        if u in seen:
            continue
        seen.add(u)
        deduped.append(j)

    # 最高保留 3000 条（硬核实体产业排在最前，互联网排在后，绝不截断半导体/硬件/智驾/通信岗位）
    final_jds = deduped[:3000]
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
