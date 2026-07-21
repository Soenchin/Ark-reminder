<p align="center">
  <img src="https://img.shields.io/badge/Python-≥3.13-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/Platform-Windows-0078D6?style=flat-square&logo=windows&logoColor=white" alt="Windows">
  <img src="https://img.shields.io/badge/License-AGPLv3-blue.svg?style=flat-square" alt="License">
  <img src="https://img.shields.io/badge/Data-PRTS_Wiki-2ea44f?style=flat-square" alt="Data Source">
</p>

# Arkreminder

> 明日方舟活动邮件提醒器 — 别再忘领活动奖励了。

独立于 MAA 的本地 Windows 小工具。从 [PRTS Wiki](https://prts.wiki) 同步活动截止时间，按你设定的提醒规则，通过 QQ 邮箱 SMTP 发邮件提醒。

## ✨ 它能干什么

- 🔔 **关卡结束提醒** — 活动关卡关门前，提醒你把任务和首通奖励领完
- 🛒 **商店兑换提醒** — 活动货币清零前，提醒你把该换的都换了
- 🎯 **按活动定制** — 每条提醒规则可以绑定特定活动，也可以适用全部
- ⏰ **多级提前量** — 3 天前提醒一次、1 天前再提醒、6 小时前再催一下……随你配
- 🤖 **全自动运行** — 安装 Windows 计划任务后，每天中午/晚上自动同步，到期自动发信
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

1. 双击 `1.先运行这个.bat` — 看到「安装成功！」就说明准备好了
2. 双击 `正式程序.bat` 打开设置界面

在 GUI 里：
1. 填好 QQ 邮箱账号和 SMTP 授权码
2. 点「获取活动信息」拉取当前活动列表
3. 为关注的活动添加提醒规则（关卡/商店 + 提前量）
4. 保存设置 → 安装计划任务 → 完事

## 🛠 CLI 命令

| 命令 | 说明 |
|------|------|
| `gui` | 打开设置界面 |
| `probe-prts` | 探测 PRTS 当前活动（只读，不写状态） |
| `sync` | 同步活动并生成提醒 |
| `send-next` | 发送下一封到期提醒（支持 `--dry-run`） |
| `status` | 查看配置与待发送提醒 |
| `test-mail` | 发送测试邮件 |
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

- `data/config.json` 只存邮箱和提醒规则，**不含授权码**
- 授权码进 Windows 凭据管理器（`Arkreminder.QQSMTP`）
- 日志、异常、JSON 输出中绝不出现授权码

## 📡 数据来源

通过 PRTS Wiki 的 Semantic MediaWiki API (`action=ask`) 获取结构化活动数据，不抓网页、不 OCR。

关键属性：`活动结束时间`、`兑换结束时间`、`活动开始时间`、`活动类型`

## 📄 License

[GNU AGPL v3](LICENSE)
