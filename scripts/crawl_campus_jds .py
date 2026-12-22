#!/usr/bin/env python3
"""
Career Atlas 每日国内校招 JD 精选同步脚本 (v5 - 200份精选 · 严格行业大厂白名单)
- 运行环境：GitHub Actions (每日北京时间 07:00 自动触发，支持手动触发)
- 核心规则（100% 对齐前端 7 大行业板块与各行业列举大厂）：
  1. 总量严格控制在 200 份以内（每行业精选约 28~29 份，干净清爽、有说服力）
  2. 严格行业-企业白名单：每个行业只放入该行业页面下方明确列举的大厂岗位，其他厂一律不入库
  3. 严格岗位对口校验：例如“半导体与芯片”里的小米/OPPO/vivo/海康威视，只允许芯片/IC/硬件/射频/工艺等硬核对口岗位，严禁泛软件/运营/营销混入
  4. 按“企业 + Level 2 细分方向”双维度轮询均衡配额，杜绝单厂刷屏
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Set, Tuple
from urllib.parse import unquote

import requests

OUT_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "live_jds.json",
)
BJ_TZ = timezone(timedelta(hours=8))

TARGET_TOTAL = 200

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
}

# ==============================================================================
# 1. 七大行业板块严格企业白名单（100% 对应前端截图下方列举的大厂）
# ==============================================================================
INDUSTRY_SPECS: Dict[str, Dict] = {
    "ind-semi": {
        "name": "半导体与芯片",
        "quota": 28,
        "companies": {"华为海思", "华为", "紫光展锐", "中芯国际", "小米", "OPPO", "vivo", "海康威视"},
        "careers": {
            "digital-ic", "ic-verif", "ic-backend", "ic-dft",
            "analog-ic", "analog-layout", "rf-ic", "fpga-eng", "eda-algo",
            "process-eng", "equip-eng", "ic-test-pe", "chip-sales", "fae",
        },
        # 小米/OPPO/vivo/海康/华为 进半导体板块必须命中强芯片/IC/半导体关键词
        "strict_title_re": re.compile(
            r"芯片|半导体|\bic\b|\brtl\b|\basic\b|\bfpga\b|\bsoc\b|晶圆|光刻|\beda\b|"
            r"版图|\bdft\b|微电子|封测|电源管理芯片|pmic|射频芯片|模拟电路|数字前端|数字后端|"
            r"芯片验证|芯片设计|芯片测试|\bate\b|isp|npu|cpu|gpu|基带|存储芯片|ddr|serdes",
            flags=re.I,
        ),
    },
    "ind-comm": {
        "name": "通信与智能终端",
        "quota": 28,
        "companies": {"华为", "华为海思", "中兴通讯", "小米", "OPPO", "vivo", "海康威视", "美的集团", "京东方 BOE"},
        "careers": {
            "comm-eng", "comm-protocol", "rf-antenna", "optical-comm",
            "hw-circuit", "embedded-eng", "network-eng", "fae",
        },
        "strict_title_re": re.compile(
            r"通信|无线|5g|6g|射频|天线|光通信|光模块|光学|光电|基带|协议栈|硬件|单板|pcb|"
            r"嵌入式|驱动|bsp|固件|firmware|网络工程师|数通|声学|影像|显示|热设计|电源",
            flags=re.I,
        ),
    },
    "ind-internet": {
        "name": "互联网与云服务",
        "quota": 30,
        "companies": {"字节跳动", "腾讯", "阿里巴巴", "美团", "京东", "网易", "小红书", "百度"},
        "careers": {
            "backend-dev", "frontend-dev", "mobile-dev", "audio-video",
            "cloud-eng", "sdet-qa", "sre-devops", "sec-eng", "data-eng",
            "product-manager", "user-research", "product-ops", "cloud-sales", "solutions-architect",
        },
        "strict_title_re": None,
    },
    "ind-ai": {
        "name": "人工智能与大模型",
        "quota": 30,
        "companies": {"字节跳动", "腾讯", "百度", "阿里巴巴", "华为", "华为海思", "小米", "小红书"},
        "careers": {
            "llm-algo", "cv-eng", "ml-eng", "ai-infra", "ai-compiler",
            "inference-opt", "agent-dev", "ai-pm",
        },
        "strict_title_re": re.compile(
            r"\bai\b|大模型|llm|nlp|多模态|aigc|机器学习|深度学习|视觉|cv|算法|"
            r"agent|智能体|rag|推理|训练|算子|cuda|编译器|hpc|mlsys|ai\s*infra|推荐|搜索|语音",
            flags=re.I,
        ),
    },
    "ind-auto": {
        "name": "智驾与低空机器人",
        "quota": 28,
        "companies": {"比亚迪", "蔚来 NIO", "华为", "小米", "大疆 DJI", "海康威视"},
        "careers": {
            "ad-perception", "ad-pnc", "robotics-algo", "motion-control",
            "robotics-sys", "bms-auto", "embedded-eng",
        },
        "strict_title_re": re.compile(
            r"智驾|自动驾驶|感知|规控|规划控制|pnc|slam|激光雷达|lidar|点云|定位|建图|"
            r"机器人|具身|飞控|无人机|运动控制|伺服|三电|bms|动力电池|电驱|电控|底盘|整车|座舱|车控|汽车电子|汽车|车辆",
            flags=re.I,
        ),
    },
    "ind-finance": {
        "name": "金融科技与商业",
        "quota": 28,
        "companies": {"腾讯", "字节跳动", "美团", "京东", "网易", "小红书"},
        "careers": {
            "fintech-dev", "quant-research", "business-analyst",
            "consultant", "account-manager", "solution-sales", "overseas-sales", "brand-marketing",
        },
        "strict_title_re": re.compile(
            r"金融|支付|清结算|风控|量化|商业分析|商分|策略分析|经营分析|数据分析|财务分析|"
            r"咨询|顾问|战略|行研|大客户|客户经理|客户成功|商务|bd|销售|海外|出海|渠道|品牌|市场|营销|公关",
            flags=re.I,
        ),
    },
    "ind-energy": {
        "name": "能源工业与科研",
        "quota": 28,
        "companies": {"比亚迪", "美的集团", "华为", "京东方 BOE", "海康威视", "中芯国际"},
        "careers": {
            "power-elec", "electrical-eng", "automation-eng", "industrial-sw",
            "academic-researcher", "brand-marketing", "process-eng", "equip-eng",
        },
        "strict_title_re": re.compile(
            r"能源|电力电子|电气|强电|电源|逆变|储能|充电|光伏|电网|电机|电池|自动化|工控|plc|"
            r"智能制造|工业软件|cad|cae|仿真|研究员|科学家|博士|工艺|设备|制程|材料|热设计|结构",
            flags=re.I,
        ),
    },
}

# ==============================================================================
# 2. 全部 62 个 Career Atlas 职业 ID 精确匹配规则
# ==============================================================================
CAREER_RULES = [
    # 半导体与芯片
    ("ic-dft", "DFT 可测性设计工程师", r"\bdft\b|可测性设计|扫描链|atpg|mbist"),
    ("ic-backend", "数字 IC 后端实现工程师", r"数字.*后端|物理设计|后端实现|布局布线|\bapr\b|静态时序|\bsta\b|综合.*后端"),
    ("analog-layout", "模拟版图设计工程师", r"版图|layout|掩膜"),
    ("eda-algo", "EDA 算法研发工程师", r"\beda\b|电子设计自动化|寄生参数|仿真器开发"),
    ("ic-verif", "IC 验证工程师", r"ic验证|芯片验证|数字验证|\buvm\b|soc验证|验证工程师.*芯片|芯片.*验证"),
    ("rf-ic", "射频 IC 设计工程师", r"射频ic|rfic|射频芯片|毫米波芯片"),
    ("analog-ic", "模拟 IC 设计工程师", r"模拟ic|模拟芯片|模拟电路设计|电源管理芯片|pmic|serdes|\badc\b|\bdac\b|\bpll\b"),
    ("fpga-eng", "FPGA 逻辑开发工程师", r"\bfpga\b|原型验证|可编程逻辑"),
    ("ic-test-pe", "芯片测试与产品工程师 (ATE/PE)", r"\bate\b|芯片测试|晶圆测试|封装测试|失效分析|良率|芯片.*pe"),
    ("process-eng", "工艺工程师", r"晶圆工艺|半导体工艺|光刻|刻蚀|薄膜|制程工艺|工艺整合|\bpie\b|工艺工程师|工艺研发"),
    ("equip-eng", "设备工程师", r"半导体设备|机台维护|厂务|装备研发|设备工程师|制程设备"),
    ("digital-ic", "数字 IC 设计工程师", r"数字ic|数字前端|\brtl\b|verilog|systemverilog|soc设计|芯片设计|芯片架构|微架构|cpu设计|gpu设计|npu设计|\basic\b|isp芯片|芯片研发"),
    ("chip-sales", "芯片销售", r"芯片.*销售|半导体.*销售|器件.*销售"),

    # 通信与硬件
    ("optical-comm", "光通信与光模块工程师", r"光通信|光模块|光电|光器件|光学设计|光学工程师|光纤|激光器|显示光学|影像光学"),
    ("rf-antenna", "射频与天线工程师", r"射频|天线|\brf\b|微波|电磁兼容|\bemc\b|无源器件"),
    ("comm-protocol", "通信协议栈开发工程师", r"协议栈|5g协议|6g协议|核心网协议|基站软件|物理层软件|lte|nr协议|无线协议"),
    ("comm-eng", "通信工程师", r"通信算法|基带|无线通信|信号处理|\bdsp\b|通信系统|信道编码|通信工程师|调制解调"),
    ("hw-circuit", "单板硬件电路工程师", r"单板|硬件电路|硬件开发|硬件工程师|\bpcb\b|原理图|信号完整性|电源硬件|电路设计|硬件测试|电子硬件|主板硬件|硬件系统"),

    # 智驾、机器人与新能源
    ("ad-perception", "自动驾驶感知算法工程师", r"自动驾驶.*感知|智驾.*感知|感知算法|激光雷达|lidar|点云|多传感器融合|\bbev\b|occupancy"),
    ("ad-pnc", "自动驾驶规控算法工程师 (PnC)", r"规控|规划控制|决策规划|\bpnc\b|轨迹规划|自动驾驶.*控制|智驾.*规划"),
    ("bms-auto", "新能源三电与 BMS 工程师", r"\bbms\b|三电|动力电池|电驱|电控|电池管理|电机控制|新能源汽车|整车控制|\bvcu\b|底盘控制|热管理"),
    ("robotics-algo", "机器人算法工程师", r"机器人算法|具身智能|\bslam\b|导航算法|机械臂算法|人形机器人|强化学习.*机器人"),
    ("motion-control", "运动控制工程师", r"运动控制|伺服控制|飞控|飞行控制|控制算法|pid控制|动力学控制|云台控制"),
    ("robotics-sys", "机器人系统工程师", r"机器人系统|整机系统|机电一体化|无人机系统|ros2|机器人开发|机器人硬件|机器人"),
    ("embedded-eng", "嵌入式工程师", r"嵌入式|单片机|stm32|rtos|驱动开发|\bbsp\b|固件|firmware|底层软件|车控|\bmcu\b|linux内核|内核开发|操作系统开发|ddr软件"),

    # 能源与工业
    ("power-elec", "电力电子工程师", r"电力电子|逆变器|变流器|开关电源|功率器件|igbt|\bsic\b|储能硬件|充电桩|电源研发|电源工程师"),
    ("electrical-eng", "电气工程师", r"电气工程师|电气设计|强电|配电|高压|电网|电机设计|电磁设计|结构工程师|热设计"),
    ("automation-eng", "自动化工程师", r"自动化|plc|工业控制|工控|智能制造|产线自动化|仪器仪表|测控"),
    ("industrial-sw", "工业软件工程师", r"工业软件|\bcad\b|\bcae\b|\bcam\b|\bmes\b|仿真软件|数字孪生|图形学引擎"),

    # AI 与大模型
    ("ai-compiler", "AI 编译器工程师", r"ai编译器|编译器|mlir|tvm|triton|算子开发|算子优化|图编译"),
    ("inference-opt", "推理优化工程师", r"推理优化|推理加速|模型压缩|量化部署|tensorrt|vllm|端侧部署|推理引擎"),
    ("ai-infra", "AI Infra 工程师", r"ai\s*infra|大模型基础架构|训练框架|分布式训练|算力集群|cuda|高性能计算|\bhpc\b|机器学习系统|mlsys|智算"),
    ("agent-dev", "AI Agent / AI 应用开发工程师", r"agent|智能体|\brag\b|大模型应用|ai应用开发|llm应用|prompt工程|多智能体"),
    ("llm-algo", "大模型算法工程师", r"大模型|\bllm\b|\bnlp\b|自然语言|多模态|aigc|预训练|后训练|对齐|rlhf|生成式ai|语音算法"),
    ("cv-eng", "计算机视觉工程师", r"计算机视觉|视觉算法|图像算法|\bcv\b|ocr|目标检测|视频理解|三维重建|渲染|图形算法"),
    ("ml-eng", "机器学习工程师", r"机器学习|推荐算法|搜广推|搜索算法|广告算法|风控算法|策略算法|数据挖掘|运筹优化|算法工程师"),
    ("academic-researcher", "科研人员与高校深造方向", r"研究员|科学家|博士后|前沿研究|实验室研究|research\s*scientist"),

    # 软件与云服务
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

    # 产品与体验
    ("ai-pm", "AI 产品经理", r"ai\s*产品|大模型产品|aigc.*产品|智能体.*产品|算法产品|智能硬件产品"),
    ("user-research", "用户研究员", r"用户研究|用研|体验研究|交互设计|ui设计|ux设计|视觉设计|工业设计|设计师"),
    ("product-manager", "产品经理", r"产品经理|产品策划|b端产品|c端产品|策略产品|商业化产品|数据产品|硬件产品|产品规划|产品助理"),

    # 售前、FAE、销售、咨询与运营
    ("fae", "FAE 现场应用工程师", r"\bfae\b|现场应用|应用工程师|技术支持工程师|客户技术支持"),
    ("solutions-architect", "解决方案架构师", r"解决方案架构|售前|解决方案工程师|\bsa\b|架构师|技术方案"),
    ("cloud-sales", "云服务销售", r"云.*销售|云业务拓展|saas.*销售|云计算.*客户经理"),
    ("overseas-sales", "海外销售", r"海外.*销售|出海|国际.*商务|海外.*拓展|国际化.*销售|海外市场|驻外"),
    ("solution-sales", "解决方案销售", r"解决方案销售|大客户销售|技术销售|政企销售|b2b销售|商业化销售|销售工程师|销售培训生"),
    ("account-manager", "客户经理", r"客户经理|客户成功|\bam\b|\bkam\b|\bcsm\b|商务拓展|\bbd\b|渠道经理|生态合作"),
    ("consultant", "管理与战略咨询顾问", r"咨询|顾问|战略分析|战略规划|投资分析|行研|行业研究|项目管理|pmo|项目经理|交付经理"),
    ("business-analyst", "商业分析师", r"商业分析|商分|策略分析|经营分析|数据分析师|财务分析|经分|商业化分析"),
    ("brand-marketing", "科技市场与品牌经理", r"品牌|市场营销|公关|\bpr\b|整合营销|产品营销|pmm|市场策划|内容营销|广告投放|市场专员"),
    ("product-ops", "产品运营", r"运营|增长|内容运营|产品运营|用户运营|生态运营|活动运营|电商运营|商家运营|社区运营|供应链"),

    # 兜底
    ("backend-dev", "后端开发工程师", r"后端|服务端|golang|java|c\+\+|python|rust|系统开发|全栈|软件开发|研发工程师|开发工程师|sde"),
]

# 所有允许出现在前端 7 大行业的公司总白名单
ALL_WHITELIST_COMPANIES: Set[str] = set()
for spec in INDUSTRY_SPECS.values():
    ALL_WHITELIST_COMPANIES.update(spec["companies"])


def classify_career(title: str, desc: str = "", extra: str = "") -> Tuple[str, str]:
    t_lower = (title or "").lower()
    for cid, cname, pat in CAREER_RULES:
        if re.search(pat, t_lower, flags=re.I):
            return cid, cname
    combined = f"{title} {extra} {(desc or '')[:120]}".lower()
    for cid, cname, pat in CAREER_RULES:
        if re.search(pat, combined, flags=re.I):
            return cid, cname
    return "backend-dev", "后端开发工程师"


def match_industry(jd: Dict) -> List[str]:
    """返回该 JD 严格符合（企业白名单 + 职业归属 + 强关键词）的所有行业 ID"""
    company = jd["company"]
    cid = jd["careerId"]
    title = jd["title"]
    matched = []
    # 按专精行业优先顺序检查
    order = ["ind-semi", "ind-auto", "ind-comm", "ind-energy", "ind-ai", "ind-finance", "ind-internet"]
    for ind_id in order:
        spec = INDUSTRY_SPECS[ind_id]
        if company not in spec["companies"]:
            continue
        if cid not in spec["careers"]:
            continue
        strict_re = spec.get("strict_title_re")
        if strict_re is not None and not strict_re.search(title):
            continue
        matched.append(ind_id)
    return matched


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
# 各类校招官方接口抓取器（仅抓取白名单内的大厂）
# ==============================================================================
def fetch_beisen_campus(
    company: str,
    prefix: str,
    host: str,
    detail_base: str,
    max_pages: int = 8,
    page_size: int = 30,
) -> List[Dict]:
    results = []
    url = f"https://{host}/api/Jobad/GetJobAdPageList"
    headers = {**HEADERS, "Origin": f"https://{host}", "Referer": f"https://{host}/campus/jobs"}
    try:
        for cat in ("2", "3"):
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
                    city = "、".join([str(x) for x in locs[:3]]) if isinstance(locs, list) else str(locs or "国内多城市")
                    results.append(
                        make_jd(
                            prefix=prefix,
                            pid=pid,
                            company=company,
                            title=title,
                            city=city,
                            url=f"{detail_base}?jobAdId={pid}",
                            desc=str(p.get("Duty") or p.get("JobDuty") or ""),
                            req=str(p.get("Require") or p.get("JobRequire") or ""),
                            extra=str(p.get("ClassificationOne") or p.get("DeptName") or ""),
                        )
                    )
                if len(posts) < page_size:
                    break
                time.sleep(0.15)
        print(f"[Beisen:{company}] raw fetched {len(results)}")
    except Exception as e:
        print(f"[Beisen:{company}] skipped: {e}", file=sys.stderr)
    return results


def fetch_feishu_hire_campus(
    company: str,
    prefix: str,
    host: str,
    website_path: str = "campus",
    max_pages: int = 8,
    page_size: int = 40,
) -> List[Dict]:
    results = []
    try:
        sess = requests.Session()
        bh = {
            **HEADERS,
            "Origin": f"https://{host}",
            "Referer": f"https://{host}/{website_path}/position",
            "website-path": website_path,
        }
        tk = sess.post(f"https://{host}/api/v1/csrf/token", json={"portal_entrance": 1}, headers=bh, timeout=12)
        csrf = ""
        if tk.ok:
            try:
                csrf = (tk.json().get("data") or {}).get("token") or ""
            except Exception:
                pass
        if not csrf:
            csrf = unquote(sess.cookies.get("atsx-csrf-token", ""))
        rh = {**bh, **({"x-csrf-token": csrf} if csrf else {})}

        for page in range(max_pages):
            payload = {
                "keyword": "",
                "limit": page_size,
                "offset": page * page_size,
                "job_category_id_list": [],
                "location_code_list": [],
                "subject_id_list": [],
                "recruitment_id_list": [],
                "portal_type": 3,
                "portal_entrance": 1,
            }
            r = sess.post(f"https://{host}/api/v1/search/job/posts", json=payload, headers=rh, timeout=15)
            r.raise_for_status()
            posts = (r.json().get("data") or {}).get("job_post_list") or []
            if not posts:
                break
            for p in posts:
                if not isinstance(p, dict):
                    continue
                pid = str(p.get("id") or "").strip()
                title = str(p.get("title") or "").strip()
                if not pid or not title:
                    continue
                ci = p.get("city_info")
                city = str(ci.get("name") if isinstance(ci, dict) else "") or "国内多城市"
                cat = p.get("job_category")
                cat_name = str(cat.get("name") if isinstance(cat, dict) else "")
                results.append(
                    make_jd(
                        prefix=prefix,
                        pid=pid,
                        company=company,
                        title=title,
                        city=city,
                        url=f"https://{host}/{website_path}/position/{pid}/detail",
                        desc=str(p.get("description") or ""),
                        req=str(p.get("requirement") or ""),
                        extra=cat_name,
                    )
                )
            if len(posts) < page_size:
                break
            time.sleep(0.15)
        print(f"[Feishu:{company}] raw fetched {len(results)}")
    except Exception as e:
        print(f"[Feishu:{company}] skipped: {e}", file=sys.stderr)
    return results


def fetch_via_job_pro(company: str, prefix: str, slug: str, fallback_url: str) -> List[Dict]:
    if not shutil.which("npx"):
        return []
    results = []
    try:
        proc = subprocess.run(
            ["npx", "-y", "@ha7ch/job-pro@latest", slug, "all", "--scope", "campus"],
            capture_output=True,
            text=True,
            timeout=65,
        )
        raw = (proc.stdout or "").strip()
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
        for p in posts:
            if not isinstance(p, dict):
                continue
            pid = str(p.get("id") or p.get("jobId") or p.get("postId") or "").strip()
            title = str(p.get("title") or p.get("name") or p.get("positionName") or "").strip()
            if not title:
                continue
            city = p.get("location") or p.get("city") or p.get("locations") or "国内多城市"
            if isinstance(city, list):
                city = "、".join([str(x) for x in city[:3]])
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
                    url=str(p.get("url") or p.get("applyUrl") or p.get("detailUrl") or fallback_url),
                    desc=str(p.get("description") or p.get("duty") or p.get("summary") or ""),
                    req=str(p.get("requirement") or p.get("requirements") or ""),
                    extra=dept,
                )
            )
        print(f"[job-pro:{company}] raw fetched {len(results)}")
    except Exception as e:
        print(f"[job-pro:{company}] skipped: {e}", file=sys.stderr)
    return results


def fetch_moka_campus(company: str, prefix: str, org_id: str, site_id: int, portal_url: str) -> List[Dict]:
    results = []
    try:
        url = "https://app.mokahr.com/api/outer/ats-jc-apply/website/jobs"
        headers = {**HEADERS, "Origin": "https://app.mokahr.com", "Referer": portal_url}
        for page_no in range(6):
            r = requests.post(
                url,
                json={"limit": 30, "offset": page_no * 30, "siteId": site_id, "orgId": org_id, "site": "campus", "needStat": False},
                headers=headers,
                timeout=15,
            )
            r.raise_for_status()
            posts = ((r.json().get("data") or {}).get("jobs")) or []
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
                city = "、".join([str(x.get("address") or x.get("city") or "") for x in locs[:3] if isinstance(x, dict)]) or "深圳/上海/北京"
                dept = (p.get("department") or {}).get("name") if isinstance(p.get("department"), dict) else ""
                results.append(
                    make_jd(
                        prefix=prefix,
                        pid=pid,
                        company=company,
                        title=title,
                        city=city,
                        url=f"https://app.mokahr.com/campus-recruitment/{org_id}/{site_id}#/job/{pid}",
                        desc=str(p.get("description") or f"所属部门：{dept or company}"),
                        req=str(p.get("requirement") or f"详见{company}校招官网"),
                        extra=str(dept or ""),
                    )
                )
            if len(posts) < 30:
                break
            time.sleep(0.15)
        print(f"[Moka:{company}] raw fetched {len(results)}")
    except Exception as e:
        print(f"[Moka:{company}] skipped: {e}", file=sys.stderr)
    return results


def fetch_meituan_campus() -> List[Dict]:
    results = []
    try:
        url = "https://zhaopin.meituan.com/api/official/job/getJobList"
        headers = {**HEADERS, "Origin": "https://zhaopin.meituan.com", "Referer": "https://zhaopin.meituan.com/web/campus"}
        for job_code in ("2", "3"):
            for page_no in range(1, 5):
                payload = {
                    "page": {"pageNo": page_no, "pageSize": 40},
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
                    city = "、".join([str(c.get("name", "")) for c in (p.get("cityList") or [])[:3] if isinstance(c, dict)]) or "北京/上海/成都"
                    results.append(
                        make_jd("MT", pid, "美团", title, city,
                                f"https://zhaopin.meituan.com/web/position/detail?jobUnionId={pid}&highlightIdentifier=campus",
                                str(p.get("jobDuty") or ""), str(p.get("jobRequirement") or ""))
                    )
                if len(posts) < 40:
                    break
                time.sleep(0.15)
        print(f"[美团] raw fetched {len(results)}")
    except Exception as e:
        print(f"[美团] skipped: {e}", file=sys.stderr)
    return results


def fetch_tencent_campus() -> List[Dict]:
    results = []
    try:
        headers = {**HEADERS, "Origin": "https://join.qq.com", "Referer": "https://join.qq.com/post.html"}
        for page_idx in range(1, 6):
            ts = int(time.time() * 1000)
            r = requests.post(
                f"https://join.qq.com/api/v1/position/searchPosition?timestamp={ts}",
                json={
                    "projectIdList": [], "projectMappingIdList": [1, 2, 14], "keyword": "",
                    "bgList": [], "workCountryType": 0, "workCityList": [], "recruitCityList": [],
                    "positionFidList": [], "pageIndex": page_idx, "pageSize": 50,
                },
                headers=headers, timeout=15,
            )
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
                wc = p.get("workCities")
                city = "、".join([str(x) for x in wc[:3]]) if isinstance(wc, list) else str(wc or "深圳/国内多城市")
                fam = str(p.get("positionFamily") or "")
                proj = str(p.get("projectName") or "腾讯校园招聘")
                results.append(
                    make_jd("TX", pid, "腾讯", title, city,
                            f"https://join.qq.com/post_detail.html?postid={pid}",
                            f"所属方向：{fam}，详见腾讯校招原页岗位职责",
                            f"招聘项目：{proj}，面向海内外高校应届生/实习生", fam)
                )
            if len(posts) < 50:
                break
            time.sleep(0.15)
        print(f"[腾讯] raw fetched {len(results)}")
    except Exception as e:
        print(f"[腾讯] skipped: {e}", file=sys.stderr)
    return results


def fetch_baidu_campus() -> List[Dict]:
    results = []
    try:
        url = "https://talent.baidu.com/httservice/getPostListNew"
        headers = {**HEADERS, "Origin": "https://talent.baidu.com", "Referer": "https://talent.baidu.com/jobs/"}
        for rtype in ("GRADUATE", "INTERN"):
            for page_no in range(1, 5):
                r = requests.post(
                    url,
                    data={"recruitType": rtype, "pageSize": 40, "curPage": page_no, "keyWord": "", "projectType": ""},
                    headers=headers, timeout=15,
                )
                r.raise_for_status()
                posts = ((r.json() or {}).get("data") or {}).get("list") or []
                if not isinstance(posts, list) or not posts:
                    break
                for p in posts:
                    if not isinstance(p, dict):
                        continue
                    pid = str(p.get("postId") or "").strip()
                    title = str(p.get("name") or "").strip()
                    if not pid or not title:
                        continue
                    results.append(
                        make_jd("DU", pid, "百度", title, str(p.get("workPlace") or "北京/上海/深圳")[:28],
                                f"https://talent.baidu.com/jobs/detail/{rtype}/{pid}",
                                str(p.get("workContent") or ""), str(p.get("serviceCondition") or ""),
                                str(p.get("postType") or ""))
                    )
                if len(posts) < 40:
                    break
                time.sleep(0.15)
        print(f"[百度] raw fetched {len(results)}")
    except Exception as e:
        print(f"[百度] skipped: {e}", file=sys.stderr)
    return results


def fetch_alibaba_campus() -> List[Dict]:
    results = []
    try:
        url = "https://talent.alibaba.com/position/search?_csrf="
        headers = {**HEADERS, "Origin": "https://campus-talent.alibaba.com", "Referer": "https://campus-talent.alibaba.com/"}
        for page_idx in range(1, 5):
            r = requests.post(
                url,
                json={"channel": "campus_group_official_site", "language": "zh", "batchId": "", "categories": "",
                      "deptCodes": [], "key": "", "pageIndex": page_idx, "pageSize": 30, "regions": "", "subCategories": ""},
                headers=headers, timeout=15,
            )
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
                    make_jd("ALI", pid, "阿里巴巴", title, city,
                            f"https://campus-talent.alibaba.com/campus/position/{pid}",
                            str(p.get("description") or ""), str(p.get("requirement") or ""),
                            str(p.get("categoryName") or ""))
                )
            if len(posts) < 30:
                break
            time.sleep(0.15)
        print(f"[阿里巴巴] raw fetched {len(results)}")
    except Exception as e:
        print(f"[阿里巴巴] skipped: {e}", file=sys.stderr)
    return results


def fetch_jd_campus() -> List[Dict]:
    results = []
    try:
        url = "https://campus.jd.com/api/wx/position/page"
        headers = {**HEADERS, "Origin": "https://campus.jd.com", "Referer": "https://campus.jd.com/"}
        for page_idx in range(1, 5):
            r = requests.post(
                url,
                json={"pageSize": 30, "pageIndex": page_idx, "parameter": {"positionName": "", "planIdList": []}},
                headers=headers, timeout=15,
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
                    make_jd("JD", pid, "京东", title, str(p.get("workCity") or p.get("cityName") or "北京/上海/成都")[:28],
                            f"https://campus.jd.com/#/details?id={pid}",
                            str(p.get("workContent") or p.get("jobDuty") or ""),
                            str(p.get("qualification") or p.get("jobRequirement") or ""))
                )
            if len(posts) < 30:
                break
            time.sleep(0.15)
        print(f"[京东] raw fetched {len(results)}")
    except Exception as e:
        print(f"[京东] skipped: {e}", file=sys.stderr)
    return results


def fetch_netease_campus() -> List[Dict]:
    results = []
    try:
        url = "https://campus.163.com/api/campus/position/list"
        headers = {**HEADERS, "Origin": "https://campus.163.com", "Referer": "https://campus.163.com/"}
        for page_no in range(1, 5):
            r = requests.post(url, json={"currentPage": page_no, "pageSize": 30, "keyword": ""}, headers=headers, timeout=15)
            r.raise_for_status()
            posts = ((r.json() or {}).get("data") or {}).get("list") or []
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
                    make_jd("NT", pid, "网易", title, city,
                            f"https://campus.163.com/app/job/position?id={pid}",
                            str(p.get("description") or ""), str(p.get("requirement") or ""))
                )
            if len(posts) < 30:
                break
            time.sleep(0.15)
        print(f"[网易] raw fetched {len(results)}")
    except Exception as e:
        print(f"[网易] skipped: {e}", file=sys.stderr)
    return results


def fetch_xiaohongshu_campus() -> List[Dict]:
    results = []
    try:
        url = "https://job.xiaohongshu.com/websiterecruit/position/pageQueryPosition"
        headers = {**HEADERS, "Origin": "https://job.xiaohongshu.com", "Referer": "https://job.xiaohongshu.com/campus"}
        for page_no in range(1, 5):
            r = requests.post(
                url,
                json={"recruitType": "campus", "pageNum": page_no, "pageSize": 30, "positionName": ""},
                headers=headers, timeout=15,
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
                    make_jd("XHS", pid, "小红书", title, str(p.get("workplace") or p.get("city") or "上海/北京")[:28],
                            f"https://job.xiaohongshu.com/campus/position/{pid}",
                            str(p.get("duty") or ""), str(p.get("qualification") or ""))
                )
            if len(posts) < 30:
                break
            time.sleep(0.15)
        print(f"[小红书] raw fetched {len(results)}")
    except Exception as e:
        print(f"[小红书] skipped: {e}", file=sys.stderr)
    return results


def fetch_with_fallback(primary_fn, fallback_fn) -> List[Dict]:
    items = primary_fn()
    return items if items else fallback_fn()


def select_curated_200(all_jds: List[Dict]) -> List[Dict]:
    """
    核心精选逻辑：
    - 仅保留白名单大厂 + 严格对口该行业 Level 2 的岗位
    - 每行业按配额上限筛选，且在行业内部按“企业 → 职业”双轮询挑选，确保分布均匀、绝不单厂刷屏
    - 全局严格去重，总量封顶 200 份
    """
    # 去重
    unique_jds = []
    seen_keys = set()
    for j in all_jds:
        if j["company"] not in ALL_WHITELIST_COMPANIES:
            continue
        k = f"{j['company']}|{j['title']}"
        if k in seen_keys:
            continue
        seen_keys.add(k)
        unique_jds.append(j)

    # 按行业分组候选池
    pools: Dict[str, Dict[str, List[Dict]]] = {ind: defaultdict(list) for ind in INDUSTRY_SPECS}
    for j in unique_jds:
        matched_inds = match_industry(j)
        for ind_id in matched_inds:
            pools[ind_id][j["company"]].append(j)

    selected: List[Dict] = []
    used_keys: Set[str] = set()

    # 专精硬核行业优先挑（确保半导体/智驾/通信/能源不被互联网抢占配额）
    priority_order = ["ind-semi", "ind-auto", "ind-comm", "ind-energy", "ind-ai", "ind-finance", "ind-internet"]

    for ind_id in priority_order:
        quota = INDUSTRY_SPECS[ind_id]["quota"]
        by_company = pools[ind_id]
        if not by_company:
            print(f"[CURATE:{INDUSTRY_SPECS[ind_id]['name']}] 0 matching JDs found")
            continue

        # 每家公司内部按 careerId 分组轮询，优先铺开更多不同的 Level 2 / Level 3 岗位
        ordered_by_company: Dict[str, List[Dict]] = {}
        for comp, items in by_company.items():
            by_cid = defaultdict(list)
            for it in items:
                by_cid[it["careerId"]].append(it)
            round_list = []
            max_len = max(len(v) for v in by_cid.values())
            for r_idx in range(max_len):
                for cid in sorted(by_cid.keys()):
                    if r_idx < len(by_cid[cid]):
                        round_list.append(by_cid[cid][r_idx])
            ordered_by_company[comp] = round_list

        # 跨公司轮询挑选，直至达到该行业配额
        picked_for_ind = 0
        comp_names = sorted(ordered_by_company.keys())
        ptrs = {c: 0 for c in comp_names}
        while picked_for_ind < quota and len(selected) < TARGET_TOTAL:
            progressed = False
            for c in comp_names:
                if picked_for_ind >= quota or len(selected) >= TARGET_TOTAL:
                    break
                lst = ordered_by_company[c]
                while ptrs[c] < len(lst):
                    cand = lst[ptrs[c]]
                    ptrs[c] += 1
                    uk = f"{cand['company']}|{cand['title']}"
                    if uk not in used_keys:
                        used_keys.add(uk)
                        selected.append(cand)
                        picked_for_ind += 1
                        progressed = True
                        break
            if not progressed:
                break

        print(f"[CURATE:{INDUSTRY_SPECS[ind_id]['name']}] picked {picked_for_ind}/{quota} from {list(by_company.keys())}")

    return selected[:TARGET_TOTAL]


def main():
    # 只抓取 7 大行业板块下方明确列举的大厂
    fetchers = [
        # --- 半导体 / 通信 / 终端 / 能源 / 智驾 列举大厂 ---
        ("中芯国际", lambda: fetch_beisen_campus("中芯国际", "SMIC", "smics.zhiye.com", "https://smics.zhiye.com/campus/detail", max_pages=8)),
        ("vivo", lambda: fetch_with_fallback(
            lambda: fetch_beisen_campus("vivo", "VIVO", "hr-campus.vivo.com", "https://hr-campus.vivo.com/campus/detail", max_pages=8),
            lambda: fetch_beisen_campus("vivo", "VIVO", "vivocareer.zhiye.com", "https://vivocareer.zhiye.com/campus/detail", max_pages=8),
        )),
        ("京东方 BOE", lambda: fetch_beisen_campus("京东方 BOE", "BOE", "boe.zhiye.com", "https://boe.zhiye.com/campus/detail", max_pages=8)),
        ("小米", lambda: fetch_with_fallback(
            lambda: fetch_feishu_hire_campus("小米", "XM", "mi.jobs.feishu.cn", "campus", max_pages=8),
            lambda: fetch_via_job_pro("小米", "XM", "xiaomi", "https://hr.xiaomi.com/website/campus.html"),
        )),
        ("华为/海思", lambda: fetch_via_job_pro("华为", "HW", "huawei", "https://career.huawei.com/cn/campus-recruitment")),
        ("OPPO", lambda: fetch_via_job_pro("OPPO", "OPPO", "oppo", "https://careers.oppo.com/campus")),
        ("海康威视", lambda: fetch_via_job_pro("海康威视", "HK", "hikvision", "https://campushr.hikvision.com/")),
        ("蔚来 NIO", lambda: fetch_with_fallback(
            lambda: fetch_feishu_hire_campus("蔚来 NIO", "NIO", "nio.jobs.feishu.cn", "campus", max_pages=8),
            lambda: fetch_via_job_pro("蔚来 NIO", "NIO", "nio", "https://campus.nio.com/"),
        )),
        ("比亚迪", lambda: fetch_via_job_pro("比亚迪", "BYD", "byd", "https://job.byd.com/")),
        ("大疆 DJI", lambda: fetch_moka_campus("大疆 DJI", "DJI", "dji", 143359, "https://we.dji.com/zh-CN/campus/recruitment")),
        # --- 互联网 / AI / 金融科技 列举大厂 ---
        ("字节跳动", lambda: fetch_feishu_hire_campus("字节跳动", "BD", "jobs.bytedance.com", "campus", max_pages=6)),
        ("腾讯", fetch_tencent_campus),
        ("阿里巴巴", fetch_alibaba_campus),
        ("美团", fetch_meituan_campus),
        ("京东", lambda: fetch_with_fallback(
            fetch_jd_campus,
            lambda: fetch_via_job_pro("京东", "JD", "jd", "https://campus.jd.com/"),
        )),
        ("网易", lambda: fetch_with_fallback(
            fetch_netease_campus,
            lambda: fetch_via_job_pro("网易", "NT", "netease", "https://campus.163.com/"),
        )),
        ("小红书", lambda: fetch_with_fallback(
            fetch_xiaohongshu_campus,
            lambda: fetch_via_job_pro("小红书", "XHS", "xiaohongshu", "https://campus.xiaohongshu.com/"),
        )),
        ("百度", fetch_baidu_campus),
    ]

    raw_jds: List[Dict] = []
    for name, fn in fetchers:
        items = fn()
        if items:
            raw_jds.extend(items)

    if not raw_jds:
        print("No live JDs fetched today; keeping existing data/live_jds.json untouched.")
        return

    curated_jds = select_curated_200(raw_jds)
    if not curated_jds:
        print("No JDs matched strict industry whitelists; keeping existing file untouched.")
        return

    company_counts = dict(Counter(j["company"] for j in curated_jds).most_common())
    career_counts = dict(Counter(j["careerId"] for j in curated_jds).most_common())
    sources = list(company_counts.keys())

    payload = {
        "updatedAt": datetime.now(BJ_TZ).strftime("%Y-%m-%d %H:%M"),
        "sources": sources,
        "count": len(curated_jds),
        "careerCoverage": len(career_counts),
        "companyCounts": company_counts,
        "jds": curated_jds,
    }

    os.makedirs(os.path.dirname(OUT_FILE), exist_ok=True)
    with open(OUT_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    print(
        f"Saved EXACT {len(curated_jds)} curated live campus JDs across {len(company_counts)} "
        f"listed companies covering {len(career_counts)}/62 careers to {OUT_FILE}"
    )
    print("Company breakdown:", json.dumps(company_counts, ensure_ascii=False))


if __name__ == "__main__":
    main()
