<p align="center">
  <img src="https://img.shields.io/badge/Python-≥3.13-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/Platform-Windows-0078D6?style=flat-square&logo=windows&logoColor=white" alt="Windows">
  <img src="https://img.shields.io/badge/License-AGPLv3-blue.svg?style=flat-square" alt="License">
  <img src="https://img.shields.io/badge/Data-PRTS_Wiki-2ea44f?style=flat-square" alt="Data Source">
</p>

# Arkreminder

> 明日方舟活动邮件提醒器 — 别再忘领活动奖励了。

独立于 MAA 的本地 Windows 小工具。从 [PRTS Wiki](https://prts.wiki) 同步活动截止时间，按你设定的提醒规则，通过 QQ 邮箱 SMTP 发邮件提醒。交流QQ群940358918

## ✨ 它能干什么

- 🔔 **关卡结束提醒** — 活动关卡关门前，提醒你把任务和首通奖励领完
- 🛒 **商店兑换提醒** — 活动货币清零前，提醒你把该换的都换了
- 🎯 **按活动定制** — 每条提醒规则可以绑定特定活动，也可以适用全部
- ⏰ **多级提前量** — 3 天前提醒一次、1 天前再提醒、6 小时前再催一下……随你配
- 🚨 **强提醒弹窗** — 居中置顶弹窗 + 提示音，不会像右下角通知一样一闪而过
- 🤖 **全自动运行** — 安装 Windows 计划任务后，每天中午/晚上自动同步，到期自动提醒
- 🔐 **安全第一** — SMTP 授权码只进 Windows 凭据管理器，绝不落盘

> 💡 **如果你什么都不懂，那只看 [🚀 快速开始](#-快速开始) 即可。**

## 📦 安装

```bash
git clone https://github.com/Soenchin/Arkreminder.git
cd Arkreminder
pip install -e .
```

依赖极简，只有一个 `keyring`。

## 🚀 快速开始

1. 双击 `先运行这个.bat` — 看到安装完成提示就说明准备好了
2. 双击 `正式程序.bat` 打开设置界面

在 GUI 里：
1. 填好 QQ 邮箱账号和 SMTP 授权码
2. 点「获取活动信息」拉取当前活动列表
3. 为关注的活动添加提醒规则（关卡/商店 + 提前量）
4. 在「通知方式」中开启 Windows 强提醒弹窗；需要兜底时再开启 QQ 邮件
5. 保存设置 → 安装计划任务 → 完事

## 🛠 CLI 命令

| 命令 | 说明 |
|------|------|
| `gui` | 打开设置界面 |
| `probe-prts` | 探测 PRTS 当前活动（只读，不写状态） |
| `sync` | 同步活动并生成提醒 |
| `send-next` | 发送下一封到期提醒（支持 `--dry-run`） |
| `status` | 查看配置与待发送提醒 |
| `test-mail` | 发送测试邮件 |
| `test-desktop-notification` | 显示一条 Windows 强提醒测试弹窗 |
| `install-tasks` | 安装/更新计划任务 |
| `stop-tasks` | 暂停全部计划任务 |
| `enable-tasks` | 重新启用计划任务 |
| `uninstall-tasks` | 删除计划任务 |
| `set-account` | 设置 QQ 邮箱账号 |
| `set-password` | 保存 SMTP 授权码 |
| `delete-password` | 删除已保存的授权码 |

## 🗑 卸载

| 需求 | 方法 |
|------|------|
| 暂停 | 设置界面 → 停止全部任务 |
| 删除计划任务 | 设置界面 → 卸载计划任务 |
| 完整清理 | 双击 `卸载.bat`（任务 + 授权码 + 可选本地数据） |

## 🔒 安全

- `data/config.json` 只存邮箱、提醒规则和通知开关，**不含授权码**
- 授权码进 Windows 凭据管理器（`Arkreminder.QQSMTP`）
- 日志、异常、JSON 输出中绝不出现授权码

## 🚨 Windows 强提醒弹窗

Arkreminder 默认使用居中、置顶的 Windows 强提醒弹窗和提示音，不依赖右下角通知中心。点击 GUI 中的「测试强提醒弹窗」，或运行：

```bat
py -3 -m arkreminder test-desktop-notification
```

弹窗提供「打开 PRTS」「10 分钟后再提醒」「知道了」：点「知道了」才算本地提醒完成；选择稍后提醒会由计划任务在 10 分钟后再次弹出。强提醒与邮件各自记录投递结果，两者都开启时互不阻塞。

锁屏时 Windows 不允许应用窗口覆盖锁屏界面，但计划任务在当前已登录会话中启动后，弹窗会一直等待；解锁后即可看到。电脑休眠时，到期任务会因 `StartWhenAvailable` 在唤醒后补跑；关机或尚未登录 Windows 则无法显示本地弹窗，建议同时开启邮件兜底。

## 🔌 高级：接入 WorkBuddy / MCP

普通用户可以完全忽略本节。MCP 是**可选**入口：不改 GUI、邮件和 Windows 计划任务。

### 安装 MCP 可选依赖

```bat
py -3 -m pip install --user -e ".[mcp]"
```

### 启动方式

```bat
py -3 -m arkreminder.mcp_server
```

或安装后的入口：

```bat
arkreminder-mcp
```

### WorkBuddy MCP 配置示例

把路径换成你的 Python 与项目目录：

```json
{
  "arkreminder": {
    "command": "C:\\Path\\To\\Python\\python.exe",
    "args": ["-m", "arkreminder.mcp_server"],
    "cwd": "C:\\Path\\To\\Arkreminder"
  }
}
```

### 提供的工具

| 工具 | 作用 |
|------|------|
| `arkreminder_get_due_reminders` | 同步 PRTS、认领当前到期提醒 |
| `arkreminder_acknowledge_delivery` | 报告微信/外部渠道投递成功或失败 |
| `arkreminder_status` | 只读状态：活动、待发送、已认领 |

### WorkBuddy 定时任务提示词示例

```text
调用 arkreminder_get_due_reminders。
若 due_reminders 为空，不发送任何消息。
若有提醒，逐条原样发送到已绑定的微信会话。
每条发送成功后，立刻调用 arkreminder_acknowledge_delivery，
传入对应 reminder_id、claim_token 和 success=true。
若发送失败，调用 acknowledge，success=false，并说明原因。
```

### 限制

- MCP **不会自动推消息**；仍需 WorkBuddy 自己的 scheduler 定期运行。
- Arkreminder **不保存**微信账号、Bot Token 或联系人 ID。
- 若 WorkBuddy/Bot 离线且未 ACK，认领会在约 30 分钟后超时并重新进入待发送。
- 初版建议邮件 `SendNext` 与 WorkBuddy 二选一，不要同时抢同一条提醒。

## 📡 数据来源

通过 PRTS Wiki 的 Semantic MediaWiki API (`action=ask`) 获取结构化活动数据，不抓网页、不 OCR。

关键属性：`活动结束时间`、`兑换结束时间`、`活动开始时间`、`活动类型`

## 📄 License

[GNU AGPL v3](LICENSE)
