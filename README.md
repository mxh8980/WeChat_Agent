# Intel Agent — AI / 具身智能每日情报自动化系统

面向 **AI（A）**、**具身智能（B）** 两个方向的定时情报采集、冷热量化排序与自主分析系统。

当前采用 **方案 B（极简微信推送 + 移动端独立 HTML 报告）** 落地，同时底层已按 **方案 A（企业微信自建应用 + 微信插件双向交互）** 预留好通道、编号索引与指令路由，后期切换无需重写业务代码。

---

## 核心特性与设计原则

1. **宁缺毋滥（双重质量门槛）**：
   - 规则层先按时效、客观热度（HN 点赞/评论、HF Upvotes、GitHub Stars、多源交叉报道频次）与来源权重初筛；
   - 大模型层对每条按 `1~10` 分打分，默认 `< 7.0` 直接淘汰，每方向**上限 10 条**，不达标不硬凑水文；
   - 报告公开完整漏斗数据（采集数 → 去重数 → 候选数 → 最终精选数）与每个数据源的健康日志。
2. **微信友好阅读形态**：
   - 微信消息只推：**精选摘要 + 今日 Top 3 必看 + 分类编号索引（`A1..An` / `B1..Bn`）+ 完整报告直达链接**；
   - 每条情报配 **2 个短标签**（`成熟度阶段` + `跟进级别`）与 **4 栏互不重叠分析**（`核心事实` / `关键数据与硬指标` / `落地瓶颈与风险` / `商业机会与产业链环节`），HTML 报告支持一键筛选“仅看重点跟进”。
3. **跨日去重记忆 + 同日聚类**：
   - SQLite（`data/intel.db`）记录近 7 天已推送内容，避免同一热点连续霸屏；
   - 同一天多个来源报道同一事件时自动合并，并把跨源覆盖数计入客观热度分。
4. **纯免费稳定公开源起步**：
   - 已内置 20+ 个实测可用的免费 RSS/API（量子位、InfoQ、虎嗅、IT之家、开源中国、OpenAI、Anthropic、DeepMind、HuggingFace Papers/Blog、Simon Willison、TechCrunch AI、The Decoder、NVIDIA、IEEE Spectrum Robotics/AI、Robohub、Product Hunt、Hacker News Algolia、arXiv `cs.RO`/`cs.MA`/`cs.AI`、GitHub Trending/Search）。
   - 未内置 36氪/机器之心直抓（当前返回反爬 HTML）及小红书/公众号/X（强反爬），后续可按需扩展第三方聚合 API。

---

## 快速开始（Windows 本地）

### 1. 配置环境变量

复制 `.env.example` 为 `.env`，至少填入两项：

```powershell
Copy-Item .env.example .env
```

1. **大模型 API**（任选一家 OpenAI 兼容接口，DeepSeek / 通义千问 / 硅基流动 / OpenAI 均可）：
   ```env
   LLM_API_KEY=你的API_Key
   LLM_BASE_URL=https://api.deepseek.com/v1
   LLM_MODEL=deepseek-chat
   ```
2. **微信推送通道（方案 B）**：
   - **微信官方接口测试号（推荐，完全免费、无需第三方平台、无需固定 IP、点卡片直达报告）**：
     1. 打开 https://mp.weixin.qq.com/debug/cgi-bin/sandbox?t=sandbox/login 微信扫码登录；
     2. 复制页面顶部的 `appID` → `WX_TEST_APP_ID`，`appsecret` → `WX_TEST_APP_SECRET`；
     3. 用微信扫页面上的「测试号二维码」关注，右侧列表复制你的微信号 OpenID → `WX_TEST_OPENIDS`；
     4. 点「新增测试模板」，标题填 `每日情报简报`，内容粘贴下面模板，提交后复制 `模板ID` → `WX_TEST_TEMPLATE_ID`：
        ```text
        {{title.DATA}}
        {{stats.DATA}}

        【精选摘要】
        {{summary.DATA}}

        【今日 Top 3 必看】
        {{top_picks.DATA}}

        【索引速览】
        {{index.DATA}}
        ```
     5. 设 `PUSH_CHANNEL=wx_test`。
   - **Server酱·Turbo（备选）**：`PUSH_CHANNEL=serverchan`，填 `SERVERCHAN_SENDKEY`。
   - **PushPlus（备选，付费/限额）**：`PUSH_CHANNEL=pushplus`，填 `PUSHPLUS_TOKEN`。

### 2. 试运行与日常命令

> 注意：本地请使用虚拟环境 `.\.venv\Scripts\python.exe`（避免系统 PATH 中其他 `python` 别名干扰）。

```powershell
$env:PYTHONPATH = "src"

# 1. 检查所有免费公开数据源健康度
.\.venv\Scripts\python.exe -m intel_agent sources

# 2. 本地试运行（仅控制台预览，不发微信、不写推送记忆）
.\.venv\Scripts\python.exe -m intel_agent run --dry-run

# 3. 无 API Key 时也可先用规则模式试跑全链路
.\.venv\Scripts\python.exe -m intel_agent run --dry-run --no-llm

# 4. 测试微信推送通道是否打通
.\.venv\Scripts\python.exe -m intel_agent test-push

# 5. 正式运行一次（采集 -> 分析 -> 生成报告 -> 推送微信）
.\.venv\Scripts\python.exe -m intel_agent run

# 6. 按编号查询或深挖单条（与后期方案 A 微信指令完全一致，A=AI / B=具身智能）
.\.venv\Scripts\python.exe -m intel_agent query "看 B1"
.\.venv\Scripts\python.exe -m intel_agent query "深挖 A1 商业模式"
```

---

## 定时运行方式（二选一）

### 方式一：GitHub Actions + GitHub Pages（零服务器成本，推荐）

1. 将本项目推送到一个 GitHub 仓库（公开仓库或开启 Pages）。
2. 在仓库 `Settings -> Pages` 中选择 `Deploy from a branch`，分支选 `main`，目录选 `/docs`。
3. 在 `Settings -> Secrets and variables -> Actions` 中配置：
   - **Secrets**：`LLM_API_KEY`、`WX_TEST_APP_ID`、`WX_TEST_APP_SECRET`、`WX_TEST_TEMPLATE_ID`、`WX_TEST_OPENIDS`
   - **Variables**：`REPORT_BASE_URL=https://<你的用户名>.github.io/<仓库名>`、`PUSH_CHANNEL=wx_test`、`LLM_BASE_URL`、`LLM_MODEL`
4. 每天北京时间 **08:30** 会自动运行（见 `.github/workflows/daily_intel.yml`），生成 HTML 报告部署到 Pages，并将摘要+直达链接推送到你的微信。

### 方式二：Windows 本地定时任务

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\register_windows_task.ps1 -Time "08:30"
```

---

## 后期平滑升级到方案 A（企业微信 + 微信插件双向交互）

本项目已提前做好方案 A 的两块核心能力，升级时只需 3 步，无需改动采集/分析/存储逻辑：

1. **切换推送通道**：注册个人企业微信（免费），开启「微信插件」让个人微信直接接收消息；在 `.env` 中填入 `WECOM_CORP_ID`、`WECOM_AGENT_ID`、`WECOM_SECRET`，并将 `PUSH_CHANNEL=wecom`（`src/intel_agent/channels/wecom.py` 已实现并自动处理 2048 字节分段）。
2. **接入双向回调**：在轻量云服务器上启动一个极简 HTTP 回调服务接收企微加密消息，把用户发来的文本直接交给已写好的 `intel_agent.interactive.handle_command(text, db, cfg)` 即可。
3. **微信端支持的交互指令**（现已可通过 CLI `intel-agent query` 体验）：
   - `看 B1` / `B1`：毫秒级展开该条目完整分析卡片（不耗 LLM token）
   - `深挖 A2`：针对该条目做深度商业与风险拆解
   - `今日汇总`：重新拉取当日简报与索引

---

## 自定义配置

- 调整关键词、宁缺毋滥质量分门槛（默认 `7.0`）、每方向上限（默认 `10`）：编辑 [config/settings.yaml](config/settings.yaml)。
- 增删 RSS 源或调整 API 查询词：编辑 [config/sources.yaml](config/sources.yaml)。
