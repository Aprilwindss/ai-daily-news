# 🤖 AI Daily News — 每天定时发送 AI 热门资讯到邮箱

一个轻量、免费、零服务器的 Python 自动化项目：每天 **北京时间 09:00** 通过 **GitHub Actions** 自动抓取国内外权威 AI 资讯源，按时间新鲜度与热度综合排序，渲染为兼容手机端和电脑端的响应式 HTML 邮件并自动发送。

## 项目结构

```text
ai-daily-news/
├── .github/
│   └── workflows/
│       └── daily.yml       # GitHub Actions 定时任务（每天 UTC 01:00 = 北京时间 09:00）
├── .env.example            # 本地测试环境变量模板
├── .gitignore              # Git 忽略规则（防止 .env 密钥泄露）
├── main.py                 # 核心代码：抓取、热词过滤、7天跨天去重、渲染 HTML、SMTP 发送
├── requirements.txt        # Python 依赖清单
├── sent_history.json       # 近 7 天已推送历史记录（GitHub Actions 自动回写维护）
└── README.md               # 使用与部署说明
```

## 内置国内精选来源（每日 10 条 · 每平台限选 2~3 条）

| 来源 | 定位 | 抓取方式 | 说明 |
| --- | --- | --- | --- |
| B站 AI 科技 | AI资讯 / AI日报 / Antigravity / Gemini / Claude Code / Agent / DeepSeek | B站热榜 + 近3天AI资讯搜索 API | 严格限定近 3 天内发布，重点关注国内外 AI 新闻资讯，剔除教学类视频及短剧 |
| 硅星人 (Silicon Star) | 深度观察 | 硅星人公开 RSS（内置品玩备用降级源） | 硅谷与国内 AI 前沿深度报道，支持 `SILICON_STAR_RSS_URL` 覆盖 |
| 掘金 · AI / 独立开发 | 开发热议 / Build in Public | 掘金人工智能分类近一周热榜 API | 一线开发者实战讨论，命中 Build in Public 关键词自动加权 |
| IT之家 · AI | 科技社区热议 | IT之家官方 RSS（AI 过滤） | 国内高活跃科技社区 AI 讨论，保障 4 平台均衡输出 |

> **两阶段精准筛选机制**：
> 1. **自动挖掘本周 AI 热词**：先基于 4 大平台近 7 天（168 小时）语料，按跨平台共现 + 互动热度自动提取 Top 10~12 热门关键词（如 `Gemini`、`Antigravity`、`Claude`、`DeepSeek` 等，也支持通过 `FOCUS_KEYWORDS` 手动置顶关注词）。
> 2. **热词过滤 + 平台均摊**：围绕本周热词精准匹配和排序，并通过轮询均摊算法将 10 条精选均匀分配到各平台（单平台最多 2~3 条），杜绝单一平台刷屏。

## 本地快速测试

```bash
# 1. 创建并激活虚拟环境（推荐 Python 3.10+）
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

# 2. 安装依赖
pip install -r requirements.txt

# 3. 仅预览排版（不发邮件，生成 preview.html 后双击用浏览器打开）
python main.py --dry-run

# 4. 复制 .env.example 为 .env，填写 QQ 邮箱及授权码后测试真实发送
cp .env.example .env
python main.py
```

## GitHub Actions 隐私配置（Repository Secrets）

在仓库页面进入 **Settings -> Secrets and variables -> Actions -> New repository secret**，依次添加：

| Secret 名称 | 必填 | 示例值 | 说明 |
| --- | --- | --- | --- |
| `SENDER_EMAIL` | 是 | `123456789@qq.com` | 发件人 QQ 邮箱 |
| `SENDER_AUTH_CODE` | 是 | `abcdefghijklmnop` | QQ 邮箱 16 位 SMTP 授权码（非登录密码） |
| `RECEIVER_EMAIL` | 是 | `me@qq.com` | 收件人邮箱（多个用英文逗号分隔） |
| `SMTP_HOST` | 否 | `smtp.qq.com` | 默认 `smtp.qq.com`，使用 QQ 邮箱无需填写 |
| `SMTP_PORT` | 否 | `465` | 默认 `465`，使用 QQ 邮箱无需填写 |

配置完成后，进入仓库 **Actions -> AI Daily News Digest -> Run workflow** 即可立即手动触发一次验证。
