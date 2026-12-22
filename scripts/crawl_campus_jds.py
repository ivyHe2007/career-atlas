#!/usr/bin/env python3
"""
Career Atlas 每日国内校招 JD 精选同步脚本 (v9 - 两层精准筛选机制 · 行业企业白名单 -> Level 2/3 职能精分 + 可选 DeepSeek 二次复核)
- 运行环境：GitHub Actions (每日北京时间 07:00 自动触发，支持手动触发)
- 本版核心升级（两层筛选架构）：
  1. 【Layer 1 行业与企业白名单层】：先剔除所有无关杂岗，再严格按 7 大行业各自的前端大厂白名单路由，并按行业语境过滤
  2. 【Layer 2 Level 2/3 职能精准分类层】：100% 对齐前端 TAXONOMIES.industry 的 7 大行业 → 20 个 Level 2 → 49 个岗位，杜绝跨栏错配：
     - 「AI 产品经理 / 大模型产品」强制归入「人工智能与大模型 -> Agent 应用与商业」，绝不误入「科研与科技传播」
     - 「芯片应用与出海」精准纳入白名单硬件/芯片大厂的海外销售/出海业务、FAE、嵌入式底层驱动与芯片销售
     - 若配置了 DEEPSEEK_API_KEY，自动对入围 JD 做一次轻量级批量语义复核，进一步纠偏错分岗位
  3. 【均衡配额与严格排序】：总量 200 份，行业内按 Level 2 均衡分配配额，输出严格按前端大厂按钮从左到右顺序排列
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
from typing import Dict, List, Optional, Set, Tuple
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
# 0. 官方截图人工核验补齐池（针对海外机房受反爬/加密拦截的华为海思、中芯国际、大疆）
# ==============================================================================
MANUAL_VERIFIED_JDS: List[Dict] = [
    {
        "jdId": "HW-CHIP01",
        "industryId": "ind-semi",
        "careerId": "digital-ic",
        "careerName": "数字 IC 设计工程师",
        "company": "华为海思",
        "title": "芯片与器件设计工程师（数字芯片方向 · 应届生）",
        "city": "深圳/上海/北京/南京/杭州/西安/东莞",
        "url": "https://career.huawei.com/cn/campus-recruitment-job-list",
        "responsibilities": [
            "负责SOC/ASIC芯片模块的微架构设计、设计文档开发、RTL实现、系统集成、PPA分析与优化、质量活动等工作；",
            "负责SOC/ASIC芯片模块的EDA验证、原型验证等工作；",
            "负责SOC/ASIC芯片模块的综合、时序收敛、形式验证等工作；",
        ],
        "concreteRequirements": [
            "微电子、集成电路、计算机、通信工程、自动化、电子信息等相关专业；",
            "熟悉VHDL/Verilog、SV等数字芯片设计及验证语言，扎实的数字电路基础知识；",
            "熟悉Simulation、Synthesis、Lint、Formal、STA等EDA工具的使用；",
        ],
        "crawledDate": "2026-12-22",
    },
    {
        "jdId": "SMIC-13287",
        "industryId": "ind-semi",
        "careerId": "process-eng",
        "careerName": "工艺工程师",
        "company": "中芯国际",
        "title": "工艺研发工程师-张江（2027届校招）(J13287)",
        "city": "上海市",
        "url": "https://smics.zhiye.com/campus",
        "responsibilities": [
            "负责芯片制造工艺研发与工艺平台搭建；",
            "负责前沿技术先期探索与研发；",
            "负责开发光刻、刻蚀、光学修正、扩散、化学机械研磨和薄膜生成等工艺。",
        ],
        "concreteRequirements": [
            "硕士、博士学历，微电子、电子科学与技术、集成电路、物理、材料、化学、光学、电子、光电等相关专业。",
        ],
        "crawledDate": "2026-12-22",
    },
    {
        "jdId": "SMIC-13257",
        "industryId": "ind-semi",
        "careerId": "analog-ic",
        "careerName": "模拟 IC 设计工程师",
        "company": "中芯国际",
        "title": "模拟电路设计工程师-张江（2027届校招）(J13257)",
        "city": "上海市",
        "url": "https://smics.zhiye.com/campus",
        "responsibilities": [
            "负责模拟电路的设计工作，主要涵盖嵌入式非易失性存储器（eFlash）电路设计、接口类模拟电路、SRAM Memory电路及其他模拟电路；",
            "负责电路仿真及参数提取。",
        ],
        "concreteRequirements": [
            "硕士、博士学历，微电子、集成电路、电子信息工程等相关专业；",
            "在校期间有相关IC电路设计经验者优先。",
        ],
        "crawledDate": "2026-12-22",
    },
    {
        "jdId": "SMIC-13256",
        "industryId": "ind-semi",
        "careerId": "digital-ic",
        "careerName": "数字 IC 设计工程师",
        "company": "中芯国际",
        "title": "数字电路设计工程师-张江（2027届校招）(J13256)",
        "city": "上海市",
        "url": "https://smics.zhiye.com/campus",
        "responsibilities": [
            "负责数字电路的设计（前端、中端、后端）；",
            "负责编写test bench进行电路验证与仿真。",
        ],
        "concreteRequirements": [
            "硕士、博士学历，微电子、集成电路、电子信息工程等相关专业；",
            "通讯算法类，例如基带、Ethernet、PCIE、PHY等通讯算法；",
            "在校期间有相关IC电路设计经验者优先。",
        ],
        "crawledDate": "2026-12-22",
    },
    {
        "jdId": "SMIC-13260",
        "industryId": "ind-semi",
        "careerId": "eda-algo",
        "careerName": "EDA 算法研发工程师",
        "company": "中芯国际",
        "title": "PDK开发工程师-张江（2027届校招）(J13260)",
        "city": "上海市",
        "url": "https://smics.zhiye.com/campusxq?jobId=390852438&jc=2&c=&p=1^25,3^-1&ky=",
        "responsibilities": [
            "根据研发上游文件，开发工艺PDK/Pcell/LVS/PEX/DRC/TF设计套件，确保套件能够精准表达工艺；",
            "同下游客户包含内部电路设计人员积极沟通，了解设计需求及应用场景，使工艺设计套件能够更好的用于产品设计；",
            "和EDA厂商深入合作，根据工艺特点，开发相应的软件功能，实现工艺表征。",
        ],
        "concreteRequirements": [
            "硕士、博士学历，微电子、材料、物理等相关专业。",
        ],
        "crawledDate": "2026-12-22",
    },
    {
        "jdId": "DJI-MM01",
        "industryId": "ind-auto",
        "careerId": "ad-perception",
        "careerName": "自动驾驶感知算法工程师",
        "company": "大疆 DJI",
        "title": "多媒体算法工程师（深圳）",
        "city": "广东·深圳市",
        "url": "https://we.dji.com/zh-CN/campus/recruitment",
        "responsibilities": [
            "负责DJI产品视频智能成片，视频画质提升，图像匹配对齐相关算法开发和优化工作；",
            "负责参与上述功能在产品侧的落地；",
            "持续跟踪国内外视频理解和处理技术相关进展，并根据业务需要进行创新和落地。",
        ],
        "concreteRequirements": [
            "本科及以上学历，计算机、电子工程、自动化等专业，图像处理、计算摄影、模式识别、通信/信号处理等相关方向；",
            "具备扎实的图像处理算法基础，有良好的数学功底；",
            "熟练掌握Python/C/C++等编程开发技术和常用的数据结构、算法、熟练使用业界常用的算法模型训练工具。",
        ],
        "crawledDate": "2026-12-22",
    },
    {
        "jdId": "DJI-LLM01",
        "industryId": "ind-auto",
        "careerId": "robotics-algo",
        "careerName": "机器人算法工程师",
        "company": "大疆 DJI",
        "title": "大模型推理部署算法工程师（深圳）",
        "city": "广东·深圳市",
        "url": "https://apply.careers.dji.com/campus-recruitment/dji/143359?locale=zh-CN#/job/a7362cfd-59ae-44ca-ad2d-096c26796ce4",
        "responsibilities": [
            "负责大模型量化、剪枝、蒸馏、稀疏化等模型压缩算法在端-边-云多端的落地；",
            "负责高性能算子开发、推理图优化与多硬件后端适配；",
            "负责推理服务治理（动态批处理、多模型调度、显存/算力复用），牵引模型与自研芯片垂直整合。",
        ],
        "concreteRequirements": [
            "计算机、电子、自动化等相关专业，硕士及以上学历；",
            "扎实的C++/CUDA/Python工程能力，熟悉至少一种主流推理框架（TensorRT/vLLM/TVM/MNN/NCNN/llama.cpp）；",
            "在模型量化（INT8/INT4/FP8）、剪枝、蒸馏、稀疏化任一方向有实战经验。",
        ],
        "crawledDate": "2026-12-22",
    },
    {
        "jdId": "DJI-GNSS01",
        "industryId": "ind-auto",
        "careerId": "robotics-algo",
        "careerName": "机器人算法工程师",
        "company": "大疆 DJI",
        "title": "GNSS 定位算法工程师（深圳）",
        "city": "广东·深圳市",
        "url": "https://apply.careers.dji.com/campus-recruitment/dji/143359?locale=zh-CN#/job/29c02b32-42db-416f-9fa2-45f423e8e531",
        "responsibilities": [
            "负责GNSS多频多系统RTK/PPP算法性能优化与产品化落地；",
            "负责GNSS与IMU、视觉、SLAM等多源传感器的紧组合定位算法设计与开发；",
            "负责学习辅助GNSS定位算法预研（NN化抗多径、抗欺骗、神经辅助初始化等）并解决复杂电磁环境定位难题。",
        ],
        "concreteRequirements": [
            "大地测量、导航工程、通信、电子、自动化等相关专业，硕士及以上学历；",
            "扎实的GNSS定位理论基础，熟悉RTK/PPP/模糊度固定/多频多系统数据处理；",
            "熟练C++/Python，具备GNSS与IMU、视觉或SLAM多源紧组合定位的算法实现经验。",
        ],
        "crawledDate": "2026-12-22",
    },
    {
        "jdId": "DJI-SLAM01",
        "industryId": "ind-auto",
        "careerId": "robotics-algo",
        "careerName": "机器人算法工程师",
        "company": "大疆 DJI",
        "title": "SLAM 算法工程师（深圳）",
        "city": "广东·深圳市",
        "url": "https://apply.careers.dji.com/campus-recruitment/dji/143359?locale=zh-CN#/job/fcd6b81a-ba61-46de-8b12-b45d21f93071",
        "responsibilities": [
            "负责Learning-based SLAM/3DGS-SLAM/神经隐式SLAM等新一代AI化SLAM算法的研发与产品落地；",
            "负责3D视觉基础模型在前端跟踪、稠密建图、重定位中的应用与端侧轻量化部署；",
            "负责基于机器学习的视觉/视觉-惯性紧融合SLAM前后端算法研发与复杂场景鲁棒性优化。",
        ],
        "concreteRequirements": [
            "计算机、自动化、机器人、电子等相关专业，硕士及以上学历；",
            "扎实的多视图几何、状态估计与深度学习基础，熟练C++/Python/PyTorch/CUDA；",
            "有Learning-based SLAM/3DGS-SLAM/神经隐式SLAM、3D视觉基础模型或紧融合SLAM深入实践。",
        ],
        "crawledDate": "2026-12-22",
    },
]

# 全局无关岗位黑名单（彻底杜绝杂岗）
EXCLUDE_TITLE_RE = re.compile(
    r"医师|医生|护士|药师|正骨|中医|康复师|临床|口腔|眼科|体检|兽医|营养师|"
    r"厨师|骑手|配送员|快递员|分拣|仓管|仓储|保安|保洁|物业|司机|驾校|"
    r"前台|行政|法务|律师|合规专员|审计|税务|出纳|会计|总账|人力|hrbp|招聘专员|薪酬绩效|员工关系|"
    r"客服|话务|导购|店长|门店|收银|主播|模特|经纪人|置业|房产|党务|工会|保卫|采购专员|物流专员",
    flags=re.I,
)

# ==============================================================================
# 1. Layer 1 + Layer 2 严格结构树（100% 镜像前端 TAXONOMIES.industry）
#    每个行业只列前端真实渲染的 Level 2 -> Level 3 岗位，绝不浪费配额、绝不串栏
# ==============================================================================
INDUSTRY_SPECS: Dict[str, Dict] = {
    "ind-semi": {
        "name": "半导体与芯片",
        "quota": 28,
        "company_order": ["华为海思", "华为", "紫光展锐", "中芯国际", "小米", "OPPO", "vivo", "海康威视"],
        "level2": {
            "ind-semi-front": ["digital-ic", "ic-verif", "fpga-eng", "ic-dft"],
            "ind-semi-phys": ["analog-ic", "analog-layout", "rf-ic", "ic-backend", "eda-algo"],
            "ind-semi-mfg": ["process-eng", "equip-eng", "ic-test-pe"],
            "ind-semi-app": ["fae", "embedded-eng", "chip-sales", "overseas-sales"],
        },
        # 芯片与硬件大厂进入半导体板块：芯片/IC/制造 OR 芯片应用与出海（FAE/嵌入式底层/海外出海）
        "strict_title_re": re.compile(
            r"芯片|半导体|集成电路|(?<![a-z0-9])ic(?![a-z0-9])|(?<![a-z0-9])rtl(?![a-z0-9])|(?<![a-z0-9])asic(?![a-z0-9])|(?<![a-z0-9])fpga(?![a-z0-9])|(?<![a-z0-9])soc(?![a-z0-9])|晶圆|光刻|(?<![a-z0-9])eda(?![a-z0-9])|pdk|"
            r"版图|(?<![a-z0-9])dft(?![a-z0-9])|微电子|封测|封装|器件|电源管理|pmic|射频|模拟电路|数字电路|数字前端|数字后端|"
            r"芯片验证|芯片测试|(?<![a-z0-9])ate(?![a-z0-9])|isp|npu|cpu|gpu|基带|存储|ddr|serdes|工艺|良率|"
            r"(?<![a-z0-9])fae(?![a-z0-9])|现场应用|嵌入式|底层软件|驱动开发|(?<![a-z0-9])bsp(?![a-z0-9])|固件|firmware|单片机|(?<![a-z0-9])mcu(?![a-z0-9])|"
            r"海外|出海|国际.*销售|国际.*商务|国际.*拓展|驻外|全球.*销售",
            flags=re.I,
        ),
    },
    "ind-comm": {
        "name": "通信与智能终端",
        "quota": 28,
        "company_order": ["华为", "华为海思", "中兴通讯", "小米", "OPPO", "vivo", "海康威视", "美的集团", "京东方 BOE"],
        "level2": {
            "ind-comm-wireless": ["comm-eng", "comm-protocol", "optical-comm"],
            "ind-comm-hw": ["hw-circuit", "rf-antenna"],
            "ind-comm-net": ["network-eng", "solutions-architect"],
        },
        "strict_title_re": re.compile(
            r"通信|无线|5g|6g|射频|天线|光通信|光模块|光学|光电|基带|协议栈|硬件|单板|pcb|"
            r"网络工程师|数通|网络架构|声学|影像|显示|热设计|电源|终端|解决方案架构|售前|解决方案工程师",
            flags=re.I,
        ),
    },
    "ind-internet": {
        "name": "互联网与云服务",
        "quota": 30,
        "company_order": ["字节跳动", "腾讯", "阿里巴巴", "美团", "京东", "网易", "小红书", "百度"],
        "level2": {
            "ind-internet-dev": ["backend-dev", "frontend-dev", "mobile-dev", "audio-video", "sdet-qa"],
            "ind-internet-infra": ["cloud-eng", "sre-devops", "sec-eng", "data-eng"],
            "ind-internet-pm": ["product-manager", "user-research", "product-ops", "cloud-sales"],
        },
        "strict_title_re": None,
    },
    "ind-ai": {
        "name": "人工智能与大模型",
        "quota": 30,
        "company_order": ["字节跳动", "腾讯", "百度", "阿里巴巴", "华为", "华为海思", "小米", "小红书"],
        "level2": {
            "ind-ai-algo": ["llm-algo", "cv-eng", "ml-eng"],
            "ind-ai-infra": ["ai-infra", "ai-compiler", "inference-opt"],
            "ind-ai-app": ["agent-dev", "ai-pm", "solution-sales"],
        },
        "strict_title_re": re.compile(
            r"(?<![a-z0-9])ai(?![a-z0-9])|人工智能|大模型|llm|nlp|多模态|aigc|机器学习|深度学习|视觉|cv|算法|"
            r"agent|智能体|rag|推理|训练|算子|cuda|编译器|hpc|mlsys|ai\s*infra|推荐|搜索|语音|"
            r"解决方案销售|政企销售|技术销售|b2b销售|商业化销售",
            flags=re.I,
        ),
    },
    "ind-auto": {
        "name": "智驾与低空机器人",
        "quota": 28,
        "company_order": ["比亚迪", "蔚来 NIO", "华为", "小米", "大疆 DJI", "海康威视"],
        "level2": {
            "ind-auto-ad": ["ad-perception", "ad-pnc"],
            "ind-auto-robot": ["robotics-algo", "motion-control", "robotics-sys"],
            "ind-auto-ev": ["bms-auto"],
        },
        "strict_title_re": re.compile(
            r"智驾|自动驾驶|感知|规控|规划控制|pnc|slam|gnss|定位|激光雷达|lidar|点云|建图|"
            r"机器人|具身|飞控|无人机|运动控制|伺服|三电|bms|动力电池|电驱|电控|底盘|整车|座舱|车控|汽车电子|汽车|车辆",
            flags=re.I,
        ),
    },
    "ind-finance": {
        "name": "金融科技与商业",
        "quota": 28,
        "company_order": ["腾讯", "字节跳动", "美团", "京东", "网易", "小红书"],
        "level2": {
            "ind-finance-quant": ["fintech-dev", "quant-research"],
            "ind-finance-biz": ["business-analyst", "consultant", "account-manager"],
        },
        "strict_title_re": re.compile(
            r"金融|支付|清结算|风控|量化|商业分析|商分|策略分析|经营分析|数据分析|财务分析|"
            r"咨询|顾问|战略|行研|大客户|客户经理|客户成功|商务|bd|渠道经理|生态合作",
            flags=re.I,
        ),
    },
    "ind-energy": {
        "name": "能源工业与科研",
        "quota": 28,
        "company_order": ["比亚迪", "美的集团", "华为", "京东方 BOE", "海康威视", "中芯国际"],
        "level2": {
            "ind-energy-power": ["power-elec", "electrical-eng", "automation-eng", "industrial-sw"],
            "ind-energy-acad": ["academic-researcher", "brand-marketing"],
        },
        "strict_title_re": re.compile(
            r"能源|电力电子|电气|强电|电源|逆变|储能|充电|光伏|电网|电机|电池|自动化|工控|plc|"
            r"智能制造|工业软件|cad|cae|仿真|研究员|科学家|博士|材料|热设计|结构|品牌|公关|市场营销|市场策划",
            flags=re.I,
        ),
    },
}

# 自动汇总每个行业允许的 careerId 集合与 career -> level2 映射
CAREER_TO_L2: Dict[str, Dict[str, str]] = {}
for _ind_id, _spec in INDUSTRY_SPECS.items():
    _cset: Set[str] = set()
    CAREER_TO_L2[_ind_id] = {}
    for _l2_id, _cids in _spec["level2"].items():
        for _cid in _cids:
            _cset.add(_cid)
            CAREER_TO_L2[_ind_id][_cid] = _l2_id
    _spec["careers"] = _cset

ALL_WHITELIST_COMPANIES: Set[str] = set()
for _spec in INDUSTRY_SPECS.values():
    ALL_WHITELIST_COMPANIES.update(_spec["company_order"])

# ==============================================================================
# 2. Layer 2 精准职能分类规则（优先级严格防冲突：例如 AI 产品经理远优先于科研/品牌）
# ==============================================================================
CAREER_NAMES: Dict[str, str] = {
    "ic-dft": "DFT 可测性设计工程师",
    "ic-backend": "数字 IC 后端实现工程师",
    "analog-layout": "模拟版图设计工程师",
    "eda-algo": "EDA 算法研发工程师",
    "ic-verif": "IC 验证工程师",
    "rf-ic": "射频 IC 设计工程师",
    "analog-ic": "模拟 IC 设计工程师",
    "fpga-eng": "FPGA 逻辑开发工程师",
    "ic-test-pe": "芯片测试与产品工程师 (ATE/PE)",
    "process-eng": "工艺工程师",
    "equip-eng": "设备工程师",
    "digital-ic": "数字 IC 设计工程师",
    "chip-sales": "芯片销售",
    "overseas-sales": "海外销售",
    "fae": "FAE 现场应用工程师",
    "embedded-eng": "嵌入式工程师",
    "optical-comm": "光通信与光模块工程师",
    "rf-antenna": "射频与天线工程师",
    "comm-protocol": "通信协议栈开发工程师",
    "comm-eng": "通信工程师",
    "hw-circuit": "单板硬件电路工程师",
    "network-eng": "网络工程师",
    "solutions-architect": "解决方案架构师",
    "ad-perception": "自动驾驶感知算法工程师",
    "ad-pnc": "自动驾驶规控算法工程师 (PnC)",
    "bms-auto": "新能源三电与 BMS 工程师",
    "robotics-algo": "机器人算法工程师",
    "motion-control": "运动控制工程师",
    "robotics-sys": "机器人系统工程师",
    "power-elec": "电力电子工程师",
    "electrical-eng": "电气工程师",
    "automation-eng": "自动化工程师",
    "industrial-sw": "工业软件工程师",
    "academic-researcher": "科研人员与高校深造方向",
    "brand-marketing": "科技市场与品牌经理",
    "ai-pm": "AI 产品经理",
    "agent-dev": "AI Agent / AI 应用开发工程师",
    "ai-compiler": "AI 编译器工程师",
    "inference-opt": "推理优化工程师",
    "ai-infra": "AI Infra 工程师",
    "llm-algo": "大模型算法工程师",
    "cv-eng": "计算机视觉工程师",
    "ml-eng": "机器学习工程师",
    "solution-sales": "解决方案销售",
    "audio-video": "音视频开发工程师",
    "sec-eng": "网络安全与攻防工程师",
    "sre-devops": "运维与 SRE 工程师",
    "cloud-eng": "云计算工程师",
    "data-eng": "大数据与数据研发工程师",
    "sdet-qa": "测试开发工程师 (SDET)",
    "mobile-dev": "移动端开发工程师",
    "frontend-dev": "前端开发工程师",
    "backend-dev": "后端开发工程师",
    "fintech-dev": "金融科技研发工程师",
    "quant-research": "量化研究员",
    "user-research": "用户研究员",
    "product-manager": "产品经理",
    "product-ops": "产品运营",
    "cloud-sales": "云服务销售",
    "account-manager": "客户经理",
    "consultant": "管理与战略咨询顾问",
    "business-analyst": "商业分析师",
}

# (careerId, positive_regex, negative_regex_or_None)
CAREER_RULES: List[Tuple[str, str, Optional[str]]] = [
    # 1. 强特征专属岗最优先（防串类）
    ("ai-pm", r"(?:ai|大模型|llm|aigc|智能体|agent|算法|多模态).{0,6}产品|产品.{0,6}(?:ai|大模型|aigc|智能体)", None),
    ("agent-dev", r"agent|智能体|(?<![a-z0-9])rag(?![a-z0-9])|大模型应用|ai应用开发|llm应用|prompt工程|多智能体", r"产品经理|产品策划"),

    # 2. 半导体与芯片专属
    ("ic-dft", r"(?<![a-z0-9])dft(?![a-z0-9])|可测性设计|扫描链|atpg|mbist", None),
    ("ic-backend", r"数字.*后端|物理设计|后端实现|布局布线|(?<![a-z0-9])apr(?![a-z0-9])|静态时序|(?<![a-z0-9])sta(?![a-z0-9])|综合.*后端", None),
    ("analog-layout", r"版图|layout|掩膜", None),
    ("eda-algo", r"(?<![a-z0-9])eda(?![a-z0-9])|pdk|电子设计自动化|寄生参数|仿真器开发", None),
    ("ic-verif", r"ic验证|芯片验证|数字验证|(?<![a-z0-9])uvm(?![a-z0-9])|soc验证|验证工程师.*芯片|芯片.*验证", None),
    ("rf-ic", r"射频ic|rfic|射频芯片|毫米波芯片", None),
    ("analog-ic", r"模拟ic|模拟芯片|模拟电路设计|电源管理芯片|pmic|serdes|(?<![a-z0-9])adc(?![a-z0-9])|(?<![a-z0-9])dac(?![a-z0-9])|(?<![a-z0-9])pll(?![a-z0-9])", None),
    ("fpga-eng", r"(?<![a-z0-9])fpga(?![a-z0-9])|原型验证|可编程逻辑", None),
    ("ic-test-pe", r"(?<![a-z0-9])ate(?![a-z0-9])|芯片测试|晶圆测试|封装测试|失效分析|良率|芯片.*pe", None),
    ("process-eng", r"晶圆工艺|半导体工艺|光刻|刻蚀|薄膜|制程工艺|工艺整合|(?<![a-z0-9])pie(?![a-z0-9])|工艺工程师|工艺研发", None),
    ("equip-eng", r"半导体设备|机台维护|厂务|装备研发|设备工程师|制程设备", None),
    ("digital-ic", r"数字ic|ic设计|ic研发|数字电路|数字前端|(?<![a-z0-9])rtl(?![a-z0-9])|verilog|systemverilog|soc设计|芯片设计|芯片架构|微架构|cpu设计|gpu设计|npu设计|(?<![a-z0-9])asic(?![a-z0-9])|isp芯片|芯片研发|芯片工程师|集成电路", None),
    ("chip-sales", r"芯片.*销售|半导体.*销售|器件.*销售", None),
    ("overseas-sales", r"海外.*销售|海外.*商务|海外.*拓展|海外.*市场|海外.*业务|海外.*客户|海外.*管培|出海|国际.*销售|国际.*商务|国际.*业务|国际化.*销售|全球.*销售|驻外", r"研发|算法|开发|测试|运维"),
    ("fae", r"(?<![a-z0-9])fae(?![a-z0-9])|现场应用|应用工程师|技术支持工程师|客户技术支持", None),

    # 3. 智驾与低空机器人
    ("ad-perception", r"自动驾驶.*感知|智驾.*感知|感知算法|激光雷达|lidar|点云|多传感器融合|(?<![a-z0-9])bev(?![a-z0-9])|occupancy", None),
    ("ad-pnc", r"规控|规划控制|决策规划|(?<![a-z0-9])pnc(?![a-z0-9])|轨迹规划|自动驾驶.*控制|智驾.*规划", None),
    ("bms-auto", r"(?<![a-z0-9])bms(?![a-z0-9])|三电|动力电池|电驱|电控|电池管理|电机控制|新能源汽车|整车控制|(?<![a-z0-9])vcu(?![a-z0-9])|底盘控制|热管理|汽车电子|车控", None),
    ("robotics-algo", r"机器人算法|具身智能|(?<![a-z0-9])slam(?![a-z0-9])|gnss|导航算法|机械臂算法|人形机器人|强化学习.*机器人", None),
    ("motion-control", r"运动控制|伺服控制|飞控|飞行控制|控制算法|pid控制|动力学控制|云台控制", None),
    ("robotics-sys", r"机器人系统|整机系统|机电一体化|无人机系统|ros2|机器人开发|机器人硬件|机器人", None),

    # 4. 通信与智能终端
    ("optical-comm", r"光通信|光模块|光电|光器件|光学设计|光学工程师|光纤|激光器|显示光学|影像光学", None),
    ("rf-antenna", r"射频|天线|(?<![a-z0-9])rf(?![a-z0-9])|微波|电磁兼容|(?<![a-z0-9])emc(?![a-z0-9])|无源器件", None),
    ("comm-protocol", r"协议栈|5g协议|6g协议|核心网协议|基站软件|物理层软件|lte|nr协议|无线协议", None),
    ("comm-eng", r"通信算法|基带|无线通信|信号处理|(?<![a-z0-9])dsp(?![a-z0-9])|通信系统|信道编码|通信工程师|调制解调", None),
    ("hw-circuit", r"单板|硬件电路|硬件开发|硬件工程师|(?<![a-z0-9])pcb(?![a-z0-9])|原理图|信号完整性|电源硬件|电路设计|硬件测试|电子硬件|主板硬件|硬件系统|声学硬件", None),
    ("embedded-eng", r"嵌入式|单片机|stm32|rtos|驱动开发|(?<![a-z0-9])bsp(?![a-z0-9])|固件|firmware|底层软件|(?<![a-z0-9])mcu(?![a-z0-9])|linux内核|内核开发|操作系统开发|ddr软件", None),
    ("network-eng", r"网络工程师|数通|网络研发|网络架构|(?<![a-z0-9])sdn(?![a-z0-9])|网络协议|路由交换|(?<![a-z0-9])cdn(?![a-z0-9])", None),
    ("solutions-architect", r"解决方案架构|售前|解决方案工程师|(?<![a-z0-9])sa(?![a-z0-9])|架构师|技术方案", r"销售|客户经理"),

    # 5. AI 与大模型技术栈
    ("ai-compiler", r"ai编译器|编译器|mlir|tvm|triton|算子开发|算子优化|图编译", None),
    ("inference-opt", r"推理优化|推理加速|推理部署|模型压缩|量化部署|tensorrt|vllm|端侧部署|推理引擎", None),
    ("ai-infra", r"ai\s*infra|大模型基础架构|训练框架|分布式训练|算力集群|cuda|高性能计算|(?<![a-z0-9])hpc(?![a-z0-9])|机器学习系统|mlsys|智算", None),
    ("llm-algo", r"大模型|(?<![a-z0-9])llm(?![a-z0-9])|(?<![a-z0-9])nlp(?![a-z0-9])|自然语言|多模态|aigc|预训练|后训练|对齐|rlhf|生成式ai|语音算法", r"产品经理|产品策划|运营|销售|市场|品牌"),
    ("cv-eng", r"计算机视觉|视觉算法|图像算法|多媒体算法|(?<![a-z0-9])cv(?![a-z0-9])|ocr|目标检测|视频理解|三维重建|渲染|图形算法", r"产品经理|运营|销售"),
    ("ml-eng", r"机器学习|推荐算法|搜广推|搜索算法|搜索排序|广告算法|风控算法|策略算法|数据挖掘|运筹优化|算法工程师|算法实习", r"产品经理|运营|销售"),

    # 6. 能源工业与科研（严格排除 AI 产品经理/互联网产品经理混入科研或品牌！）
    ("power-elec", r"电力电子|逆变器|变流器|开关电源|功率器件|igbt|(?<![a-z0-9])sic(?![a-z0-9])|储能硬件|充电桩|电源研发|电源工程师", None),
    ("electrical-eng", r"电气工程师|电气设计|强电|配电|高压|电网|电机设计|电磁设计|结构工程师|热设计", None),
    ("automation-eng", r"自动化|plc|工业控制|工控|智能制造|产线自动化|仪器仪表|测控", r"测试"),
    ("industrial-sw", r"工业软件|(?<![a-z0-9])cad(?![a-z0-9])|(?<![a-z0-9])cae(?![a-z0-9])|(?<![a-z0-9])cam(?![a-z0-9])|(?<![a-z0-9])mes(?![a-z0-9])|仿真软件|数字孪生|图形学引擎", None),
    ("academic-researcher", r"研究员|科学家|博士后|前沿研究|实验室研究|research\s*scientist", r"产品|运营|市场|销售|品牌|商业|用户研究|用研"),
    ("brand-marketing", r"品牌|市场营销|公关|(?<![a-z0-9])pr(?![a-z0-9])|整合营销|市场策划|内容营销|品牌传播|市场专员", r"ai产品|大模型产品|产品经理|海外|出海"),

    # 7. 金融科技与商业
    ("fintech-dev", r"金融科技|支付系统|清结算|交易系统|银行研发|证券研发|资管系统|金融研发", None),
    ("quant-research", r"量化|quant|金融工程|衍生品定价|高频交易|策略研究.*金融", None),
    ("business-analyst", r"商业分析|商分|策略分析|经营分析|数据分析师|财务分析|经分|商业化分析", None),
    ("consultant", r"咨询|顾问|战略分析|战略规划|投资分析|行研|行业研究|项目管理|pmo|项目经理|交付经理", None),
    ("account-manager", r"客户经理|客户成功|(?<![a-z0-9])am(?![a-z0-9])|(?<![a-z0-9])kam(?![a-z0-9])|(?<![a-z0-9])csm(?![a-z0-9])|商务拓展|(?<![a-z0-9])bd(?![a-z0-9])|渠道经理|生态合作|大客户", r"海外|出海"),

    # 8. 互联网与云服务
    ("audio-video", r"音视频|编解码|webrtc|ffmpeg|流媒体|多媒体|图像处理开发|音频开发", None),
    ("sec-eng", r"安全工程师|网络安全|信息安全|安全研究|攻防|渗透|隐私保护|安全研发|风控安全|ai安全", None),
    ("sre-devops", r"运维|(?<![a-z0-9])sre(?![a-z0-9])|devops|可靠性|自动化运维|基础设施运维|系统运维", None),
    ("cloud-eng", r"云计算|云原生|kubernetes|(?<![a-z0-9])k8s(?![a-z0-9])|虚拟化|容器|分布式存储|云平台|云架构研发|基础设施研发", None),
    ("data-eng", r"数据研发|数据仓库|数仓|大数据|数据工程|数据开发|(?<![a-z0-9])etl(?![a-z0-9])|spark|flink|数据平台", None),
    ("sdet-qa", r"测试开发|测开|质量保障|(?<![a-z0-9])qa(?![a-z0-9])|软件测试|自动化测试|测试工程师", None),
    ("mobile-dev", r"移动端|客户端|(?<![a-z0-9])ios(?![a-z0-9])|android|安卓|鸿蒙|harmonyos|flutter|react\s*native", None),
    ("frontend-dev", r"前端|web前端|web开发|小程序开发|可视化开发|nodejs", None),
    ("user-research", r"用户研究|用研|体验研究|交互设计|ui设计|ux设计|视觉设计|工业设计|设计师", None),
    ("cloud-sales", r"云.*销售|云业务拓展|saas.*销售|云计算.*客户经理", None),
    ("solution-sales", r"解决方案销售|大客户销售|技术销售|政企销售|b2b销售|商业化销售|销售工程师|销售培训生", None),
    ("product-manager", r"产品经理|产品策划|b端产品|c端产品|策略产品|商业化产品|数据产品|硬件产品|产品规划|产品助理", r"ai\s*产品|大模型产品|aigc.*产品|智能体.*产品"),
    ("product-ops", r"运营|增长|内容运营|产品运营|用户运营|生态运营|活动运营|电商运营|商家运营|社区运营", None),
    ("backend-dev", r"后端|服务端|后台开发|golang|java|c\+\+|python|rust|全栈|软件开发|研发工程师|开发工程师|(?<![a-z0-9])sde(?![a-z0-9])|系统开发|平台开发", None),
]


def match_rule(text: str, pos_pat: str, neg_pat: Optional[str]) -> bool:
    if neg_pat and re.search(neg_pat, text, flags=re.I):
        return False
    return bool(re.search(pos_pat, text, flags=re.I))


def classify_career(title: str, desc: str = "", extra: str = "", allowed_careers: Optional[Set[str]] = None) -> Tuple[Optional[str], Optional[str]]:
    if not title or EXCLUDE_TITLE_RE.search(title):
        return None, None
    t_lower = title.lower()
    # 第一遍：只看标题（最准）
    for cid, pos_pat, neg_pat in CAREER_RULES:
        if allowed_careers is not None and cid not in allowed_careers:
            continue
        if match_rule(t_lower, pos_pat, neg_pat):
            return cid, CAREER_NAMES[cid]
    # 第二遍：标题+部门/短摘要（仅当标题本身不含强排除词时）
    combined = f"{title} {extra} {(desc or '')[:80]}".lower()
    for cid, pos_pat, neg_pat in CAREER_RULES:
        if allowed_careers is not None and cid not in allowed_careers:
            continue
        if match_rule(combined, pos_pat, neg_pat):
            return cid, CAREER_NAMES[cid]
    return None, None


def assign_industry_and_career(jd: Dict) -> Optional[Tuple[str, str, str]]:
    """
    两层筛选核心：
      Layer 1: 先按企业白名单锁定候选行业 + 校验行业业务语境
      Layer 2: 在该行业真实存在的 Level 2/3 岗位范围内精准定岗，杜绝跨行业错配
    返回 (industryId, careerId, careerName) 或 None
    """
    if jd.get("industryId") and jd.get("careerId"):
        return jd["industryId"], jd["careerId"], jd.get("careerName") or CAREER_NAMES.get(jd["careerId"], "")

    title = jd["title"]
    if not title or EXCLUDE_TITLE_RE.search(title):
        return None

    company = jd["company"]
    desc = " ".join(jd.get("responsibilities") or [])
    extra = jd.get("_extra") or ""

    # 先识别强全局唯一特征岗（例如 AI 产品经理必须进 ind-ai，出海销售优先进 ind-semi）
    global_cid, global_cname = classify_career(title, desc, extra)
    if not global_cid:
        return None

    # 行业优先级：先精准垂直行业，再通用互联网
    industry_priority = ["ind-semi", "ind-auto", "ind-comm", "ind-energy", "ind-ai", "ind-finance", "ind-internet"]
    # 强 AI 产品 / 大模型 / Agent 岗位优先看 ind-ai
    if global_cid in {"ai-pm", "agent-dev", "llm-algo", "ai-infra", "ai-compiler", "inference-opt"}:
        industry_priority = ["ind-ai", "ind-auto", "ind-semi", "ind-comm", "ind-internet", "ind-finance", "ind-energy"]

    for ind_id in industry_priority:
        spec = INDUSTRY_SPECS[ind_id]
        # Layer 1a: 必须在该行业的企业白名单里
        if company not in spec["company_order"]:
            continue
        # Layer 1b: 若有行业语境严格正则，必须命中
        strict_re = spec.get("strict_title_re")
        if strict_re is not None and not strict_re.search(title):
            continue
        # Layer 2: 必须精确落在该行业前端真实展示的 Level 2 -> Level 3 岗位中
        if global_cid in spec["careers"]:
            return ind_id, global_cid, global_cname
        # 若全局主类不在该行业，但在该行业白名单且命中行业语境，再在该行业允许岗位内二次精分
        scoped_cid, scoped_cname = classify_career(title, desc, extra, allowed_careers=spec["careers"])
        if scoped_cid and scoped_cname:
            # 防止把明确的 AI 产品经理硬塞进科研/品牌或普通产品
            if global_cid == "ai-pm" and scoped_cid != "ai-pm":
                continue
            return ind_id, scoped_cid, scoped_cname

    return None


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
) -> Optional[Dict]:
    if not title or EXCLUDE_TITLE_RE.search(title):
        return None
    if company not in ALL_WHITELIST_COMPANIES:
        return None
    today = datetime.now(BJ_TZ).strftime("%Y-%m-%d")
    safe_pid = re.sub(r"[^A-Za-z0-9]", "", str(pid))[-6:] or str(abs(hash(title)))[:6]
    raw_item = {
        "jdId": f"{prefix}-{safe_pid}",
        "company": company,
        "title": title.strip()[:80],
        "city": (city or "国内多城市").strip()[:28],
        "url": url,
        "responsibilities": split_bullets(desc, 3) or [f"详见{company}校招原页岗位职责"],
        "concreteRequirements": split_bullets(req, 3) or [f"详见{company}校招原页任职要求"],
        "crawledDate": today,
        "_extra": extra,
    }
    assigned = assign_industry_and_career(raw_item)
    if not assigned:
        return None
    ind_id, cid, cname = assigned
    raw_item["industryId"] = ind_id
    raw_item["careerId"] = cid
    raw_item["careerName"] = cname
    raw_item.pop("_extra", None)
    return raw_item


def append_if_valid(results: List[Dict], item: Optional[Dict]):
    if item is not None:
        results.append(item)


# ==============================================================================
# 3. 各大厂校招实时抓取器
# ==============================================================================
def fetch_beisen_campus(company: str, prefix: str, host: str, detail_base: str, max_pages: int = 8, page_size: int = 30) -> List[Dict]:
    results = []
    url = f"https://{host}/api/Jobad/GetJobAdPageList"
    headers = {**HEADERS, "Origin": f"https://{host}", "Referer": f"https://{host}/campus/jobs"}

    def query_cats(cat_list):
        found = []
        for cat in cat_list:
            for page_idx in range(max_pages):
                payload = {
                    "PageIndex": page_idx, "PageSize": page_size,
                    "Category": [cat] if cat else [], "KeyWords": "",
                    "SpecialType": 0, "PortalBrand": "", "Sort": 0,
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
                    append_if_valid(
                        found,
                        make_jd(
                            prefix, pid, company, title, city, f"{detail_base}?jobAdId={pid}",
                            str(p.get("Duty") or p.get("JobDuty") or ""),
                            str(p.get("Require") or p.get("JobRequire") or ""),
                            str(p.get("ClassificationOne") or p.get("DeptName") or ""),
                        ),
                    )
                if len(posts) < page_size:
                    break
                time.sleep(0.15)
        return found

    try:
        results = query_cats(["2", "3"])
        if not results:
            results = query_cats([""])
        print(f"[Beisen:{company}] valid fetched {len(results)}")
    except Exception as e:
        print(f"[Beisen:{company}] skipped: {e}", file=sys.stderr)
    return results


def fetch_feishu_hire_campus(company: str, prefix: str, host: str, website_path: str = "campus", max_pages: int = 8, page_size: int = 40) -> List[Dict]:
    results = []
    try:
        sess = requests.Session()
        bh = {**HEADERS, "Origin": f"https://{host}", "Referer": f"https://{host}/{website_path}/position", "website-path": website_path}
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
                "keyword": "", "limit": page_size, "offset": page * page_size,
                "job_category_id_list": [], "location_code_list": [], "subject_id_list": [],
                "recruitment_id_list": [], "portal_type": 3, "portal_entrance": 1,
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
                append_if_valid(
                    results,
                    make_jd(
                        prefix, pid, company, title, city,
                        f"https://{host}/{website_path}/position/{pid}/detail",
                        str(p.get("description") or ""), str(p.get("requirement") or ""), cat_name,
                    ),
                )
            if len(posts) < page_size:
                break
            time.sleep(0.15)
        print(f"[Feishu:{company}] valid fetched {len(results)}")
    except Exception as e:
        print(f"[Feishu:{company}] skipped: {e}", file=sys.stderr)
    return results


def fetch_via_job_pro(company: str, prefix: str, slug: str, fallback_url: str) -> List[Dict]:
    if not shutil.which("npx"):
        return []
    results = []
    for extra_args in (["--scope", "campus"], []):
        try:
            proc = subprocess.run(["npx", "-y", "@ha7ch/job-pro@latest", slug, "all", *extra_args], capture_output=True, text=True, timeout=65)
            raw = (proc.stdout or "").strip()
            start_idx = min([i for i in (raw.find("{"), raw.find("[")) if i != -1], default=-1)
            if start_idx == -1:
                continue
            parsed = json.loads(raw[start_idx:])
            posts = parsed if isinstance(parsed, list) else []
            if isinstance(parsed, dict):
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
                comp_name = "华为海思" if (company == "华为" and ("海思" in dept or "芯片" in title or "半导体" in dept)) else company
                append_if_valid(
                    results,
                    make_jd(
                        prefix, pid or title, comp_name, title, str(city),
                        str(p.get("url") or p.get("applyUrl") or p.get("detailUrl") or fallback_url),
                        str(p.get("description") or p.get("duty") or p.get("summary") or ""),
                        str(p.get("requirement") or p.get("requirements") or ""), dept,
                    ),
                )
            if results:
                break
        except Exception as e:
            print(f"[job-pro:{company}] attempt failed: {e}", file=sys.stderr)
    print(f"[job-pro:{company}] valid fetched {len(results)}")
    return results


def fetch_moka_campus(company: str, prefix: str, org_id: str, site_id: int, portal_url: str, host: str = "app.mokahr.com") -> List[Dict]:
    results = []
    try:
        url = f"https://{host}/api/outer/ats-jc-apply/website/jobs"
        headers = {**HEADERS, "Origin": f"https://{host}", "Referer": portal_url}
        for page_no in range(6):
            r = requests.post(
                url,
                json={"limit": 30, "offset": page_no * 30, "siteId": site_id, "orgId": org_id, "site": "campus", "needStat": False},
                headers=headers, timeout=15,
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
                append_if_valid(
                    results,
                    make_jd(
                        prefix, pid, company, title, city,
                        f"https://{host}/campus-recruitment/{org_id}/{site_id}?locale=zh-CN#/job/{pid}",
                        str(p.get("description") or f"所属部门：{dept or company}"),
                        str(p.get("requirement") or f"详见{company}校招官网"), str(dept or ""),
                    ),
                )
            if len(posts) < 30:
                break
            time.sleep(0.15)
        print(f"[Moka:{company}] valid fetched {len(results)}")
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
                    "page": {"pageNo": page_no, "pageSize": 40}, "jobShareType": "1",
                    "keywords": "", "cityList": [], "department": [], "jfJgList": [],
                    "jobType": [{"code": job_code, "subCode": []}], "u_query_id": "", "r_query_id": "",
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
                    append_if_valid(
                        results,
                        make_jd("MT", pid, "美团", title, city,
                                f"https://zhaopin.meituan.com/web/position/detail?jobUnionId={pid}&highlightIdentifier=campus",
                                str(p.get("jobDuty") or ""), str(p.get("jobRequirement") or "")),
                    )
                if len(posts) < 40:
                    break
                time.sleep(0.15)
        print(f"[美团] valid fetched {len(results)}")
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
                append_if_valid(
                    results,
                    make_jd("TX", pid, "腾讯", title, city,
                            f"https://join.qq.com/post_detail.html?postid={pid}",
                            f"所属方向：{fam}，详见腾讯校招原页岗位职责",
                            f"招聘项目：{proj}，面向海内外高校应届生/实习生", fam),
                )
            if len(posts) < 50:
                break
            time.sleep(0.15)
        print(f"[腾讯] valid fetched {len(results)}")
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
                    append_if_valid(
                        results,
                        make_jd("DU", pid, "百度", title, str(p.get("workPlace") or "北京/上海/深圳")[:28],
                                f"https://talent.baidu.com/jobs/detail/{rtype}/{pid}",
                                str(p.get("workContent") or ""), str(p.get("serviceCondition") or ""),
                                str(p.get("postType") or "")),
                    )
                if len(posts) < 40:
                    break
                time.sleep(0.15)
        print(f"[百度] valid fetched {len(results)}")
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
                append_if_valid(
                    results,
                    make_jd("ALI", pid, "阿里巴巴", title, city,
                            f"https://campus-talent.alibaba.com/campus/position/{pid}",
                            str(p.get("description") or ""), str(p.get("requirement") or ""),
                            str(p.get("categoryName") or "")),
                )
            if len(posts) < 30:
                break
            time.sleep(0.15)
        print(f"[阿里巴巴] valid fetched {len(results)}")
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
                append_if_valid(
                    results,
                    make_jd("JD", pid, "京东", title, str(p.get("workCity") or p.get("cityName") or "北京/上海/成都")[:28],
                            f"https://campus.jd.com/#/details?id={pid}",
                            str(p.get("workContent") or p.get("jobDuty") or ""),
                            str(p.get("qualification") or p.get("jobRequirement") or "")),
                )
            if len(posts) < 30:
                break
            time.sleep(0.15)
        print(f"[京东] valid fetched {len(results)}")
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
                append_if_valid(
                    results,
                    make_jd("NT", pid, "网易", title, city,
                            f"https://campus.163.com/app/job/position?id={pid}",
                            str(p.get("description") or ""), str(p.get("requirement") or "")),
                )
            if len(posts) < 30:
                break
            time.sleep(0.15)
        print(f"[网易] valid fetched {len(results)}")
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
                append_if_valid(
                    results,
                    make_jd("XHS", pid, "小红书", title, str(p.get("workplace") or p.get("city") or "上海/北京")[:28],
                            f"https://job.xiaohongshu.com/campus/position/{pid}",
                            str(p.get("duty") or ""), str(p.get("qualification") or "")),
                )
            if len(posts) < 30:
                break
            time.sleep(0.15)
        print(f"[小红书] valid fetched {len(results)}")
    except Exception as e:
        print(f"[小红书] skipped: {e}", file=sys.stderr)
    return results


def fetch_with_fallback(primary_fn, fallback_fn) -> List[Dict]:
    items = primary_fn()
    return items if items else fallback_fn()


# ==============================================================================
# 4. 可选 DeepSeek 批量语义复核（若配置了 DEEPSEEK_API_KEY，二次纠偏错分岗位）
# ==============================================================================
def verify_with_deepseek(jds: List[Dict]) -> List[Dict]:
    api_key = (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    if not api_key or not jds:
        return jds

    manual_ids = {m["jdId"] for m in MANUAL_VERIFIED_JDS}
    to_check = [j for j in jds if j["jdId"] not in manual_ids]
    if not to_check:
        return jds

    taxonomy_lines = []
    for ind_id, spec in INDUSTRY_SPECS.items():
        c_list = ", ".join(f"{cid}({CAREER_NAMES[cid]})" for cid in spec["careers"])
        taxonomy_lines.append(f"- {ind_id} [{spec['name']}]: 仅允许企业={spec['company_order']} | 仅允许岗位={c_list}")
    taxonomy_desc = "\n".join(taxonomy_lines)

    # 分批每批 50 条快速校验
    corrections: Dict[str, Tuple[Optional[str], Optional[str]]] = {}
    for start in range(0, len(to_check), 50):
        batch = to_check[start:start + 50]
        brief = [
            {"jdId": j["jdId"], "company": j["company"], "title": j["title"], "industryId": j["industryId"], "careerId": j["careerId"]}
            for j in batch
        ]
        prompt = (
            "你是校招岗位分类质检员。请检查下面每条校招 JD 的 (industryId, careerId) 是否准确。\n"
            "规则：\n"
            "1. 必须严格满足每个行业的允许企业列表和允许岗位列表；\n"
            "2. AI产品/大模型产品必须归入 ind-ai 的 ai-pm，绝不能放入 ind-energy 的科研或品牌；\n"
            "3. 海外销售/出海业务优先归入 ind-semi 的 overseas-sales（当企业在 ind-semi 白名单内时）；\n"
            "4. 仅输出需要修正或剔除的条目，完全正确的不要输出。\n"
            f"分类体系：\n{taxonomy_desc}\n\n"
            "请仅返回 JSON 对象：{\"fixes\": [{\"jdId\": \"...\", \"industryId\": \"...或DROP\", \"careerId\": \"...或DROP\"}]}\n"
            f"待检查数据：{json.dumps(brief, ensure_ascii=False)}"
        )
        try:
            r = requests.post(
                "https://api.deepseek.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": "deepseek-chat",
                    "temperature": 0.1,
                    "response_format": {"type": "json_object"},
                    "messages": [{"role": "user", "content": prompt}],
                },
                timeout=35,
            )
            if not r.ok:
                continue
            content = (((r.json().get("choices") or [{}])[0]).get("message") or {}).get("content") or ""
            parsed = json.loads(content)
            for fx in parsed.get("fixes") or []:
                jid = fx.get("jdId")
                ni = fx.get("industryId")
                nc = fx.get("careerId")
                if jid:
                    corrections[jid] = (ni, nc)
        except Exception as e:
            print(f"[DeepSeek verify] batch skipped: {e}", file=sys.stderr)

    if not corrections:
        return jds

    verified: List[Dict] = []
    fixed_cnt = 0
    dropped_cnt = 0
    for j in jds:
        if j["jdId"] not in corrections:
            verified.append(j)
            continue
        ni, nc = corrections[j["jdId"]]
        if ni == "DROP" or nc == "DROP":
            dropped_cnt += 1
            continue
        spec = INDUSTRY_SPECS.get(ni or "")
        if spec and j["company"] in spec["company_order"] and nc in spec["careers"]:
            j = dict(j)
            j["industryId"] = ni
            j["careerId"] = nc
            j["careerName"] = CAREER_NAMES[nc]
            fixed_cnt += 1
            verified.append(j)
        else:
            verified.append(j)
    print(f"[DeepSeek verify] fixed={fixed_cnt}, dropped={dropped_cnt}")
    return verified


# ==============================================================================
# 5. 按行业 -> Level 2 均衡配额 + 严格大厂按钮顺序精选 200 份
# ==============================================================================
def select_curated_200(all_jds: List[Dict]) -> List[Dict]:
    unique_jds: List[Dict] = []
    seen_keys: Set[str] = set()
    for j in MANUAL_VERIFIED_JDS + all_jds:
        if j["company"] not in ALL_WHITELIST_COMPANIES:
            continue
        ind_id = j.get("industryId")
        cid = j.get("careerId")
        if not ind_id or ind_id not in INDUSTRY_SPECS:
            continue
        if cid not in INDUSTRY_SPECS[ind_id]["careers"]:
            continue
        k = f"{j['company']}|{j['title']}"
        if k in seen_keys:
            continue
        seen_keys.add(k)
        unique_jds.append(j)

    # 按 industryId -> level2 -> company 分桶
    pools: Dict[str, Dict[str, Dict[str, List[Dict]]]] = {
        ind_id: {l2_id: defaultdict(list) for l2_id in spec["level2"]}
        for ind_id, spec in INDUSTRY_SPECS.items()
    }
    for j in unique_jds:
        ind_id = j["industryId"]
        l2_id = CAREER_TO_L2[ind_id].get(j["careerId"])
        if l2_id:
            pools[ind_id][l2_id][j["company"]].append(j)

    selected: List[Dict] = []
    used_keys: Set[str] = set()
    priority_order = ["ind-semi", "ind-auto", "ind-comm", "ind-energy", "ind-ai", "ind-finance", "ind-internet"]

    for ind_id in priority_order:
        spec = INDUSTRY_SPECS[ind_id]
        quota = spec["quota"]
        comp_order: List[str] = spec["company_order"]
        order_rank = {c: idx for idx, c in enumerate(comp_order)}
        l2_ids = list(spec["level2"].keys())

        # 每个 Level 2 内部：先按大厂顺序轮询，再在同公司内按 careerId 轮询（确保如 overseas-sales/fae 都能入选）
        l2_queues: Dict[str, List[Dict]] = {}
        for l2_id in l2_ids:
            by_comp = pools[ind_id][l2_id]
            comp_queues: Dict[str, List[Dict]] = {}
            for comp, items in by_comp.items():
                by_cid = defaultdict(list)
                for it in items:
                    by_cid[it["careerId"]].append(it)
                q = []
                max_len = max(len(v) for v in by_cid.values())
                for r_idx in range(max_len):
                    for cid in spec["level2"][l2_id]:
                        if r_idx < len(by_cid.get(cid, [])):
                            q.append(by_cid[cid][r_idx])
                comp_queues[comp] = q

            l2_list: List[Dict] = []
            active_comps = [c for c in comp_order if c in comp_queues]
            ptrs = {c: 0 for c in active_comps}
            while True:
                progressed = False
                for c in active_comps:
                    if ptrs[c] < len(comp_queues[c]):
                        l2_list.append(comp_queues[c][ptrs[c]])
                        ptrs[c] += 1
                        progressed = True
                if not progressed:
                    break
            l2_queues[l2_id] = l2_list

        # 在行业内按 Level 2 轮询取够 quota，确保每个 Level 2 都有充分覆盖
        ind_picked: List[Dict] = []
        l2_ptrs = {l2_id: 0 for l2_id in l2_ids}
        while len(ind_picked) < quota and (len(selected) + len(ind_picked)) < TARGET_TOTAL:
            progressed = False
            for l2_id in l2_ids:
                if len(ind_picked) >= quota or (len(selected) + len(ind_picked)) >= TARGET_TOTAL:
                    break
                lst = l2_queues[l2_id]
                while l2_ptrs[l2_id] < len(lst):
                    cand = lst[l2_ptrs[l2_id]]
                    l2_ptrs[l2_id] += 1
                    uk = f"{cand['company']}|{cand['title']}"
                    if uk not in used_keys:
                        used_keys.add(uk)
                        ind_picked.append(cand)
                        progressed = True
                        break
            if not progressed:
                break

        # 严格按前端大厂按钮从左到右顺序排列
        ind_picked.sort(key=lambda x: (order_rank.get(x["company"], 999), x["careerId"], x["title"]))
        selected.extend(ind_picked)
        l2_summary = dict(Counter(CAREER_TO_L2[ind_id][x["careerId"]] for x in ind_picked))
        print(f"[CURATE:{spec['name']}] picked {len(ind_picked)}/{quota} | L2={l2_summary}")

    # 确保所有 9 份实拍核验大厂 JD 100% 在列
    for mj in MANUAL_VERIFIED_JDS:
        mk = f"{mj['company']}|{mj['title']}"
        if mk not in used_keys:
            selected.insert(0, mj)
            used_keys.add(mk)

    selected = verify_with_deepseek(selected[:TARGET_TOTAL])
    return selected[:TARGET_TOTAL]


def main():
    fetchers = [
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
        ("大疆 DJI", lambda: fetch_with_fallback(
            lambda: fetch_moka_campus("大疆 DJI", "DJI", "dji", 143359, "https://apply.careers.dji.com/campus-recruitment/dji/143359?locale=zh-CN", host="apply.careers.dji.com"),
            lambda: fetch_moka_campus("大疆 DJI", "DJI", "dji", 143359, "https://we.dji.com/zh-CN/campus/recruitment", host="app.mokahr.com"),
        )),
        ("字节跳动", lambda: fetch_feishu_hire_campus("字节跳动", "BD", "jobs.bytedance.com", "campus", max_pages=6)),
        ("腾讯", fetch_tencent_campus),
        ("阿里巴巴", lambda: fetch_with_fallback(
            fetch_alibaba_campus,
            lambda: fetch_via_job_pro("阿里巴巴", "ALI", "alibaba", "https://campus-talent.alibaba.com/"),
        )),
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
        ("百度", lambda: fetch_with_fallback(
            fetch_baidu_campus,
            lambda: fetch_via_job_pro("百度", "DU", "baidu", "https://talent.baidu.com/jobs/"),
        )),
    ]

    raw_jds: List[Dict] = []
    for name, fn in fetchers:
        items = fn()
        if items:
            raw_jds.extend(items)

    curated_jds = select_curated_200(raw_jds)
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
        f"listed companies covering {len(career_counts)} careers to {OUT_FILE}"
    )
    print("Company breakdown:", json.dumps(company_counts, ensure_ascii=False))


if __name__ == "__main__":
    main()
