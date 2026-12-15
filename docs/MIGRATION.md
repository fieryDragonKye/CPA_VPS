# CPA Personal 迁移检查

## 2026-12-15 核对的生产版本

12 月 1 日发布的 Linux amd64 后端基于 CLIProxyAPI v8.1.8（dbe641f286a489ecb39e3c041c554371e6add864）。以下 SHA-256 用于核对原发布包，重新编译可能因工具链或版本信息产生不同摘要。

| 文件 | SHA-256 |
| --- | --- |
| cli-proxy-api | `ea3322d028050e8de620ff1ba89a08fd4ed223a852cdaf67823965dedae68698` |
| management.html | `ade412a7aeabdfb9c2a01ea20ce8aed311df75fbd707cab57fe9ff01a8db5144` |

## 在隔离环境恢复

1. 优先复用已核验的私有镜像。源码重建时，在固定的上游提交上先应用[传输诊断](../patches/codex-transport-trace/README.md)，再应用[凭证范围](../patches/api-key-credential-scopes/README.md)，执行凭证范围测试并保留 CGO 插件支持。
2. 按[部署模板](../deploy/README.md)准备资源后，在构建镜像前将补丁版程序放入 `deploy/vendor/linux-amd64/cli-proxy-api`，确认 `deploy/assets/management.html` 来自同版前端。再次运行 prepare-assets.py 会覆盖程序。核对网关实际返回的页面，尤其是由 Insights 提供的副本。
3. 单独加密备份配置、认证目录、密钥、插件、网关和证书配置。用 SQLite 在线备份接口保存统计库并验证完整性。禁止提交运行数据。保留原 API Key 和凭证引用，检查 `access.api-key-credential-scopes`。
4. 切换 DNS 前验证管理登录、统计、插件、流式响应。分别检查受限 Key 的模型列表和实际选路，用模拟凭证确认绑定全部不可用时拒绝请求。避免两台采集器消费同一队列。切换前同步最终数据，保留旧实例以便回退。缺少权限补丁时不得开放受限 Key。

## 内存事件

2026-12-09 17:07、17:18 和 12-10 11:08（北京时间），内核记录 cli-proxy-api 因内存控制组 OOM 被终止。核对时核心容器上限 768 MiB，重启计数 3。尚未确认内存增长原因，也不能据此归因其他断线。

迁到 2 GiB 主机前，在隔离实例观察长上下文和并发请求时的容器峰值、memory.events、主机可用内存和交换活动。为系统及其他容器留出余量后再调整上限。仅增加宿主机内存不会改变容器限制。
