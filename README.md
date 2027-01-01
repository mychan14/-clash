# Clash 订阅云端自动同步

每天 09:30（北京时间）由 GitHub Actions 在云端运行：抓取公开免费源（及可选的私有自有订阅）→ mihomo 真代理实测 → 去重合并 → 套用 [Accademia/Clash_Configuration_Template](https://github.com/Accademia/Clash_Configuration_Template)（`[Mobile]-WhiteList-03-Non.AntiAD.yaml`，每次运行现抓自动更新）→ 提交 `sub.yaml`。

## 订阅地址（导入 FlClash / Clash Verge Rev）

- GitHub Raw：`https://raw.githubusercontent.com/mychan14/-clash/main/sub.yaml`
- jsDelivr 加速（境内推荐）：`https://cdn.jsdelivr.net/gh/mychan14/-clash@main/sub.yaml`

客户端把自动更新间隔设为 6–24 小时即可，无需打开本地 WorkBuddy 或电脑。

## 可选：加入本机私有自有订阅

公开仓库不要写死私有订阅链接。在仓库 **Settings → Secrets and variables → Actions → New repository secret** 添加 `OWN_SUB_URLS`，值为自有订阅 URL（多个用换行分隔）。下次运行自动生效，仅保存在 GitHub 加密 Secret 中，不会出现在仓库文件里。

## 手动触发

Actions → Daily Clash Subscription Sync → Run workflow。

## 风险提示

订阅为公开地址，任何拿到链接的人都能读取节点凭据；免费节点不可信，仅用于连通性测试。
