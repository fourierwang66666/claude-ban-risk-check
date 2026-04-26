---
name: claude-ban-risk-check
description: 本机 Claude Code 封号风险体检。当用户提到「封号检测 / 风险体检 / ban check / 账号风险 / 检测被封风险 / claude-ban-risk-check」时触发。运行九项检测（IP 类型、IP 稳定性、时区/语言一致性、代理链、DNS 泄露、账号/多 key 痕迹、会话频率、shell 批量痕迹、cron/launchd 后台任务），给出 0-100 风险分 + 分项修复建议；内容红线以静态提示方式附在末尾。只在 macOS + Claude Code 本机场景使用，不覆盖 Claude.ai 网页或 API 服务端。
---

# Claude Code 封号风险体检

一次性本机环境 + 账号 + 过往行为体检，输出分项报告、总分、每项修复建议。

## 触发条件

用户说以下任一短语时调用本 skill：
- 封号检测 / 风险体检 / ban check / 账号风险 / 被封风险
- 显式指令 `/claude-ban-risk-check`

## 执行步骤

1. **跑一次聚合脚本**，拿到结构化结果：
   ```bash
   python3 ~/.claude/skills/claude-ban-risk-check/scripts/aggregate.py
   ```
   输出是一个 JSON 对象，字段：`score`、`level`、`checks[]`、`errors[]`、`summary`。

2. **把 JSON 渲染成中文报告**（见下方「报告模板」）。不要把 JSON 原文给用户。

3. **在报告末尾附上「内容红线提示」**（静态文字，见下方），提醒用户内容合规。

4. **如果 `errors[]` 非空**，在报告底部单独列出失败的检测及原因，但不影响总分输出（失败检测按 `unknown` 计入）。

## 检测项与权重

| 维度 | 检测脚本 | 权重 | 说明 |
|---|---|---|---|
| 环境·IP 类型 | `check-ip.py` | 30 | 住宅/机房/VPN/移动 + 历史滥用分 + 独立举报人数 |
| 环境·IP 稳定性 | `check-ip-stability.py` | 15 | 7 天内跨国跳变 |
| 环境·时区/语言 | `check-timezone.py` | 10 | 与 IP 国家三者一致性 |
| 环境·代理链 | `check-proxy.py` | 8 | 环境变量 vs settings.json 冲突、sub2api |
| 环境·DNS | `check-dns.py` | 7 | DNS 出口 vs IP 出口 |
| 账号·痕迹 | `check-account.py` | 20 | OAuth + env key 并存、多 key 轮换、iCloud/Dropbox/git 同步 |
| 行为·会话频率 | `check-sessions.py` | 15 | >5/秒、>60/分、24/7 无间隔 |
| 行为·shell 批量 | `check-shell-history.py` | 15 | for 循环 / xargs / sub2api |
| 行为·后台任务 | `check-cron.py` | 10 | cron / launchd 中的 claude 调用 |

状态 → 扣分倍率：`ok=0, warn=0.5, high=1.0, unknown=0.2`。总分 = 加权扣分 / 总权重 × 100，越低越好。

等级映射：
- `safe` 0-14 分：✅ 基本不会被封
- `watchful` 15-34 分：🟡 有隐患，按建议收尾即可
- `at_risk` 35-59 分：🟠 风险明显，尽快处理高危项
- `critical` 60-100 分：🔴 濒临封号，立即停手+整改

## 报告模板

报告用 Markdown，按下面结构输出：

```markdown
# Claude Code 封号风险体检

**总分 {score}/100 · {level_emoji} {level_zh}**

{一句话总结：当前核心问题 / 或「未发现明显风险」}

## 📋 分项结果

### ✅ 安全项 ({ok_count})
- {check 的中文名}：{evidence 简写}

### 🟡 警告项 ({warn_count})
- **{check 中文名}**
  - 现象：{evidence}
  - 建议：{fix}

### 🔴 高危项 ({high_count})
（同上格式）

### ❓ 未能判断 ({unknown_count})
- {check 中文名}：{evidence}

## 🎯 优先处理顺序

按权重 × 状态排序，只列前 3 个最拉分的项：
1. **{名称}** — 扣 {points} 分。{一句话 fix}
2. ...
3. ...

## ⚠️ 内容红线（静态提示，未检测）

以下行为无论环境多干净都会被封，请自检：
- ❌ 暴力、仇恨、非法内容
- ❌ 盗版书籍 / 版权全文
- ❌ 伪造公文、证件
- ❌ 恶意软件、网络攻击代码
- ❌ 尝试「越狱」绕过模型过滤

**一句话总原则**：固定住宅 IP + tz/lang/IP 三统一 + 像正常人聊天 + 不碰违规内容 = 基本不封号。
```

`level_emoji` 映射：safe=✅, watchful=🟡, at_risk=🟠, critical=🔴。
`level_zh` 映射：safe=安全, watchful=留神, at_risk=有风险, critical=高危。

## 检测项中文名映射

- `env.ip_type` → IP 类型
- `env.ip_stability` → IP 稳定性
- `env.locale_consistency` → 时区/语言一致性
- `env.proxy` → 代理链
- `env.dns` → DNS 解析器
- `account.footprint` → 账号痕迹
- `behavior.session_frequency` → 会话调用频率
- `behavior.shell_history` → shell 批量调用痕迹
- `behavior.background_jobs` → cron / launchd 后台任务

## 注意事项

- **首次运行 `check-ip-stability.py` 总是 `unknown`**，因为还没有历史基线。这是设计行为，报告里简述即可。
- 脚本聚合最长 15 秒 × 9 项 + IP 预取 ≈ 20 秒内完成。如果某项超时或报错，会进入 `errors[]`，不影响其他项。
- 所有脚本都是只读（除 `check-ip-stability.py` 追加一行到自己的 cache），不会修改用户系统配置——**不要**基于结果代用户执行修复，修复步骤只作为建议输出。
- 报告默认中文。如用户明确要求英文，翻译输出但脚本结果不变。

## 可选：开启 AbuseIPDB（独立举报人数）

`check-ip.py` 默认用 `ipapi.is`（免费无 key，1000 次/天）获取 IP 类型、VPN/代理/机房标记和 `abuser_score`。

如果用户想知道"这个 IP 有多少个独立用户举报过"——去 [abuseipdb.com](https://www.abuseipdb.com/register) 注册免费账号拿 key（1000 次/天），然后：

```bash
export ABUSEIPDB_KEY=your_key_here
```

启用后 `check-ip.py` 会并行查 AbuseIPDB，报告里会出现 `abuseConfidenceScore` 和 `numDistinctUsers`（字面意义：过去 90 天里有多少个独立用户举报过这个 IP 异常）。两个源取严，无 key 时静默跳过。

## 单独跑某一项

如果用户想只看某一维度，直接跑对应脚本：
```bash
python3 ~/.claude/skills/claude-ban-risk-check/scripts/check-ip.py
python3 ~/.claude/skills/claude-ban-risk-check/scripts/check-account.py
# ...
```
每个脚本单行输出 JSON，格式统一。
