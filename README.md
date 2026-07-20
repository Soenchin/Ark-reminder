# Arkreminder — 明日方舟活动邮件提醒器

独立于 MAA 的本地 Windows 小工具：从 **PRTS Wiki** 同步活动截止时间，按你设定的提前量，通过 **QQ 邮箱 SMTP** 发邮件提醒。

重点防止：

1. 活动关卡 / 主活动结束前，任务和首通奖励没领完  
2. 活动商店（兑换期）结束前，活动货币没花完  

## 当前进度

- [x] 项目骨架  
- [x] PRTS SMW API 查询（活动名 / 关卡结束 / 兑换结束 / 类型）  
- [x] 提醒规则生成 + 去重 + 本地 state  
- [x] QQ SMTP 发信 + Windows 凭据管理器存授权码  
- [x] 3 个固定计划任务  
- [x] 设置界面（tkinter）  
- [x] `卸载.bat` / `打开设置.bat`  

## 环境

- Python **≥ 3.13**（本机开发按 3.13.14）
- Windows（凭据管理器已用；计划任务下一步）
- 依赖：`keyring`

## 安装

```powershell
cd X:\CC\projects\Arkreminder
python -m pip install -e .
```

## 常用命令

```powershell
# 只探测 PRTS，不写状态
python -m arkreminder probe-prts

# 同步活动并生成提醒
python -m arkreminder sync

# 查看状态
python -m arkreminder status

# 配置邮箱（授权码另存）
python -m arkreminder set-account --smtp-account 你的QQ@qq.com
python -m arkreminder set-password
# 或：python -m arkreminder set-password --password 授权码

# 发测试邮件
python -m arkreminder test-mail

# 发送已到期的下一封（默认真发；可 dry-run）
python -m arkreminder send-next --dry-run
python -m arkreminder send-next

# 设置界面
python -m arkreminder gui
# 或双击 打开设置.bat

# 计划任务
python -m arkreminder install-tasks
python -m arkreminder tasks
python -m arkreminder stop-tasks      # 停止/禁用全部
python -m arkreminder enable-tasks     # 重新启用
python -m arkreminder uninstall-tasks  # 删除任务
```

### 停止与卸载

| 目的 | 做法 |
| --- | --- |
| 临时不跑 | 设置界面「停止全部任务」，或 `stop-tasks` |
| 删除计划任务 | 设置界面「卸载计划任务」，或 `uninstall-tasks` |
| 完整清理 | 双击 `卸载.bat`（任务 + 授权码 + 可选本地 data） |

### 授权码安全

- `data/config.json` **只**存邮箱地址和提醒规则
- SMTP 授权码写入 Windows 凭据管理器：`Arkreminder.QQSMTP`
- 日志与 JSON **不会**出现授权码
- 删除：`python -m arkreminder delete-password`

## PRTS 数据约定（已实测）

- API: `https://prts.wiki/api.php`
- 扩展: Semantic MediaWiki 6.0.1 + Cargo 等
- 使用 `action=ask`，**不**抓网页、不 OCR
- 关键属性：
  - `活动结束时间`（关卡 / 主活动截止）
  - `兑换结束时间`（商店兑换截止）
  - `活动开始时间`（可选）
  - `活动类型`（可选，如 支线故事 / 集成战略 / 生息演算）
- 查询未结束活动时，日期条件用 `[[活动结束时间::>YYYY-MM-DD]]` 最稳
- 返回字段含 unix `timestamp`，按 **东八区** 解释

### 2026-07-21 实测样例

| 活动 | 类型 | 关卡结束 | 兑换结束 |
| --- | --- | --- | --- |
| 红丝绒2026 | 支线故事 | 2026-07-30 03:59 +08 | 2026-08-03 03:59 +08 |
| 沉沦者的黑流树海 | 集成战略 | 2027-03-10 16:00 +08 | 同左 |
| 重启锚点 | 生息演算 | 2027-05-15 03:59 +08 | 同左 |

## 设计边界（第一版）

做：PRTS 同步、关卡结束提醒、兑换结束提醒、QQ SMTP、本地设置界面、固定 3 个计划任务、去重/缓存/日志。

不做：新活动开始通知、操控 MAA/游戏、手机推送、复杂分类过滤。

详见桌面设计文档：`明日方舟活动邮件提醒器-设计构思.md`。
