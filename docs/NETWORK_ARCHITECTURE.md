# CPA 网络架构

默认部署只开放 SSH 隧道。洛杉矶实例另加 [公网 HTTPS 入口](HTTPS_DEPLOYMENT.md)，两种方式共用内部网关。

- 公网客户端 → DNS 直连 → Caddy 443 → 宿主机 127.0.0.1:18318 → 容器网关 8080。
- SSH 备用路径从本机 18317 转发到宿主机 127.0.0.1:18318。它绕过公网入口，仍需应用鉴权。
- 网关与服务共享网络命名空间。管理首页和 Insights 走 8320，模型、Responses 和允许的管理接口走 CPA 8317。不要单独发布这些端口。
- 公网管理请求经宿主机回环 18322 校验管理密钥。首页静态资源可公开读取。模型请求经独立回环 18321 限制错误 Key，最终 API Key 校验和凭证绑定由 CPA 执行。两项均不开放公网端口，详见[公网鉴权说明](HTTPS_DEPLOYMENT.md)。
- [安全中心](SECURITY_EVENTS.md)的只读概览由 insights 读取主机快照。可选的 SSH 管理请求在 18322 校验通过后由 Caddy 转到专用 Unix 套接字，不经过模型接口，也不向容器提供 Fail2ban 原始套接字。
- 公网入口的 5 秒响应头超时只用于鉴权。上游出站与入站 HTTPS 分开排查。洛杉矶核查时全局代理为空，Mihomo 未运行，具体凭证仍需单独核对。

参见 [DNS 切换](DNS_MIGRATION.md)、[带宽数据](BANDWIDTH_ANALYSIS.md)、[故障排查](NETWORK_TROUBLESHOOTING.md)。
