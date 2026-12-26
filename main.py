#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
国内 AI 每日精选（10条 · 周度热词过滤 + 严格均摊版）自动抓取与邮件推送脚本
==========================================================================
核心机制：
1. 第一阶段（近一周热词挖掘）：从 4 大国内直连平台拉取最近 7 天内容池，自动提取本周讨论度最高的
   AI 热点关键词（如 Antigravity、Gemini、Claude Code、Agent、DeepSeek 等）
2. 第二阶段（热词精准过滤）：基于本周热门关键词对视频与文章进行精准过滤、标签标注与综合排序
   - B站 AI 科技：按 AI / 智能体 / Claude Code / Agent / Antigravity / Gemini / DeepSeek
     等精准标签筛选科技 UP 主测评与行业讨论，严格剔除教学/教程类视频及 AI 短剧/漫剧/翻唱/鬼畜
   - 硅星人 (Silicon Star)：硅谷与国内 AI 前沿深度报道
   - 掘金 · AI / 独立开发：国内开发者与独立开发者的实战讨论与复盘
   - IT之家 · AI 热议：国内高活跃科技社区 AI 热点讨论
3. 平台严格轮询均摊（10 条精选）：硬性规定同一平台最多入选 3 条（4 平台自动均摊 3+3+2+2=10），
   绝不出现单一平台超额霸屏
4. 渲染带「近一周 AI 热词榜」的手机/电脑双端自适应 HTML 邮件，通过 SMTP（默认 QQ 邮箱）定时发送

运行方式：
- 本地预览排版（不发邮件，生成 preview.html）：python main.py --dry-run
- 正式发送邮件：python main.py
"""

from __future__ import annotations

import argparse
import calendar
import html
import json
import logging
import math
import os
import re
import smtplib
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr, formatdate, parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import feedparser
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# 尝试加载本地 .env 文件（GitHub Actions 环境中直接读取系统环境变量，不受影响）
try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


# =============================================================================
# 1. 全局常量与过滤/标签配置
# =============================================================================

# 北京时间时区（UTC+8）
BEIJING_TZ = timezone(timedelta(hours=8))

# 单次 HTTP 请求超时时间：(连接超时秒数, 读取超时秒数)，连接不通时快速失败
REQUEST_TIMEOUT = (6, 12)

# 默认精选条数（10 条）
DEFAULT_MAX_TOTAL_ITEMS = 10

# 单个平台硬性上限（严格均摊：同一平台绝不超过 3 条）
DEFAULT_MAX_PER_SOURCE = 3

# 默认热词发现与内容时间窗口：最近一周（168 小时 = 7 天）
DEFAULT_LOOKBACK_HOURS = 168

# B站视频发布时间硬性上限：严格 3 天以内（72 小时）
DEFAULT_BILI_MAX_AGE_HOURS = 72

# 跨天历史去重保留天数（默认 7 天：7 天内推过的文章与视频绝不重复推送）
DEFAULT_HISTORY_RETENTION_DAYS = 7

# 历史推送记录文件路径（GitHub Actions 会在发信成功后自动回写到仓库实现跨天持久化）
HISTORY_FILE_PATH = Path(__file__).resolve().parent / "sent_history.json"

# 每周自动提取的热门关键词个数上限
TOP_WEEKLY_KEYWORDS_LIMIT = 12

# 硅星人主/备 RSS 地址（支持通过环境变量 SILICON_STAR_RSS_URL 覆盖）
DEFAULT_SILICON_STAR_RSS = (
    "https://wechat2rss.bestblogs.dev/feed/c62ceda9eed269d851802bdbc5f33c4fabbf7462.xml"
)
FALLBACK_PINGWEST_RSS = "https://www.pingwest.com/feed/all"

# IT之家官方 RSS（高活跃中文科技讨论社区）
ITHOME_RSS_URL = "https://www.ithome.com/rss/"

# 模拟常规浏览器请求头
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

# 初筛 AI 主题识别关键词
AI_FILTER_KEYWORDS = (
    "人工智能",
    "大模型",
    "大语言模型",
    "智能体",
    "具身智能",
    "人形机器人",
    "机器狗",
    "深度学习",
    "机器学习",
    "神经网络",
    "算力",
    "提示词",
    "微调",
    "多模态",
    "本地部署",
    "开源模型",
    "自动驾驶",
    "ai编程",
    "ai工具",
    "ai助手",
    "ai搜索",
    "ai应用",
    "ai工作流",
    "ai产品",
    "ai创业",
    "ai手机",
    "ai眼镜",
    "antigravity",
    "gemini",
    "claude",
    "claude code",
    "anthropic",
    "openai",
    "chatgpt",
    "gpt",
    "codex",
    "deepmind",
    "deepseek",
    "深度求索",
    "qwen",
    "通义",
    "千问",
    "豆包",
    "kimi",
    "月之暗面",
    "智谱",
    "chatglm",
    "glm",
    "文心",
    "混元",
    "元宝",
    "minimax",
    "可灵",
    "即梦",
    "seedance",
    "sora",
    "comfyui",
    "llama",
    "mistral",
    "grok",
    "cursor",
    "windsurf",
    "trae",
    "copilot",
    "devin",
    "manus",
    "openclaw",
    "notebooklm",
    "vibe coding",
    "ollama",
    "vllm",
    "langchain",
    "langgraph",
    "dify",
    "coze",
    "扣子",
    "n8n",
    "mcp",
    "skill",
    "skills",
    "rag",
    "agent",
    "llm",
    "aigc",
    "transformer",
    "huggingface",
    "宇树",
    "英伟达",
    "nvidia",
)

# 独立英文词 "ai" 需按边界匹配，避免误判 mail/daily/detail 等普通英文词
AI_WORD_PATTERN = re.compile(r"(?<![a-zA-Z])ai(?![a-zA-Z])", re.IGNORECASE)

# B站核心视频标签配置：(匹配关键词列表, 规范展示标签, 匹配加权分)
BILI_TAG_RULES: tuple[tuple[tuple[str, ...], str, float], ...] = (
    (
        (
            "ai日报",
            "ai早报",
            "ai晚报",
            "ai周报",
            "ai资讯",
            "ai新闻",
            "ai快讯",
            "前沿资讯",
            "科技资讯",
            "大模型资讯",
            "ai圈",
            "重磅发布",
            "刚刚发布",
            "大地震",
            "官宣",
            "行业动态",
            "国内外ai",
        ),
        "AI资讯",
        18.0,
    ),
    (("antigravity",), "Antigravity", 16.0),
    (("claude code", "claudecode"), "Claude Code", 16.0),
    (("gemini",), "Gemini", 15.0),
    (("deepseek", "深度求索"), "DeepSeek", 15.0),
    (("智能体",), "智能体", 14.0),
    (("agent", "agents", "openclaw", "manus"), "Agent", 14.0),
    (("claude", "anthropic"), "Claude", 13.0),
    (("cursor", "windsurf", "trae", "vibe coding", "codex", "ai编程"), "AI编程", 12.0),
    (("mcp", "rag", "skill", "skills", "dify", "coze", "n8n"), "MCP/工作流", 12.0),
    (("测评", "实测", "评测", "横评", "上手", "对比"), "测评", 12.0),
    (("对话", "访谈", "专访", "播客", "对谈", "圆桌"), "行业对话", 12.0),
    (("openai", "gpt", "chatgpt", "sora"), "OpenAI", 11.0),
    (("qwen", "千问", "通义", "kimi", "豆包", "智谱", "glm", "大模型"), "大模型", 10.0),
    (("ai", "人工智能"), "AI", 8.0),
)

# B站精准搜索补充的标签词（重点聚焦近 3 天国内外 AI 日报、新闻资讯与前沿模型动态）
BILI_SEARCH_TAGS = (
    "AI 日报",
    "AI 资讯 新闻",
    "AI 大模型 最新",
    "Gemini OpenAI Claude",
    "DeepSeek AI",
    "AI 智能体 Agent",
)

# B站严格排除词（标题+简介命中即过滤）：过滤教学/教程类视频及 AI 短剧、漫剧、翻唱、鬼畜、整活
BILI_EXCLUDE_KEYWORDS = (
    # 教学 / 教程 / 课程类屏蔽词
    "教程",
    "教学",
    "保姆级",
    "手把手",
    "零基础",
    "0基础",
    "入门到精通",
    "从入门到",
    "新手入门",
    "小白入门",
    "入门指南",
    "全套课程",
    "系统课",
    "视频课",
    "实战课",
    "实操课",
    "公开课",
    "训练营",
    "培训班",
    "网课",
    "速成课",
    "一节课",
    "教学视频",
    "教你如何",
    "手把手教",
    # AI 短剧 / 娱乐整活类屏蔽词
    "短剧",
    "漫剧",
    "微短剧",
    "爽剧",
    "小剧场",
    "ai剧",
    "ai短片",
    "ai动画",
    "ai电影",
    "ai翻唱",
    "ai翻拍",
    "ai唱歌",
    "ai歌手",
    "ai写歌",
    "ai配音",
    "ai换脸",
    "ai漫",
    "ai故事",
    "ai绘本",
    "重生",
    "逆袭",
    "穿越",
    "霸总",
    "大结局",
    "连续剧",
    "第一集",
    "第1集",
    "番外",
    "鬼畜",
    "整活",
    "恶搞",
    "抽象",
    "沙雕",
    "二创",
    "同人",
    "剧情演绎",
    "喜剧",
    "悬疑剧",
    "古装",
    "修仙",
    "末世",
    "甜宠",
    "mv",
)

# B站标题级教学类屏蔽词（仅检查标题，避免误杀正经测评视频简介里的顺口提及）
BILI_TITLE_TUTORIAL_KEYWORDS = (
    "入门",
    "小白",
    "课程",
    "教你",
    "怎么用",
    "怎么安装",
    "如何安装",
    "如何部署",
    "安装指南",
    "配置指南",
    "使用指南",
    "新手必看",
    "基础篇",
    "进阶篇",
    "第1讲",
    "第一讲",
    "第1课",
    "第一课",
    "tutorial",
    "course",
)

# B站允许的科技/知识类分区关键词
BILI_ALLOWED_TNAMES = (
    "科技",
    "数码",
    "计算机",
    "软件",
    "极客",
    "科学",
    "科普",
    "知识",
    "财经",
    "商业",
    "职场",
    "社科",
    "资讯",
    "硬件",
    "编程",
    "人工智能",
)

# 自动提取英文/混合热词时的常见停用词
EN_STOPWORDS = {
    "ai",
    "the",
    "and",
    "for",
    "with",
    "from",
    "this",
    "that",
    "your",
    "you",
    "are",
    "was",
    "how",
    "why",
    "what",
    "who",
    "new",
    "all",
    "can",
    "not",
    "but",
    "use",
    "using",
    "pro",
    "max",
    "plus",
    "mini",
    "ultra",
    "app",
    "web",
    "api",
    "sdk",
    "cli",
    "ide",
    "url",
    "rss",
    "com",
    "www",
    "http",
    "https",
    "html",
    "json",
    "pdf",
    "img",
    "png",
    "jpg",
    "top",
    "one",
    "two",
    "free",
    "best",
    "full",
    "code",
    "open",
    "source",
    "data",
    "tech",
    "news",
    "blog",
    "post",
    "more",
    "vs",
    "up",
    "pc",
    "os",
    "ios",
    "mac",
    "win",
    "gpu",
    "cpu",
    "tpu",
    "ram",
    "ssd",
    "usb",
    "ceo",
    "cto",
    "ipo",
    "pr",
    "ui",
    "ux",
    "qa",
    "it",
    "in",
    "on",
    "to",
    "of",
    "by",
    "at",
    "as",
    "is",
    "be",
    "or",
    "no",
    "go",
    "do",
    "so",
    "we",
    "my",
    "day",
    "week",
    "year",
    "time",
    "2024",
    "2025",
    "2026",
    "2027",
    "v1",
    "v2",
    "v3",
    "v4",
    "beta",
    "alpha",
    "test",
    "demo",
    "tool",
    "tools",
    "model",
    "models",
    "chat",
    "bot",
    "cloud",
    "build",
    "public",
    "github",
    "google",
    "meta",
    "apple",
    "microsoft",
    "amazon",
    "silicon",
    "star",
}

# 英文多词热词优先识别
KNOWN_MULTIWORD_TOPICS = (
    "Claude Code",
    "Vibe Coding",
    "Build in Public",
    "OpenAI Codex",
    "Google Gemini",
    "DeepSeek R1",
    "DeepSeek V3",
    "GPT-5",
    "GPT-4o",
    "Claude 4",
    "Gemini 3",
    "Gemini 2.5",
    "Qwen 3",
    "AI Agent",
)

# 中文 AI 核心话题词典
CN_TOPIC_TERMS = (
    "大模型",
    "智能体",
    "具身智能",
    "人形机器人",
    "机器人",
    "AI编程",
    "AI工作流",
    "AI手机",
    "AI眼镜",
    "AI搜索",
    "AI助手",
    "AI视频",
    "开源模型",
    "本地部署",
    "多模态",
    "深度求索",
    "通义千问",
    "千问",
    "豆包",
    "智谱",
    "文心",
    "混元",
    "元宝",
    "可灵",
    "即梦",
    "宇树",
    "英伟达",
    "自动驾驶",
    "算力",
    "推理模型",
    "微调",
    "独立开发",
    "提示词",
)

# 英文热词规范展示名
CANONICAL_DISPLAY_NAME: dict[str, str] = {
    "antigravity": "Antigravity",
    "gemini": "Gemini",
    "claude": "Claude",
    "claude code": "Claude Code",
    "openai": "OpenAI",
    "chatgpt": "ChatGPT",
    "deepseek": "DeepSeek",
    "cursor": "Cursor",
    "windsurf": "Windsurf",
    "trae": "Trae",
    "copilot": "Copilot",
    "codex": "Codex",
    "qwen": "Qwen",
    "kimi": "Kimi",
    "glm": "GLM",
    "llama": "Llama",
    "grok": "Grok",
    "sora": "Sora",
    "manus": "Manus",
    "openclaw": "OpenClaw",
    "notebooklm": "NotebookLM",
    "seedance": "Seedance",
    "minimax": "MiniMax",
    "mcp": "MCP",
    "rag": "RAG",
    "agent": "Agent",
    "llm": "LLM",
    "dify": "Dify",
    "coze": "Coze",
    "n8n": "n8n",
    "ollama": "Ollama",
    "vllm": "vLLM",
    "comfyui": "ComfyUI",
    "langchain": "LangChain",
    "langgraph": "LangGraph",
    "nvidia": "NVIDIA",
    "vibe coding": "Vibe Coding",
    "build in public": "Build in Public",
    "ai agent": "AI Agent",
    "deepseek r1": "DeepSeek R1",
    "deepseek v3": "DeepSeek V3",
    "gpt-5": "GPT-5",
    "gpt-4o": "GPT-4o",
    "gemini 3": "Gemini 3",
    "gemini 2.5": "Gemini 2.5",
    "claude 4": "Claude 4",
    "qwen 3": "Qwen 3",
}

# "Build in Public" / 独立开发加权词（用于掘金）
BUILD_IN_PUBLIC_KEYWORDS = (
    "build in public",
    "buildinpublic",
    "独立开发",
    "独立开发者",
    "indie hacker",
    "一人公司",
    "从0到1",
    "从 0 到 1",
    "出海",
    "mvp",
    "上线",
    "复盘",
    "变现",
    "副业",
    "做了一个",
    "手搓",
    "开源项目",
    "vibe coding",
    "开发日志",
)

# 日志配置
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("ai_daily_news")


# =============================================================================
# 2. 数据模型定义
# =============================================================================


@dataclass
class NewsItem:
    """单条 AI 热门内容的结构化数据模型。"""

    title: str
    summary: str
    link: str
    source: str
    category: str
    published_at: datetime
    badge_bg: str
    badge_color: str
    cta_text: str = "查看详情"
    author: str = ""
    popularity_label: str = ""
    engagement_value: float = 0.0
    base_weight: float = 20.0
    extra_bonus: float = 0.0
    heat_score: float = 0.0
    matched_topics: list[str] = field(default_factory=list)
    bvid: str = ""
    duration_text: str = ""
    video_brief: str = ""
    video_highlights: list[str] = field(default_factory=list)


@dataclass
class WeeklyTopic:
    """近一周自动挖掘出的热门讨论关键词。"""

    name: str
    score: float
    mentions: int
    platform_count: int


# =============================================================================
# 3. 通用工具函数
# =============================================================================


def create_http_session() -> requests.Session:
    """创建 HTTP Session：仅对临时 5xx/429 做 1 次重试，连接超时直接快速失败。"""
    session = requests.Session()
    retry_strategy = Retry(
        total=1,
        connect=0,
        read=1,
        status=1,
        backoff_factor=0.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "POST"],
    )
    adapter = HTTPAdapter(max_retries=retry_strategy)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    session.headers.update(DEFAULT_HEADERS)
    return session


def is_ai_related(text: str) -> bool:
    """判断文本是否与 AI / 大模型 / 智能体 / AI 编程等主题相关。"""
    if not text:
        return False
    lower_text = text.lower()
    if any(kw in lower_text for kw in AI_FILTER_KEYWORDS):
        return True
    return bool(AI_WORD_PATTERN.search(text))


def is_build_in_public_related(text: str) -> bool:
    """判断文本是否包含 Build in Public / 独立开发实战特征。"""
    if not text:
        return False
    lower_text = text.lower()
    return any(kw in lower_text for kw in BUILD_IN_PUBLIC_KEYWORDS)


def match_bili_video_tags(
    title: str,
    desc: str,
    tname: str,
    from_search: bool = False,
) -> tuple[bool, str, float]:
    """
    按照 B站精准标签（AI、智能体、Claude Code、Agent、Antigravity、Gemini、DeepSeek、测评、行业对话等）
    筛选科技 UP 主视频，并严格排除教学/教程类视频及 AI 短剧/漫剧/翻唱/鬼畜。
    返回：(是否通过, 视频展示标签如 "Antigravity · Gemini", 加权分)
    """
    title_low = (title or "").lower()
    combined_raw = f"{title} {desc}"
    combined_low = combined_raw.lower()

    # 1. 黑名单一票否决：排除教学/教程/课程类视频及 AI 短剧、漫剧、翻唱、鬼畜、整活等
    if any(bad in combined_low for bad in BILI_EXCLUDE_KEYWORDS):
        return False, "", 0.0
    if any(bad in title_low for bad in BILI_TITLE_TUTORIAL_KEYWORDS):
        return False, "", 0.0

    # 2. 按优先级匹配 B站精准标签（标题命中权重高于简介，多标签累加体现内容相关度）
    matched_labels: list[str] = []
    relevance_bonus = 0.0
    for keywords, label, weight in BILI_TAG_RULES:
        hit_title = False
        hit_desc = False
        for kw in keywords:
            if kw == "ai":
                if AI_WORD_PATTERN.search(title or ""):
                    hit_title = True
                    break
                if AI_WORD_PATTERN.search(desc or ""):
                    hit_desc = True
            elif kw.isascii() and len(kw) <= 4:
                pat = rf"(?<![a-zA-Z0-9]){re.escape(kw)}(?![a-zA-Z0-9])"
                if re.search(pat, title_low):
                    hit_title = True
                    break
                if re.search(pat, (desc or "").lower()):
                    hit_desc = True
            else:
                if kw in title_low:
                    hit_title = True
                    break
                if kw in (desc or "").lower():
                    hit_desc = True
        if (hit_title or hit_desc) and label not in matched_labels:
            matched_labels.append(label)
            # 标题直接命中给满分权重，仅简介命中给 65% 权重；多标签命中叠加相关度加分
            step_score = weight if hit_title else weight * 0.65
            if relevance_bonus == 0.0:
                relevance_bonus = step_score
            else:
                relevance_bonus += min(6.0, step_score * 0.35)

    if not matched_labels:
        return False, "", 0.0

    # 如果只泛泛命中了 "AI"，要求落在科技/知识核心分区内，避免杂项混入
    in_tech_zone = any(zone in (tname or "") for zone in BILI_ALLOWED_TNAMES)
    specific_tags = [lb for lb in matched_labels if lb != "AI"]
    if not from_search and not specific_tags and not in_tech_zone:
        return False, "", 0.0

    # 组合最多 2 个核心标签展示在卡片上（如 "AI资讯 · Gemini" / "Antigravity · 测评"）
    display_category = " · ".join(matched_labels[:2])
    return True, display_category, round(min(36.0, relevance_bonus), 2)


def clean_text(raw_text: str, max_length: int = 160, fallback: str = "") -> str:
    """去除 HTML 标签与冗余空白，按长度优雅截断。"""
    if not raw_text:
        return fallback

    text = re.sub(r"<(script|style).*?>.*?</\1>", "", raw_text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()

    if not text or text == "-":
        return fallback

    if len(text) > max_length:
        text = text[: max_length - 1].rstrip(" ,.;:，。；：") + "…"
    return text


def sanitize_url(url: str) -> str:
    """校验链接协议，仅保留安全的 http/https 链接。"""
    url = (url or "").strip()
    if url.startswith("//"):
        url = "https:" + url
    parsed = urlparse(url)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return url
    return ""


def format_count(num: int | float) -> str:
    """将较大互动数字格式化为易读的中文单位（如 12.4万、3.2千）。"""
    val = int(num or 0)
    if val >= 100_000_000:
        return f"{val / 100_000_000:.1f}亿"
    if val >= 10_000:
        return f"{val / 10_000:.1f}万"
    if val >= 1_000:
        return f"{val / 1_000:.1f}千"
    return str(val)


def parse_timestamp(ts: Any, fallback_dt: datetime) -> datetime:
    """将秒级或毫秒级时间戳转换为北京时间。"""
    try:
        val = float(ts)
        if val > 10_000_000_000:
            val /= 1000.0
        if val > 0:
            return datetime.fromtimestamp(val, tz=timezone.utc).astimezone(BEIJING_TZ)
    except (TypeError, ValueError, OverflowError):
        pass
    return fallback_dt


def parse_entry_datetime(entry: Any, fallback_dt: datetime) -> datetime:
    """兼容解析 RSS/Atom 条目的发布时间并统一转换为北京时间。"""
    for field_name in ("published_parsed", "updated_parsed", "created_parsed"):
        parsed_struct = entry.get(field_name)
        if parsed_struct:
            try:
                ts = calendar.timegm(parsed_struct)
                return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(BEIJING_TZ)
            except (TypeError, ValueError, OverflowError):
                pass

    for field_name in ("published", "updated", "created"):
        raw_date = entry.get(field_name)
        if not raw_date:
            continue
        try:
            dt = parsedate_to_datetime(raw_date)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(BEIJING_TZ)
        except (TypeError, ValueError):
            pass
        try:
            dt = datetime.fromisoformat(str(raw_date).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(BEIJING_TZ)
        except ValueError:
            pass

    return fallback_dt


def extract_rss_summary(entry: Any, fallback: str) -> str:
    """优先提取 RSS 摘要，若 summary 过短则自动回退到正文 content 提取。"""
    summary = clean_text(entry.get("summary") or entry.get("description") or "", max_length=155)
    if len(summary) < 20 and entry.get("content"):
        body_html = entry["content"][0].get("value", "")
        summary = clean_text(body_html, max_length=155)
    return summary or fallback


# =============================================================================
# 4. 第一阶段：近一周热门 AI 话题关键词自动发现引擎
# =============================================================================


def extract_candidate_topics(text: str) -> set[str]:
    """从单条标题/摘要中提取潜在 AI 热门话题词（中英文专有名词自动识别）。"""
    if not text:
        return set()

    found_keys: set[str] = set()
    lower_text = text.lower()

    for phrase in KNOWN_MULTIWORD_TOPICS:
        if phrase.lower() in lower_text:
            found_keys.add(phrase.lower())

    en_tokens = re.findall(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9._-]{1,21}(?![A-Za-z0-9])", text)
    for raw_tok in en_tokens:
        tok = raw_tok.strip("._-").lower()
        if not tok or tok in EN_STOPWORDS:
            continue
        if len(tok) <= 2:
            continue
        if len(tok) == 3 and tok not in ("mcp", "rag", "llm", "glm", "gpt", "n8n", "agi"):
            continue
        if tok.isdigit():
            continue
        found_keys.add(tok)

    for term in CN_TOPIC_TERMS:
        if term.lower() in lower_text:
            found_keys.add(term.lower())

    return found_keys


def format_topic_display(key: str) -> str:
    """将归一化后的关键词格式化为美观的展示名称。"""
    if key in CANONICAL_DISPLAY_NAME:
        return CANONICAL_DISPLAY_NAME[key]
    if key.isascii():
        return key.title() if len(key) > 3 else key.upper()
    return key


def discover_weekly_hot_keywords(
    items: list[NewsItem],
    now_bj: datetime,
    lookback_hours: int,
    top_n: int = TOP_WEEKLY_KEYWORDS_LIMIT,
) -> list[WeeklyTopic]:
    """基于近一周（默认 7 天）全部抓取池自动挖掘本周讨论度最高的 AI 关键词。"""
    cutoff_dt = now_bj - timedelta(hours=lookback_hours)
    recent_pool = [it for it in items if it.published_at >= cutoff_dt]
    corpus = recent_pool if len(recent_pool) >= 10 else items

    topic_score: Counter[str] = Counter()
    topic_mentions: Counter[str] = Counter()
    topic_platforms: dict[str, set[str]] = defaultdict(set)

    for item in corpus:
        title_topics = extract_candidate_topics(item.title)
        summary_topics = extract_candidate_topics(item.summary) - title_topics
        heat_factor = 1.0 + min(1.6, math.log1p(max(0.0, item.engagement_value)) / 6.0)

        for kw in title_topics:
            topic_score[kw] += 3.0 * heat_factor
            topic_mentions[kw] += 1
            topic_platforms[kw].add(item.source)

        for kw in summary_topics:
            topic_score[kw] += 1.2 * heat_factor
            topic_mentions[kw] += 1
            topic_platforms[kw].add(item.source)

    ranked_topics: list[WeeklyTopic] = []
    for kw, raw_score in topic_score.items():
        mentions = topic_mentions[kw]
        plat_cnt = len(topic_platforms[kw])
        if mentions < 2 and kw not in CANONICAL_DISPLAY_NAME:
            continue
        cross_platform_boost = 1.0 + (plat_cnt - 1) * 0.65
        final_score = round(raw_score * cross_platform_boost, 2)
        ranked_topics.append(
            WeeklyTopic(
                name=format_topic_display(kw),
                score=final_score,
                mentions=mentions,
                platform_count=plat_cnt,
            )
        )

    ranked_topics.sort(key=lambda t: (t.score, t.platform_count, t.mentions), reverse=True)

    focus_raw = (os.getenv("FOCUS_KEYWORDS") or "").strip()
    pinned: list[WeeklyTopic] = []
    existing_lower = set()
    if focus_raw:
        for raw_kw in re.split(r"[,，;\n]+", focus_raw):
            kw = raw_kw.strip()
            if not kw:
                continue
            low = kw.lower()
            if low in existing_lower:
                continue
            existing_lower.add(low)
            pinned.append(
                WeeklyTopic(
                    name=format_topic_display(low) if low in CANONICAL_DISPLAY_NAME else kw,
                    score=999.0,
                    mentions=max(1, topic_mentions.get(low, 0)),
                    platform_count=max(1, len(topic_platforms.get(low, set()))),
                )
            )

    final_topics: list[WeeklyTopic] = list(pinned)
    for topic in ranked_topics:
        low = topic.name.lower()
        if low in existing_lower:
            continue
        existing_lower.add(low)
        final_topics.append(topic)
        if len(final_topics) >= top_n:
            break

    logger.info(
        "近一周热门 AI 关键词提取完成（Top %d）：%s",
        len(final_topics),
        "、".join(f"{t.name}({t.mentions}次/{t.platform_count}平台)" for t in final_topics),
    )
    return final_topics


def match_item_topics(item: NewsItem, weekly_topics: list[WeeklyTopic]) -> tuple[list[str], float]:
    """计算单条内容命中了哪些近一周热门关键词，返回展示标签与加权分。"""
    title_low = item.title.lower()
    summary_low = item.summary.lower()
    matched: list[str] = []
    topic_bonus = 0.0

    for rank_idx, topic in enumerate(weekly_topics):
        kw_low = topic.name.lower()
        if kw_low.isascii():
            pat = re.compile(rf"(?<![a-zA-Z0-9]){re.escape(kw_low)}(?![a-zA-Z0-9])", re.IGNORECASE)
            in_title = bool(pat.search(title_low))
            in_summary = bool(pat.search(summary_low))
        else:
            in_title = kw_low in title_low
            in_summary = kw_low in summary_low

        if in_title or in_summary:
            matched.append(topic.name)
            rank_weight = max(0.55, 1.0 - rank_idx * 0.04)
            topic_bonus += (18.0 if in_title else 8.0) * rank_weight

    return matched[:3], round(min(50.0, topic_bonus), 2)


def score_item_with_topics(
    item: NewsItem,
    now_bj: datetime,
    lookback_hours: int,
    weekly_topics: list[WeeklyTopic],
) -> None:
    """结合「本周热词精准匹配度 + 垂类相关度 + 时间新鲜度 + 互动参考」计算最终得分。"""
    matched_topics, topic_bonus = match_item_topics(item, weekly_topics)
    item.matched_topics = matched_topics

    age_hours = max(0.0, (now_bj - item.published_at).total_seconds() / 3600.0)
    freshness_score = 28.0 * math.exp(-age_hours / max(lookback_hours * 0.7, 36.0))

    engagement_score = 0.0
    if item.engagement_value > 0:
        # B站视频优先按相关度排序，不以播放量主导，互动仅作轻量微调（上限 10 分）
        if item.bvid:
            engagement_score = min(10.0, 1.8 * math.log1p(item.engagement_value))
        else:
            engagement_score = min(45.0, 7.5 * math.log1p(item.engagement_value))

    item.heat_score = round(
        item.base_weight + engagement_score + freshness_score + item.extra_bonus + topic_bonus,
        2,
    )


# =============================================================================
# 5. 数据源抓取模块（单点异常隔离，互不影响）
# =============================================================================


def fetch_bilibili_ai_tech(
    session: requests.Session,
    now_bj: datetime,
) -> tuple[list[NewsItem], str]:
    """
    抓取 B站（Bilibili）AI 科技视频：
    1. 拉取科技区热榜 + 知识区热榜 + 全站热门
    2. 尝试按精准标签（Claude Code / Antigravity / Gemini / 智能体 / DeepSeek）补充检索近期热门视频
    3. 统一按新标签规则（AI、智能体、Claude Code、Agent、Antigravity、Gemini、教程、DeepSeek 等）
       标注与过滤，严格剔除 AI 短剧、漫剧、翻唱、鬼畜。
    """
    source_name = "B站 AI 科技"
    items: list[NewsItem] = []
    seen_bvids: set[str] = set()

    bili_max_age_hours = int(
        os.getenv("BILI_MAX_AGE_HOURS") or str(DEFAULT_BILI_MAX_AGE_HOURS)
    )
    bili_cutoff_dt = now_bj - timedelta(hours=bili_max_age_hours)
    bili_cutoff_ts = int(bili_cutoff_dt.timestamp())
    now_ts = int(now_bj.timestamp())

    bili_headers = {
        "Referer": "https://www.bilibili.com/",
        "Origin": "https://www.bilibili.com",
    }

    ensure_bilibili_cookies(session, bili_headers)

    endpoints = [
        ("科技区热榜", "https://api.bilibili.com/x/web-interface/ranking/v2", {"rid": 188, "type": "all"}),
        ("知识区热榜", "https://api.bilibili.com/x/web-interface/ranking/v2", {"rid": 36, "type": "all"}),
        ("全站热门", "https://api.bilibili.com/x/web-interface/popular", {"ps": 50, "pn": 1}),
    ]

    ok_endpoints = 0
    for ep_name, url, params in endpoints:
        try:
            resp = session.get(url, params=params, headers=bili_headers, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            payload = resp.json()
            if payload.get("code") != 0:
                logger.info("B站子接口 [%s] 返回 code=%s，已跳过", ep_name, payload.get("code"))
                continue

            data = payload.get("data") or {}
            video_list = data.get("list") or data.get("archives") or []
            ok_endpoints += 1

            for v in video_list:
                bvid = (v.get("bvid") or "").strip()
                if not bvid or bvid in seen_bvids:
                    continue

                # 严格要求 B站视频发布时间在最近 3 天（72 小时）以内
                pub_dt = parse_timestamp(v.get("pubdate"), fallback_dt=now_bj)
                if pub_dt < bili_cutoff_dt:
                    continue

                raw_title = v.get("title") or ""
                raw_desc = v.get("desc") or ""
                tname = v.get("tname") or ""

                passed, tag_label, tag_bonus = match_bili_video_tags(
                    raw_title, raw_desc, tname, from_search=False
                )
                if not passed:
                    continue

                seen_bvids.add(bvid)
                title = clean_text(raw_title, max_length=110)
                if not title:
                    continue

                stat = v.get("stat") or {}
                views = int(stat.get("view") or 0)
                replies = int(stat.get("reply") or 0)
                likes = int(stat.get("like") or 0)
                danmaku = int(stat.get("danmaku") or 0)

                owner = (v.get("owner") or {}).get("name") or ""
                dur_text = format_duration_value(v.get("duration"))

                fallback_summary = (
                    f"科技 UP 主「{owner}」发布于 B站{tname or '科技'}区（标签：{tag_label}），"
                    f"当前 {format_count(views)} 播放 · {format_count(danmaku)} 弹幕 · {format_count(replies)} 条评论。"
                )
                summary = clean_text(raw_desc, max_length=150, fallback=fallback_summary)
                if len(summary) < 12:
                    summary = fallback_summary

                # B站优先按相关度排序，不把播放量计入排序权重，仅保留轻量评论讨论参考
                engagement = replies * 2.0 + likes * 0.1

                items.append(
                    NewsItem(
                        title=title,
                        summary=summary,
                        link=f"https://www.bilibili.com/video/{bvid}",
                        source=source_name,
                        category=tag_label,
                        published_at=pub_dt,
                        badge_bg="#ffe6f0",
                        badge_color="#d6336c",
                        cta_text="去 B站 观看",
                        author=f"UP主: {owner}" if owner else "",
                        popularity_label=(
                            f"🔥 {format_count(views)}播放 · {format_count(replies)}评论 · {format_count(likes)}赞"
                        ),
                        engagement_value=engagement,
                        base_weight=23.0,
                        extra_bonus=tag_bonus,
                        bvid=bvid,
                        duration_text=dur_text,
                    )
                )
        except Exception as exc:
            logger.warning("B站子接口 [%s] 抓取异常：%s", ep_name, exc)

    # 按 AI 资讯与热点关键词搜索最近 3 天内视频：优先按综合相关度（totalrank）排序而非播放量
    search_url = "https://api.bilibili.com/x/web-interface/search/type"
    for kw in BILI_SEARCH_TAGS:
        try:
            resp = session.get(
                search_url,
                params={
                    "search_type": "video",
                    "keyword": kw,
                    "order": "totalrank",
                    "pubtime_begin_s": bili_cutoff_ts,
                    "pubtime_end_s": now_ts,
                    "page": 1,
                    "page_size": 10,
                },
                headers=bili_headers,
                timeout=(4, 8),
            )
            resp.raise_for_status()
            payload = resp.json()
            if payload.get("code") != 0:
                logger.info("B站标签搜索返回 code=%s，停止搜索补充（仅使用热榜）", payload.get("code"))
                break

            result_list = (payload.get("data") or {}).get("result") or []
            for rank_pos, v in enumerate(result_list):
                bvid = (v.get("bvid") or "").strip()
                if not bvid or bvid in seen_bvids:
                    continue

                # 二次硬校验：严格只保留 3 天以内发布的视频
                pub_dt = parse_timestamp(v.get("pubdate"), fallback_dt=now_bj)
                if pub_dt < bili_cutoff_dt:
                    continue

                raw_title = v.get("title") or ""
                raw_desc = v.get("description") or ""
                tname = v.get("typename") or ""

                passed, tag_label, tag_bonus = match_bili_video_tags(
                    raw_title, raw_desc, tname, from_search=True
                )
                if not passed:
                    continue

                seen_bvids.add(bvid)
                title = clean_text(raw_title, max_length=110)
                if not title:
                    continue

                views = int(v.get("play") or 0)
                replies = int(v.get("review") or 0)
                likes = int(v.get("like") or 0)
                owner = (v.get("author") or "").strip()
                dur_text = format_duration_value(v.get("duration"))

                fallback_summary = (
                    f"UP主「{owner}」分享的「{tag_label}」相关内容，"
                    f"累计 {format_count(views)} 播放 · {format_count(replies)} 条评论。"
                )
                summary = clean_text(raw_desc, max_length=150, fallback=fallback_summary)
                if len(summary) < 12:
                    summary = fallback_summary

                # 按搜索相关度位次微幅加分（第 1 位 +6 分递减），不以播放量主导排序
                rank_relevance_bonus = max(0.0, 6.0 - rank_pos * 0.6)
                engagement = replies * 2.0 + likes * 0.1

                items.append(
                    NewsItem(
                        title=title,
                        summary=summary,
                        link=f"https://www.bilibili.com/video/{bvid}",
                        source=source_name,
                        category=tag_label,
                        published_at=pub_dt,
                        badge_bg="#ffe6f0",
                        badge_color="#d6336c",
                        cta_text="去 B站 观看",
                        author=f"UP主: {owner}" if owner else "",
                        popularity_label=(
                            f"🔥 {format_count(views)}播放 · {format_count(replies)}评论"
                            + (f" · {format_count(likes)}赞" if likes else "")
                        ),
                        engagement_value=engagement,
                        base_weight=23.0,
                        extra_bonus=round(tag_bonus + rank_relevance_bonus, 2),
                        bvid=bvid,
                        duration_text=dur_text,
                    )
                )
        except Exception:
            break

    if ok_endpoints == 0 and not items:
        return [], f"{source_name}(失败)"

    logger.info(
        "抓取成功：%s，获取 %d 条近 %d 小时内 AI 资讯/科技视频（已剔除教学与短剧）",
        source_name,
        len(items),
        bili_max_age_hours,
    )
    return items, f"{source_name}({len(items)})"


def fetch_silicon_star(
    session: requests.Session,
    now_bj: datetime,
) -> tuple[list[NewsItem], str]:
    """
    抓取「硅星人 (Silicon Star)」深度内容：
    1. 优先拉取 SILICON_STAR_RSS_URL 或 BestBlogs 维护的硅星人Pro 公开 RSS
    2. 若主源暂时不可用，自动降级至品玩官方 RSS 并筛选硅星人/AI 内容
    """
    source_name = "硅星人"
    primary_url = (os.getenv("SILICON_STAR_RSS_URL") or DEFAULT_SILICON_STAR_RSS).strip()
    candidate_feeds = [
        ("主源(硅星人Pro)", primary_url, False),
        ("备用源(品玩AI)", FALLBACK_PINGWEST_RSS, True),
    ]

    for label, rss_url, need_filter in candidate_feeds:
        rss_url = sanitize_url(rss_url)
        if not rss_url:
            continue
        try:
            logger.info("正在抓取数据源：%s [%s] ...", source_name, label)
            resp = session.get(rss_url, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()

            feed = feedparser.parse(resp.content)
            if not feed.entries:
                logger.info("硅星人 [%s] 无条目，尝试下一个备选源", label)
                continue

            items: list[NewsItem] = []
            for entry in feed.entries[:30]:
                title = clean_text(entry.get("title", ""), max_length=110)
                link = sanitize_url(entry.get("link", ""))
                if not title or not link:
                    continue

                summary = extract_rss_summary(
                    entry, fallback="硅星人 (Silicon Star) 硅谷与 AI 前沿深度报道。"
                )
                if need_filter and not (
                    "硅星人" in title or "硅星人" in summary or is_ai_related(f"{title} {summary}")
                ):
                    continue

                pub_dt = parse_entry_datetime(entry, fallback_dt=now_bj)
                author = clean_text(entry.get("author", ""), max_length=30) or "硅星人"

                items.append(
                    NewsItem(
                        title=title,
                        summary=summary,
                        link=link,
                        source=source_name,
                        category="深度观察",
                        published_at=pub_dt,
                        badge_bg="#eef2ff",
                        badge_color="#4338ca",
                        cta_text="阅读深度报道",
                        author=author,
                        popularity_label="⭐ Silicon Star 深度",
                        engagement_value=320.0,
                        base_weight=23.0,
                        extra_bonus=5.0 if is_ai_related(title) else 0.0,
                    )
                )

            if items:
                logger.info("抓取成功：%s [%s]，获取 %d 篇内容", source_name, label, len(items))
                return items, f"{source_name}({len(items)})"
        except Exception as exc:
            logger.warning("硅星人 [%s] 抓取异常：%s", label, exc)

    return [], f"{source_name}(失败)"


def fetch_juejin_ai(
    session: requests.Session,
    now_bj: datetime,
) -> tuple[list[NewsItem], str]:
    """抓取稀土掘金「人工智能」三日最热与七日最热讨论文章。"""
    source_name = "掘金 · AI / 独立开发"
    items: list[NewsItem] = []
    seen_ids: set[str] = set()
    url = "https://api.juejin.cn/recommend_api/v1/article/recommend_cate_feed"
    headers = {
        "Content-Type": "application/json",
        "Origin": "https://juejin.cn",
        "Referer": "https://juejin.cn/ai",
    }

    try:
        logger.info("正在抓取数据源：%s ...", source_name)
        for sort_type in (3, 7, 200):
            payload = {
                "id_type": 2,
                "sort_type": sort_type,
                "cate_id": "6809637773935378440",
                "cursor": "0",
                "limit": 25,
            }
            resp = session.post(url, json=payload, headers=headers, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            body = resp.json()
            if body.get("err_no") != 0:
                continue

            for entry in body.get("data") or []:
                article_id = str(entry.get("article_id") or "").strip()
                if not article_id or article_id in seen_ids:
                    continue

                info = entry.get("article_info") or {}
                author_info = entry.get("author_user_info") or {}
                title = clean_text(info.get("title") or "", max_length=110)
                if not title:
                    continue

                seen_ids.add(article_id)
                views = int(info.get("view_count") or 0)
                diggs = int(info.get("digg_count") or 0)
                comments = int(info.get("comment_count") or 0)
                collects = int(info.get("collect_count") or 0)
                author = (author_info.get("user_name") or "").strip()
                pub_dt = parse_timestamp(info.get("ctime"), fallback_dt=now_bj)

                fallback_summary = (
                    f"掘金人工智能社区热议实战分享，已获 {format_count(views)} 次阅读、"
                    f"{diggs} 次点赞与 {comments} 条开发者评论。"
                )
                summary = clean_text(
                    info.get("brief_content") or "", max_length=155, fallback=fallback_summary
                )

                is_bip = is_build_in_public_related(f"{title} {summary}")
                engagement = views * 0.05 + diggs * 6.0 + comments * 18.0 + collects * 4.0

                items.append(
                    NewsItem(
                        title=title,
                        summary=summary,
                        link=f"https://juejin.cn/post/{article_id}",
                        source=source_name,
                        category="Build in Public" if is_bip else "开发热议",
                        published_at=pub_dt,
                        badge_bg="#e6f4ff",
                        badge_color="#0958d9",
                        cta_text="查看热议",
                        author=author,
                        popularity_label=(
                            f"🔥 {format_count(views)}阅读 · {diggs}赞 · {comments}评论"
                        ),
                        engagement_value=engagement,
                        base_weight=21.0,
                        extra_bonus=8.0 if is_bip else 0.0,
                    )
                )

            if len(items) >= 35:
                break

        logger.info("抓取成功：%s，获取 %d 条内容", source_name, len(items))
        return items, f"{source_name}({len(items)})"

    except Exception as exc:
        logger.warning("抓取失败 [%s]（已跳过，不影响其他源）：%s", source_name, exc)
        return [], f"{source_name}(失败)"


def fetch_ithome_ai(
    session: requests.Session,
    now_bj: datetime,
) -> tuple[list[NewsItem], str]:
    """
    抓取 IT之家官方 RSS 并精准筛选 AI 热门讨论内容。
    作为国内高活跃科技社区补充，确保 4 个平台按每平台最多 3 条稳定均摊出 10 条精选。
    """
    source_name = "IT之家 · AI"
    items: list[NewsItem] = []

    try:
        logger.info("正在抓取数据源：%s ...", source_name)
        resp = session.get(ITHOME_RSS_URL, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()

        feed = feedparser.parse(resp.content)
        for entry in feed.entries[:60]:
            title = clean_text(entry.get("title", ""), max_length=110)
            link = sanitize_url(entry.get("link", ""))
            if not title or not link:
                continue

            summary = extract_rss_summary(entry, fallback="IT之家 AI 热门科技动态与评论讨论。")
            if not is_ai_related(f"{title} {summary}"):
                continue

            pub_dt = parse_entry_datetime(entry, fallback_dt=now_bj)

            items.append(
                NewsItem(
                    title=title,
                    summary=summary,
                    link=link,
                    source=source_name,
                    category="科技热议",
                    published_at=pub_dt,
                    badge_bg="#fef2f2",
                    badge_color="#b91c1c",
                    cta_text="查看讨论",
                    author="IT之家",
                    popularity_label="💬 科技社区热议",
                    engagement_value=240.0,
                    base_weight=20.0,
                    extra_bonus=4.0,
                )
            )

        logger.info("抓取成功：%s，筛选出 %d 条 AI 内容", source_name, len(items))
        return items, f"{source_name}({len(items)})"

    except Exception as exc:
        logger.warning("抓取失败 [%s]（已跳过，不影响其他源）：%s", source_name, exc)
        return [], f"{source_name}(失败)"


# =============================================================================
# 6. 第二阶段：按平台独立时间窗保底 + 热词过滤 + 严格轮询均摊（同一平台硬上限 3 条）
# =============================================================================


def apply_per_source_time_window(
    items: list[NewsItem],
    cutoff_dt: datetime,
    min_per_source: int,
) -> list[NewsItem]:
    """
    按平台独立过滤时间窗口（修复全局时间窗口误杀 B站持续发酵爆款视频的问题）：
    - 每个平台优先保留最近 7 天内的内容；
    - 若某平台 7 天内条数不足 min_per_source（例如 3 条），则保留该平台最新几条作为候选，
      确保每个平台都能参与公平轮询均摊。
    """
    grouped: dict[str, list[NewsItem]] = defaultdict(list)
    for item in items:
        grouped[item.source].append(item)

    filtered: list[NewsItem] = []
    for src, src_items in grouped.items():
        recent = [it for it in src_items if it.published_at >= cutoff_dt]
        if len(recent) >= min_per_source:
            filtered.extend(recent)
        else:
            # 优先保留全部 7 天内条目，不足部分按发布时间最新补足到 min_per_source * 2 作为候选
            recent_links = {it.link for it in recent}
            older = sorted(
                [it for it in src_items if it.link not in recent_links],
                key=lambda x: (x.engagement_value, x.published_at.timestamp()),
                reverse=True,
            )
            need = max(min_per_source * 2, 6) - len(recent)
            filtered.extend(recent + older[: max(0, need)])
            logger.info(
                "平台 [%s] 近 7 天仅 %d 条，已保留高热候补 %d 条以保障跨平台均摊",
                src,
                len(recent),
                min(len(older), max(0, need)),
            )

    return filtered


def select_balanced_items(
    candidates: list[NewsItem],
    max_total_items: int,
    max_per_source: int,
) -> list[NewsItem]:
    """
    严格轮询均摊算法（Round-Robin）+ 同一平台硬性上限（默认最多 3 条）：
    1. 每个平台内部按「命中本周热词优先 -> 综合得分降序」排序
    2. 按第 1 轮、第 2 轮、第 3 轮依次从每个平台各取 1 条，直到达到 max_total_items（10 条）
    3. 严格执行硬性约束：任何单个平台入选条数绝对不超过 max_per_source（3 条）！
    """
    grouped: dict[str, list[NewsItem]] = defaultdict(list)
    for item in candidates:
        grouped[item.source].append(item)

    source_queues: dict[str, list[NewsItem]] = {}
    for src, src_items in grouped.items():
        source_queues[src] = sorted(
            src_items,
            key=lambda x: (bool(x.matched_topics), x.heat_score, x.published_at.timestamp()),
            reverse=True,
        )

    all_sources = sorted(
        source_queues.keys(),
        key=lambda s: source_queues[s][0].heat_score if source_queues[s] else -1.0,
        reverse=True,
    )

    selected: list[NewsItem] = []
    picked_per_source: dict[str, int] = defaultdict(int)
    picked_links: set[str] = set()

    # 严格按轮询从各平台均匀取第 1、2、3 条，永不突破 max_per_source 硬上限
    for round_idx in range(max_per_source):
        if len(selected) >= max_total_items:
            break

        # 每轮按该平台当前候选的综合得分排序，保证高热平台优先拿到第 3 条名额（如 3+3+2+2=10）
        round_sources = sorted(
            all_sources,
            key=lambda s: (
                (bool(source_queues[s][round_idx].matched_topics), source_queues[s][round_idx].heat_score)
                if round_idx < len(source_queues[s])
                else (False, -1.0)
            ),
            reverse=True,
        )

        for src in round_sources:
            if len(selected) >= max_total_items:
                break
            if picked_per_source[src] >= max_per_source:
                continue
            for candidate in source_queues[src]:
                if candidate.link in picked_links:
                    continue
                selected.append(candidate)
                picked_links.add(candidate.link)
                picked_per_source[src] += 1
                break

    # 最终按综合得分降序展示，且所有平台均严格满足 <= max_per_source
    selected.sort(key=lambda x: (x.heat_score, x.published_at.timestamp()), reverse=True)

    dist_log = ", ".join(f"{src}: {cnt}条" for src, cnt in picked_per_source.items())
    logger.info("严格均摊结果（上限 %d条/平台，共 %d 条）：%s", max_per_source, len(selected), dist_log)
    return selected


# B站简介广告/水话过滤正则（清理加群、商务合作、求三连等无信息量句子）
BILI_NOISE_LINE_PATTERN = re.compile(
    r"(商务合作|合作联系|加群|交流群|粉丝群|微信号|微信[:：]|vx[:：]|wx[:：]|qq群|"
    r"一键三连|求三连|点赞投币|关注公众号|置顶评论|评论区领取|资料领取|源码获取|"
    r"公众号回复|点击下方链接|相关链接|参考链接|https?://)",
    re.IGNORECASE,
)

# 章节时间轴匹配（兼容换行分隔或同行连续出现的 00:05 xxx 01:28 xxx）
BILI_TIMESTAMP_PATTERN = re.compile(r"(?<!\d)(\d{1,2}:\d{2}(?::\d{2})?)\s*")


def format_duration(seconds: int | float) -> str:
    """将视频秒数格式化为 MM:SS 或 HH:MM:SS。"""
    sec = max(0, int(seconds or 0))
    if sec <= 0:
        return ""
    mins, s = divmod(sec, 60)
    hours, m = divmod(mins, 60)
    if hours > 0:
        return f"{hours}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def format_duration_value(raw_duration: Any) -> str:
    """兼容 B站热榜的秒数(int)与搜索接口的 'MM:SS'(str) 格式。"""
    if isinstance(raw_duration, (int, float)):
        return format_duration(raw_duration)
    text = str(raw_duration or "").strip()
    if not text:
        return ""
    if ":" in text:
        parts = [p.strip() for p in text.split(":")]
        if all(p.isdigit() for p in parts):
            return ":".join(p.zfill(2) if i > 0 or len(parts) == 2 else p for i, p in enumerate(parts))
    if text.isdigit():
        return format_duration(int(text))
    return ""


def ensure_bilibili_cookies(session: requests.Session, headers: dict[str, str]) -> None:
    """确保会话带有 B站 buvid3/buvid4 Cookie，降低云端 IP 请求 view 接口触发 412 的概率。"""
    if session.cookies.get("buvid3"):
        return
    try:
        resp = session.get(
            "https://api.bilibili.com/x/frontend/finger/spi",
            headers=headers,
            timeout=(4, 6),
        )
        if resp.ok and resp.json().get("code") == 0:
            data = resp.json().get("data") or {}
            if data.get("b_3"):
                session.cookies.set("buvid3", str(data["b_3"]), domain=".bilibili.com")
            if data.get("b_4"):
                session.cookies.set("buvid4", str(data["b_4"]), domain=".bilibili.com")
            return
    except Exception:
        pass
    try:
        session.get("https://www.bilibili.com/", headers=headers, timeout=(4, 8))
    except Exception:
        pass


def extract_bili_chapters(raw_desc: str) -> tuple[list[str], str]:
    """
    从 B站视频简介中识别时间轴章节（如 00:05 xxx 01:28 xxx），
    返回：(提取出的章节要点列表, 剔除时间轴后的纯简介文本)。
    """
    if not raw_desc:
        return [], ""

    matches = list(BILI_TIMESTAMP_PATTERN.finditer(raw_desc))
    if len(matches) < 2:
        return [], raw_desc

    chapters: list[str] = []
    prefix_text = raw_desc[: matches[0].start()].strip()

    for idx, m in enumerate(matches):
        ts = m.group(1)
        seg_start = m.end()
        seg_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw_desc)
        # 仅保留当前时间点之后的第一行（避免把时间轴后的长广告也吞进最后一条章节）
        seg_raw = raw_desc[seg_start:seg_end].splitlines()[0] if raw_desc[seg_start:seg_end].strip() else ""
        seg_clean = clean_text(seg_raw, max_length=58)
        seg_clean = re.sub(r"^[\s\-—:：·•|｜]+", "", seg_clean).strip()
        if not seg_clean or BILI_NOISE_LINE_PATTERN.search(seg_clean):
            continue
        # 跳过纯“开场/总览/结尾”等过渡章节（如果有足够多干货章节）
        if ts in ("00:00", "0:00") and any(w in seg_clean for w in ("开场", "导语", "总览", "前言", "片头")):
            continue
        chapters.append(f"{ts} {seg_clean}")

    return chapters[:4], prefix_text


def summarize_bilibili_video(
    item: NewsItem,
    full_desc: str,
    tags: list[str],
    page_titles: list[str],
    ai_summary: str,
    ai_outline: list[str],
    top_comment: str,
    tname: str,
) -> tuple[str, list[str]]:
    """
    将 B站视频的简介、时间轴章节、官方 AI 总结、分P目录、标签与高赞热评提炼为：
    1. video_brief：干净精炼的视频简介（去重标题、去广告水话）
    2. video_highlights：2~4 条结构化内容要点总结
    """
    # 1. 先抽离时间轴章节
    chapters, prose_desc = extract_bili_chapters(full_desc)

    # 2. 清洗纯文本简介（去前缀、去广告行、去与标题几乎重复的开头）
    cleaned_lines: list[str] = []
    norm_title = re.sub(r"\W+", "", item.title.lower())
    for raw_line in prose_desc.splitlines():
        line = re.sub(r"^(?:视频简介|简介|内容简介)\s*[:：]\s*", "", raw_line.strip())
        line = clean_text(line, max_length=220)
        if not line or len(line) < 6 or BILI_NOISE_LINE_PATTERN.search(line):
            continue
        # 去掉和标题几乎完全重复的首行
        norm_line = re.sub(r"\W+", "", line.lower())
        if norm_title and norm_line and (norm_line in norm_title or norm_title in norm_line):
            if len(norm_line) <= len(norm_title) + 12:
                continue
        cleaned_lines.append(line)

    # 将有效简介按句切分，提炼干净的简介与要点
    prose_sentences: list[str] = []
    for line in cleaned_lines:
        for sent in re.split(r"[。！？!?；;\n]+", line):
            s = sent.strip(" ，,、:：-—")
            if len(s) >= 8 and not BILI_NOISE_LINE_PATTERN.search(s):
                prose_sentences.append(s)

    # 构造「视频简介」
    if ai_summary and len(ai_summary) >= 15:
        video_brief = clean_text(ai_summary, max_length=120)
    elif prose_sentences:
        # 若有多句正文，第一句作为简介，其余留给「内容总结」做分点提炼
        brief_src = prose_sentences[0] if len(prose_sentences) >= 2 else "；".join(prose_sentences)
        video_brief = clean_text(brief_src, max_length=120)
    else:
        tag_str = "、".join(tags[:4]) if tags else item.category
        dur_part = f"（时长 {item.duration_text}）" if item.duration_text else ""
        video_brief = (
            f"UP主「{item.author.replace('UP主: ', '') or '科技创作者'}」围绕 {tag_str} 制作的"
            f"{tname or '科技'}视频{dur_part}，聚焦标题所述核心实测与解析。"
        )

    # 构造「内容总结」要点（最多 4 条，按信息密度优先级填充）
    highlights: list[str] = []

    def add_point(text: str) -> None:
        cleaned = clean_text(text, max_length=72)
        if not cleaned or len(cleaned) < 6:
            return
        # 避免与简介或已有要点高度重复
        norm_c = re.sub(r"\W+", "", cleaned.lower())
        if norm_c and norm_c in re.sub(r"\W+", "", video_brief.lower()):
            return
        if any(norm_c in re.sub(r"\W+", "", h.lower()) for h in highlights):
            return
        highlights.append(cleaned)

    # 优先级 1：B站官方 AI 摘要大纲
    for pt in ai_outline[:4]:
        add_point(pt)

    # 优先级 2：简介中的时间轴章节（非常适合技术长视频与日报类视频）
    if len(highlights) < 4:
        for ch in chapters:
            add_point(ch)
            if len(highlights) >= 4:
                break

    # 优先级 3：多P分集目录（常见于实操教程）
    if len(highlights) < 3 and len(page_titles) > 1:
        for idx, pt in enumerate(page_titles[:4], start=1):
            add_point(f"P{idx} {pt}")
            if len(highlights) >= 4:
                break

    # 优先级 4：简介剩余核心句子
    if len(highlights) < 3 and len(prose_sentences) > 1:
        for sent in prose_sentences[1:]:
            add_point(sent)
            if len(highlights) >= 3:
                break

    # 优先级 5：若简介极简，从标题中的分点短语拆解核心看点
    if len(highlights) < 2:
        title_clean = re.sub(r"[🚀🔥⚡💥🎯]+", "", item.title)
        for seg in re.split(r"[！!？?｜|：:，,、]+", title_clean):
            s = seg.strip()
            if len(s) >= 7:
                add_point(s)
            if len(highlights) >= 3:
                break

    # 补充 1 条高赞热评焦点或关键词标签（增强社区讨论视角）
    if len(highlights) < 4 and top_comment and len(top_comment) >= 10:
        add_point(f"热评焦点：{clean_text(top_comment, max_length=58)}")
    elif len(highlights) < 2 and tags:
        add_point(f"核心涉及：{' / '.join(tags[:5])}")

    return video_brief, highlights[:4]


def enrich_bilibili_selected_items(
    session: requests.Session,
    selected: list[NewsItem],
) -> None:
    """
    仅对最终入选的 2~3 条 B站视频拉取完整详情（简介、时长、分P、标签、热评与可选官方 AI 总结），
    生成结构化的「视频简介 + 内容要点总结」展示在标题下方。
    """
    bili_items = [it for it in selected if it.bvid]
    if not bili_items:
        return

    bili_headers = {
        "Referer": "https://www.bilibili.com/",
        "Origin": "https://www.bilibili.com",
    }
    ensure_bilibili_cookies(session, bili_headers)

    for item in bili_items:
        full_desc = item.summary
        tags: list[str] = []
        page_titles: list[str] = []
        ai_summary = ""
        ai_outline: list[str] = []
        top_comment = ""
        tname = ""
        aid = 0
        cid = 0
        up_mid = 0

        # 1. 拉取完整视频详情（补全搜索接口里缺失的完整简介与时长）
        try:
            resp = session.get(
                "https://api.bilibili.com/x/web-interface/view",
                params={"bvid": item.bvid},
                headers=bili_headers,
                timeout=(4, 8),
            )
            resp.raise_for_status()
            payload = resp.json()
            if payload.get("code") == 0:
                data = payload.get("data") or {}
                if data.get("desc"):
                    full_desc = str(data.get("desc"))
                if data.get("duration"):
                    item.duration_text = format_duration(data.get("duration") or 0)
                tname = (data.get("tname") or "").strip()
                aid = int(data.get("aid") or 0)
                cid = int(data.get("cid") or 0)
                up_mid = int((data.get("owner") or {}).get("mid") or 0)
                pages = data.get("pages") or []
                if len(pages) > 1:
                    page_titles = [
                        clean_text(p.get("part") or "", max_length=45)
                        for p in pages[:6]
                        if (p.get("part") or "").strip()
                    ]
        except Exception as exc:
            logger.info("B站视频详情拉取跳过 [%s]：%s", item.bvid, exc)

        # 2. 拉取视频核心标签
        try:
            resp = session.get(
                "https://api.bilibili.com/x/tag/archive/tags",
                params={"bvid": item.bvid},
                headers=bili_headers,
                timeout=(4, 6),
            )
            if resp.ok and resp.json().get("code") == 0:
                tags = [
                    str(t.get("tag_name") or "").strip()
                    for t in (resp.json().get("data") or [])
                    if (t.get("tag_name") or "").strip()
                ][:6]
        except Exception:
            pass

        # 3. 静默尝试 B站官方 AI 视频总结（若需鉴权或不可用则自动降级为本地提炼）
        if cid and up_mid:
            try:
                resp = session.get(
                    "https://api.bilibili.com/x/web-interface/view/conclusion/get",
                    params={"bvid": item.bvid, "cid": cid, "up_mid": up_mid},
                    headers=bili_headers,
                    timeout=(4, 6),
                )
                if resp.ok:
                    c_payload = resp.json()
                    if c_payload.get("code") == 0:
                        model_res = (c_payload.get("data") or {}).get("model_result") or {}
                        ai_summary = (model_res.get("summary") or "").strip()
                        for sec in (model_res.get("outline") or [])[:4]:
                            sec_title = (sec.get("title") or "").strip()
                            if sec_title:
                                ai_outline.append(sec_title)
            except Exception:
                pass

        # 4. 拉取 1 条高赞观众热评，用于无简介视频补充观众焦点
        if aid:
            try:
                resp = session.get(
                    "https://api.bilibili.com/x/v2/reply",
                    params={"type": 1, "oid": aid, "sort": 2, "ps": 3},
                    headers=bili_headers,
                    timeout=(4, 6),
                )
                if resp.ok and resp.json().get("code") == 0:
                    replies = (resp.json().get("data") or {}).get("replies") or []
                    for r in replies:
                        msg = clean_text(((r.get("content") or {}).get("message") or ""), max_length=90)
                        if len(msg) >= 12 and not BILI_NOISE_LINE_PATTERN.search(msg):
                            top_comment = msg
                            break
            except Exception:
                pass

        # 5. 生成最终结构化「视频简介 + 内容总结」
        video_brief, video_highlights = summarize_bilibili_video(
            item=item,
            full_desc=full_desc,
            tags=tags,
            page_titles=page_titles,
            ai_summary=ai_summary,
            ai_outline=ai_outline,
            top_comment=top_comment,
            tname=tname,
        )
        item.video_brief = video_brief
        item.video_highlights = video_highlights
        logger.info(
            "已完成 B站视频内容总结 [%s]：时长=%s，要点=%d条",
            item.bvid,
            item.duration_text or "未知",
            len(video_highlights),
        )


# =============================================================================
# 6.5 跨天历史去重模块（近 7 天已推送记录持久化，避免连续几天重复推送）
# =============================================================================


def normalize_url_key(url: str) -> str:
    """标准化 URL 作为去重主键（保留微信文章等依赖 query 参数的唯一标识）。"""
    return (url or "").strip().rstrip("/").lower()


def normalize_title_key(title: str) -> str:
    """提取标题纯字符指纹，避免同一内容换链接重复推送。"""
    return re.sub(r"\W+", "", (title or "").lower())


def load_sent_history(
    history_path: Path,
    now_bj: datetime,
    retention_days: int,
) -> list[dict[str, Any]]:
    """
    读取 sent_history.json 并自动剔除超过 retention_days（默认 7 天）的过期记录。
    文件不存在或损坏时安全返回空列表，不影响主流程。
    """
    if not history_path.exists():
        return []

    try:
        raw = json.loads(history_path.read_text(encoding="utf-8"))
        records = raw.get("items") if isinstance(raw, dict) else []
        if not isinstance(records, list):
            return []
    except Exception as exc:
        logger.warning("读取历史去重文件失败（将按空历史处理）：%s", exc)
        return []

    cutoff_dt = now_bj - timedelta(days=max(1, retention_days))
    valid_records: list[dict[str, Any]] = []
    for rec in records:
        if not isinstance(rec, dict):
            continue
        sent_at_str = str(rec.get("sent_at") or "").strip()
        try:
            sent_dt = datetime.fromisoformat(sent_at_str.replace("Z", "+00:00"))
            if sent_dt.tzinfo is None:
                sent_dt = sent_dt.replace(tzinfo=BEIJING_TZ)
            sent_dt = sent_dt.astimezone(BEIJING_TZ)
        except ValueError:
            continue
        if sent_dt >= cutoff_dt:
            valid_records.append(rec)

    pruned = len(records) - len(valid_records)
    logger.info(
        "加载近 %d 天历史推送记录：%d 条有效%s",
        retention_days,
        len(valid_records),
        f"（自动清理过期 {pruned} 条）" if pruned > 0 else "",
    )
    return valid_records


def filter_already_sent_items(
    items: list[NewsItem],
    history_records: list[dict[str, Any]],
) -> tuple[list[NewsItem], int]:
    """根据近 7 天历史记录过滤已推送过的链接、B站 BV 号与标题指纹。"""
    if not history_records:
        return items, 0

    sent_urls = {normalize_url_key(r.get("url", "")) for r in history_records if r.get("url")}
    sent_bvids = {str(r.get("bvid", "")).strip().lower() for r in history_records if r.get("bvid")}
    sent_titles = {
        str(r.get("title_key", "")).strip() for r in history_records if r.get("title_key")
    }

    unseen: list[NewsItem] = []
    skipped = 0
    for item in items:
        url_key = normalize_url_key(item.link)
        title_key = normalize_title_key(item.title)
        bvid_key = item.bvid.strip().lower()

        if (
            (url_key and url_key in sent_urls)
            or (bvid_key and bvid_key in sent_bvids)
            or (title_key and title_key in sent_titles)
        ):
            skipped += 1
            continue
        unseen.append(item)

    return unseen, skipped


def save_sent_history(
    history_path: Path,
    existing_records: list[dict[str, Any]],
    new_items: list[NewsItem],
    now_bj: datetime,
    retention_days: int,
) -> None:
    """将本次成功推送的条目追加写入 sent_history.json，仅保留近 retention_days 天记录。"""
    cutoff_dt = now_bj - timedelta(days=max(1, retention_days))
    merged: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    # 先保留未过期的旧记录
    for rec in existing_records:
        try:
            sent_dt = datetime.fromisoformat(str(rec.get("sent_at") or "").replace("Z", "+00:00"))
            if sent_dt.tzinfo is None:
                sent_dt = sent_dt.replace(tzinfo=BEIJING_TZ)
            if sent_dt.astimezone(BEIJING_TZ) < cutoff_dt:
                continue
        except ValueError:
            continue
        uk = normalize_url_key(rec.get("url", ""))
        if uk:
            seen_urls.add(uk)
        merged.append(rec)

    # 追加今日新推送的条目
    now_iso = now_bj.isoformat(timespec="seconds")
    for item in new_items:
        uk = normalize_url_key(item.link)
        if uk in seen_urls:
            continue
        seen_urls.add(uk)
        merged.append(
            {
                "url": item.link,
                "bvid": item.bvid,
                "title_key": normalize_title_key(item.title),
                "title": item.title,
                "source": item.source,
                "sent_at": now_iso,
            }
        )

    payload = {
        "retention_days": retention_days,
        "updated_at": now_iso,
        "items": merged,
    }
    history_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    logger.info(
        "已更新历史去重文件 %s：新增 %d 条，当前保留近 %d 天共 %d 条记录",
        history_path.name,
        len(new_items),
        retention_days,
        len(merged),
    )


def collect_and_rank_news(
    lookback_hours: int,
    max_total_items: int,
    max_per_source: int,
    history_records: list[dict[str, Any]],
) -> tuple[list[NewsItem], list[WeeklyTopic], list[str]]:
    """完整两阶段流程：抓取近一周内容池 -> 提取本周热词 -> 过滤 7 天已推送历史 -> 热词打分 -> 平台严格均摊。"""
    now_bj = datetime.now(BEIJING_TZ)
    cutoff_dt = now_bj - timedelta(hours=lookback_hours)

    all_items: list[NewsItem] = []
    source_statuses: list[str] = []

    with create_http_session() as session:
        for fetcher in (
            fetch_bilibili_ai_tech,
            fetch_silicon_star,
            fetch_juejin_ai,
            fetch_ithome_ai,
        ):
            fetched_items, status_label = fetcher(session, now_bj)
            all_items.extend(fetched_items)
            source_statuses.append(status_label)

        # 1. 本次批次内 URL 与标题去重
        seen_urls: set[str] = set()
        seen_titles: set[str] = set()
        deduped: list[NewsItem] = []
        for item in all_items:
            norm_url = normalize_url_key(item.link)
            norm_title = normalize_title_key(item.title)
            if norm_url in seen_urls or (norm_title and norm_title in seen_titles):
                continue
            seen_urls.add(norm_url)
            if norm_title:
                seen_titles.add(norm_title)
            deduped.append(item)

        # 2. 第一阶段：使用全量近一周语料自动提取高讨论度 AI 关键词（不因历史去重丢失热点信号）
        weekly_topics = discover_weekly_hot_keywords(
            deduped, now_bj=now_bj, lookback_hours=lookback_hours
        )

        # 3. 跨天历史去重：过滤掉最近 7 天已经推送过的文章与视频，保证每天内容不重样
        unseen_items, skipped_history_count = filter_already_sent_items(deduped, history_records)
        if skipped_history_count > 0:
            logger.info(
                "跨天历史去重：已跳过近 7 天推过的 %d 条内容，剩余 %d 条全新内容参与今日精选",
                skipped_history_count,
                len(unseen_items),
            )

        # 4. 按平台独立应用 7 天时间窗口（避免某平台爆款视频因超过 7 天被全局一刀切清零）
        candidates = apply_per_source_time_window(
            unseen_items, cutoff_dt=cutoff_dt, min_per_source=max_per_source
        )

        # 5. 第二阶段：根据本周热门关键词精准匹配与打分
        for item in candidates:
            score_item_with_topics(item, now_bj, lookback_hours, weekly_topics)

        hot_matched_count = sum(1 for it in candidates if it.matched_topics)
        logger.info(
            "热词精准匹配统计：全新候选池 %d 条中，有 %d 条命中了本周热门关键词",
            len(candidates),
            hot_matched_count,
        )

        # 6. 严格跨平台轮询均摊（每平台硬上限 3 条，总计 10 条）
        selected = select_balanced_items(
            candidates,
            max_total_items=max_total_items,
            max_per_source=max_per_source,
        )

        # 7. 复用同一 HTTP Session（携带 B站 Cookie）为入选 B站视频补充完整简介与要点总结
        enrich_bilibili_selected_items(session, selected)

    return selected, weekly_topics, source_statuses


# =============================================================================
# 7. 自适应 HTML 邮件渲染模块（带「本周 AI 热词榜」+ 卡片话题标签）
# =============================================================================


def format_relative_time(dt: datetime, now_bj: datetime) -> str:
    """格式化为直观的相对时间或北京时间。"""
    diff = now_bj - dt
    total_seconds = diff.total_seconds()
    if total_seconds < 0:
        return "刚刚"
    hours = int(total_seconds // 3600)
    if hours < 1:
        minutes = max(1, int(total_seconds // 60))
        return f"{minutes} 分钟前"
    if hours < 24:
        return f"{hours} 小时前"
    days = hours // 24
    if days <= 7:
        return f"{days} 天前"
    return dt.strftime("%m-%d %H:%M")


def build_html_email(
    items: list[NewsItem],
    weekly_topics: list[WeeklyTopic],
    source_statuses: list[str],
    now_bj: datetime,
) -> str:
    """生成响应式、支持手机与电脑端阅读的国内 AI 精选 HTML 邮件（含本周热词区）。"""
    date_str = now_bj.strftime("%Y年%m月%d日")
    weekday_map = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    weekday_str = weekday_map[now_bj.weekday()]

    platform_counts = Counter(item.source for item in items)
    platform_summary_text = " · ".join(f"{src} {cnt}条" for src, cnt in platform_counts.items())

    topic_pills_html = ""
    if weekly_topics:
        pills = []
        for idx, topic in enumerate(weekly_topics[:10]):
            bg = "#fef3c7" if idx < 3 else "#ede9fe"
            fg = "#b45309" if idx < 3 else "#5b21b6"
            icon = "🔥 " if idx < 3 else "#"
            pills.append(
                f'<span style="display: inline-block; margin: 3px 6px 3px 0; padding: 3px 10px; '
                f'border-radius: 999px; background-color: {bg}; color: {fg}; '
                f'font-size: 12px; font-weight: 600;">{icon}{html.escape(topic.name)}</span>'
            )
        topic_pills_html = f"""
          <tr>
            <td style="padding: 16px 20px 6px 20px;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
                     style="background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px;">
                <tr>
                  <td style="padding: 14px 16px;">
                    <div style="font-size: 12px; font-weight: 700; color: #334155; margin-bottom: 8px;">
                      📈 近一周 AI 热门讨论关键词（已按以下热词精准过滤）：
                    </div>
                    <div style="line-height: 1.8;">{''.join(pills)}</div>
                  </td>
                </tr>
              </table>
            </td>
          </tr>
        """

    cards_html_parts: list[str] = []
    if not items:
        cards_html_parts.append(
            """
            <tr>
              <td style="padding: 28px 24px; text-align: center; color: #64748b; font-size: 15px;">
                今日未能抓取到可用内容，可能是网络临时波动所致，请查看运行日志。
              </td>
            </tr>
            """
        )
    else:
        for idx, item in enumerate(items, start=1):
            safe_title = html.escape(item.title)
            safe_summary = html.escape(item.summary)
            safe_link = html.escape(item.link, quote=True)
            safe_source = html.escape(item.source)
            safe_category = html.escape(item.category)
            safe_pop = html.escape(item.popularity_label)
            safe_cta = html.escape(item.cta_text)
            time_str = html.escape(format_relative_time(item.published_at, now_bj))
            author_html = (
                f'<span style="color: #64748b; margin-right: 8px;">👤 {html.escape(item.author)}</span>'
                if item.author
                else ""
            )

            matched_tags_html = ""
            if item.matched_topics:
                tag_spans = [
                    f'<span style="display: inline-block; margin-right: 6px; padding: 1px 7px; '
                    f'border-radius: 4px; background-color: #fef3c7; color: #b45309; '
                    f'font-size: 11px; font-weight: 600;">#{html.escape(t)}</span>'
                    for t in item.matched_topics
                ]
                matched_tags_html = f'<div style="margin: 0 0 10px 0;">{"".join(tag_spans)}</div>'

            duration_html = (
                f'<span style="color: #64748b; margin-right: 8px;">⏱️ {html.escape(item.duration_text)}</span>'
                if item.duration_text
                else ""
            )

            # B站视频展示结构化「视频简介 + 内容总结」框；普通文章展示常规摘要段落
            if item.video_brief or item.video_highlights:
                brief_block = (
                    f'<div style="color: #334155; margin-bottom: 6px;">'
                    f'<strong style="color: #0f172a;">📝 视频简介：</strong>{html.escape(item.video_brief)}'
                    f"</div>"
                    if item.video_brief
                    else ""
                )
                highlights_block = ""
                if item.video_highlights:
                    bullet_rows = "".join(
                        f'<div style="margin-top: 3px; padding-left: 2px;">• {html.escape(pt)}</div>'
                        for pt in item.video_highlights
                    )
                    highlights_block = (
                        f'<div style="color: #475569;">'
                        f'<strong style="color: #0f172a;">💡 内容总结：</strong>'
                        f"{bullet_rows}"
                        f"</div>"
                    )
                summary_block_html = (
                    f'<div style="margin: 0 0 14px 0; padding: 11px 14px; background-color: #f8fafc; '
                    f'border-left: 3px solid #ec4899; border-radius: 6px; font-size: 13.5px; '
                    f'line-height: 1.65;">'
                    f"{brief_block}{highlights_block}"
                    f"</div>"
                )
            else:
                summary_block_html = (
                    f'<p style="margin: 0 0 14px 0; color: #475569; font-size: 14px; '
                    f'line-height: 1.65;">{safe_summary}</p>'
                )

            cards_html_parts.append(
                f"""
                <tr>
                  <td class="card-wrapper" style="padding: 0 20px 14px 20px;">
                    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
                           style="background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px;">
                      <tr>
                        <td class="card-inner" style="padding: 18px 20px;">
                          <!-- 元信息栏：排名 + 平台标签 + 精准标签 + 热度 -->
                          <div style="margin-bottom: 8px; font-size: 12px; line-height: 1.7;">
                            <span style="display: inline-block; padding: 2px 9px; border-radius: 999px;
                                         background-color: {item.badge_bg}; color: {item.badge_color};
                                         font-weight: 600; margin-right: 6px;">
                              #{idx:02d} · {safe_source}
                            </span>
                            <span style="display: inline-block; padding: 2px 7px; border-radius: 999px;
                                         background-color: #f1f5f9; color: #475569; margin-right: 6px;">
                              {safe_category}
                            </span>
                            <span style="color: #ea580c; font-weight: 600;">{safe_pop}</span>
                          </div>

                          <!-- 标题 -->
                          <div style="margin: 0 0 8px 0;">
                            <a href="{safe_link}" target="_blank" rel="noopener noreferrer"
                               class="news-title"
                               style="color: #0f172a; font-size: 17px; font-weight: 700;
                                      line-height: 1.45; text-decoration: none;">
                              {safe_title}
                            </a>
                          </div>

                          <!-- 命中的本周热点关键词 -->
                          {matched_tags_html}

                          <!-- 摘要 / B站视频简介与内容总结 -->
                          {summary_block_html}

                          <!-- 底部操作栏：作者/时长/时间 + 跳转按钮 -->
                          <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
                            <tr>
                              <td style="font-size: 12px; color: #94a3b8; vertical-align: middle;">
                                {author_html}{duration_html}<span>🕒 {time_str}</span>
                              </td>
                              <td align="right" style="vertical-align: middle;">
                                <a href="{safe_link}" target="_blank" rel="noopener noreferrer"
                                   style="display: inline-block; padding: 6px 14px; border-radius: 6px;
                                          background-color: #eff6ff; color: #1d4ed8; font-size: 13px;
                                          font-weight: 600; text-decoration: none; white-space: nowrap;">
                                  {safe_cta} &rarr;
                                </a>
                              </td>
                            </tr>
                          </table>
                        </td>
                      </tr>
                    </table>
                  </td>
                </tr>
                """
            )

    cards_html = "\n".join(cards_html_parts)
    status_summary = html.escape("  |  ".join(source_statuses))
    safe_platform_summary = html.escape(platform_summary_text)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>国内 AI 热门精选（{len(items)}条） - {date_str}</title>
  <style type="text/css">
    @media only screen and (max-width: 600px) {{
      .outer-padding {{ padding: 10px 6px !important; }}
      .header-box {{ padding: 24px 18px !important; }}
      .header-title {{ font-size: 21px !important; }}
      .card-wrapper {{ padding: 0 10px 12px 10px !important; }}
      .card-inner {{ padding: 15px 14px !important; }}
      .news-title {{ font-size: 16px !important; }}
    }}
  </style>
</head>
<body style="margin: 0; padding: 0; background-color: #f1f5f9;
             font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC',
                          'Hiragino Sans GB', 'Microsoft YaHei', sans-serif;
             -webkit-text-size-adjust: 100%; -ms-text-size-adjust: 100%;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
         style="background-color: #f1f5f9;">
    <tr>
      <td align="center" class="outer-padding" style="padding: 24px 12px;">
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"
               style="max-width: 640px; width: 100%; background-color: #f8fafc;
                      border-radius: 16px; overflow: hidden;
                      box-shadow: 0 4px 20px rgba(15, 23, 42, 0.08);">

          <!-- 顶部渐变 Banner -->
          <tr>
            <td class="header-box"
                style="padding: 32px 28px;
                       background: linear-gradient(135deg, #111827 0%, #312e81 55%, #be185d 100%);
                       background-color: #312e81; color: #ffffff;">
              <div style="font-size: 12px; letter-spacing: 1.2px; text-transform: uppercase;
                          color: #fbcfe8; font-weight: 600; margin-bottom: 8px;">
                AI WEEKLY HOT TOPICS &middot; 北京时间 09:00 定时送达
              </div>
              <h1 class="header-title"
                  style="margin: 0 0 10px 0; font-size: 24px; font-weight: 800;
                         line-height: 1.3; color: #ffffff;">
                🚀 国内 AI 热门精选（{len(items)}条）
              </h1>
              <div style="font-size: 14px; color: #e2e8f0; line-height: 1.6;">
                {date_str}（{weekday_str}）&nbsp;|&nbsp;
                来源均摊：{safe_platform_summary}
              </div>
            </td>
          </tr>

          <!-- 近一周热词榜 -->
          {topic_pills_html}

          <!-- 导语 -->
          <tr>
            <td style="padding: 12px 20px 10px 20px; font-size: 13px; color: #64748b;">
              同一平台严格最多 3 条均衡呈现，覆盖 B站 AI 科技、硅星人、掘金与 IT之家 AI 热议：
            </td>
          </tr>

          <!-- 卡片列表 -->
          {cards_html}

          <!-- 页脚 -->
          <tr>
            <td style="padding: 16px 24px 26px 24px; text-align: center;
                       border-top: 1px solid #e2e8f0; color: #94a3b8; font-size: 12px;
                       line-height: 1.7;">
              <div>本次各来源抓取池：{status_summary}</div>
              <div style="margin-top: 6px;">
                由 GitHub Actions + Python 自动化驱动 &middot; 本邮件为系统自动发送，请勿直接回复
              </div>
            </td>
          </tr>

        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""


# =============================================================================
# 8. 邮件发送模块（基于标准库 smtplib + MIME，原样发送 text/html，绝不破坏排版）
# =============================================================================


def build_mime_message(
    sender_email: str,
    receivers: list[str],
    subject: str,
    html_content: str,
) -> MIMEMultipart:
    """构造标准 multipart/alternative MIME 邮件，确保各大邮箱客户端按 HTML 正常渲染。"""
    msg = MIMEMultipart("alternative")
    msg["From"] = formataddr((str(Header("AI 每日精选", "utf-8")), sender_email))
    msg["To"] = ", ".join(receivers)
    msg["Subject"] = str(Header(subject, "utf-8"))
    msg["Date"] = formatdate(localtime=True)

    # 纯文本兜底（仅当极少数终端禁用 HTML 时显示）
    plain_fallback = f"{subject}\n\n请使用支持 HTML 的邮箱客户端查看完整排版内容。"
    msg.attach(MIMEText(plain_fallback, "plain", "utf-8"))
    # 核心 HTML 正文：严格使用 text/html; charset=utf-8，原样发送不改写任何标签与 CSS
    msg.attach(MIMEText(html_content, "html", "utf-8"))
    return msg


def send_email(subject: str, html_content: str) -> None:
    """读取环境变量并通过 SSL/STARTTLS SMTP 发送标准 HTML 邮件（默认适配 QQ 邮箱）。"""
    sender_email = (os.getenv("SENDER_EMAIL") or "").strip()
    sender_auth_code = (os.getenv("SENDER_AUTH_CODE") or "").strip()
    receiver_raw = (os.getenv("RECEIVER_EMAIL") or "").strip()
    smtp_host = (os.getenv("SMTP_HOST") or "smtp.qq.com").strip()
    smtp_port = int((os.getenv("SMTP_PORT") or "465").strip())

    missing = [
        name
        for name, val in (
            ("SENDER_EMAIL", sender_email),
            ("SENDER_AUTH_CODE", sender_auth_code),
            ("RECEIVER_EMAIL", receiver_raw),
        )
        if not val
    ]
    if missing:
        raise RuntimeError(
            f"缺少必要的邮箱环境变量：{', '.join(missing)}。"
            "请检查本地 .env 文件或 GitHub Repository Secrets 配置。"
        )

    receivers = [addr.strip() for addr in receiver_raw.split(",") if addr.strip()]
    use_ssl = smtp_port == 465
    msg = build_mime_message(sender_email, receivers, subject, html_content)

    logger.info(
        "正在连接 SMTP 服务器 %s:%d（SSL=%s），准备发送给 %d 个收件人 ...",
        smtp_host,
        smtp_port,
        use_ssl,
        len(receivers),
    )

    if use_ssl:
        with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=20) as server:
            server.login(sender_email, sender_auth_code)
            server.sendmail(sender_email, receivers, msg.as_string())
    else:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(sender_email, sender_auth_code)
            server.sendmail(sender_email, receivers, msg.as_string())

    logger.info("邮件发送成功！主题：%s", subject)


# =============================================================================
# 9. 主流程入口
# =============================================================================


def parse_args() -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(description="国内 AI 每日精选（10条 · 严格均摊 + 7天去重版）")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="仅抓取数据并生成本地 preview.html，不实际发送邮件（默认不写入 sent_history.json）",
    )
    parser.add_argument(
        "--record-history",
        action="store_true",
        help="配合 --dry-run 使用时强制写入 sent_history.json（用于本地模拟跨天去重测试）",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    dry_run = args.dry_run or (os.getenv("DRY_RUN", "false").strip().lower() == "true")
    lookback_hours = int(os.getenv("LOOKBACK_HOURS") or str(DEFAULT_LOOKBACK_HOURS))
    max_total_items = int(os.getenv("MAX_TOTAL_ITEMS") or str(DEFAULT_MAX_TOTAL_ITEMS))
    max_per_source = int(os.getenv("MAX_PER_SOURCE") or str(DEFAULT_MAX_PER_SOURCE))
    retention_days = int(
        os.getenv("HISTORY_RETENTION_DAYS") or str(DEFAULT_HISTORY_RETENTION_DAYS)
    )

    now_bj = datetime.now(BEIJING_TZ)

    logger.info(
        "开始执行 AI 精选推送任务（dry_run=%s, target=%d, max_per_source=%d, window=%dh, dedup=%dd）...",
        dry_run,
        max_total_items,
        max_per_source,
        lookback_hours,
        retention_days,
    )

    history_records = load_sent_history(HISTORY_FILE_PATH, now_bj, retention_days)

    items, weekly_topics, source_statuses = collect_and_rank_news(
        lookback_hours=lookback_hours,
        max_total_items=max_total_items,
        max_per_source=max_per_source,
        history_records=history_records,
    )

    top_tag = f" · 热议: {weekly_topics[0].name}" if weekly_topics else ""
    subject = f"🚀 国内 AI 热门精选（{len(items)}条{top_tag}）| {now_bj.strftime('%Y-%m-%d')}"

    html_content = build_html_email(items, weekly_topics, source_statuses, now_bj)

    if dry_run:
        preview_path = Path(__file__).resolve().parent / "preview.html"
        preview_path.write_text(html_content, encoding="utf-8")
        logger.info("DRY_RUN 模式已生成本地预览文件：%s（共 %d 条）", preview_path, len(items))
        if args.record_history and items:
            save_sent_history(HISTORY_FILE_PATH, history_records, items, now_bj, retention_days)
        return 0

    try:
        send_email(subject=subject, html_content=html_content)
        if items:
            save_sent_history(HISTORY_FILE_PATH, history_records, items, now_bj, retention_days)
        return 0
    except Exception as exc:
        logger.error("邮件发送失败：%s", exc, exc_info=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
