# VPS 与网站防护复用指南

适用范围为 Debian 13、OpenSSH、systemd 日志、Fail2ban 和 nftables。以下阈值是本项目的运维选择。先验证云控制台能独立救援，再改 SSH。网页、API 和 SSH 各自计数，避免一个入口误伤其他服务。

| 场景 | 推荐做法 | 先核对 |
|---|---|---|
| 新 VPS、动态 IP、共享宽带 | 默认选临时封禁 | 救援入口、SSH 端口和日志来源 |
| 私人服务器，接受手动解封 | 可选密码错误永久封禁 | 公网 IP 变化、共享出口、值守能力 |
| 单管理员 CPA | 使用配套 Caddy 与鉴权服务 | 直连来源、管理密钥和 API Key 分开 |
| 多用户登录站 | 应用按账户与来源分别限速，优先给管理员启用 MFA | 账户恢复、统一错误提示、共享 IP 误封 |
| 多实例或 CDN | 在可信边缘或共享存储统一执行策略 | 真实客户端地址、各实例的计数一致性 |

## SSH 只选择一套

保留一个已连接的终端，在第二个终端验证密钥登录。私钥留在客户端。检查 `sshd -T`、`systemctl status ssh`、`fail2ban-client status`、`nft list ruleset`。模板不更改密码登录、root 或转发设置。若调整登录方式，先核对备用密钥、云控制台和已有 SSH 隧道。参见 [OpenSSH 配置](https://man.openbsd.org/sshd_config)。

在仓库根目录运行 `sudo sh deploy/security/check-ssh.sh`。脚本在临时副本中分别检查两套配置，使用虚构日志验证密码过滤器，不发起登录。实际系统需安装 fail2ban、nftables、python3-systemd。发行版、服务名、端口或日志格式不同要先适配。参见 [Fail2ban 配置说明](https://manpages.debian.org/trixie/fail2ban/jail.conf.5.en.html)。

以下命令仅适用于首次安装，已有同名文件先在仓库外私密备份并比较。两套配置使用同一个目标文件，不能同时安装。

**方案 A，临时限制。** 10 分钟内 5 条匹配记录首次封 10 分钟，重复触发逐步增至 24 小时。

```sh
sudo install -m 644 deploy/security/ssh-temporary.local /etc/fail2ban/jail.d/90-cpa-ssh.local
```

**方案 B，当前私人服务器策略。** 同一 IP 在滚动 10 分钟内第 3 条密码失败记录触发永久封禁，仅限 TCP 22。成功登录不会清零失败窗口。其他 SSH 事件仍按独立的 sshd 规则临时封禁，可能先于第 3 次密码失败触发。永久规则依赖 Fail2ban 持久数据库，重装或丢失数据库后不能保证恢复。被封地址上的新密钥连接也会被拦截。

```sh
sudo install -m 644 deploy/management-auth/sshd-password.conf /etc/fail2ban/filter.d/
sudo install -m 644 deploy/management-auth/90-cpa-ssh.local /etc/fail2ban/jail.d/
```

选择其一后检查并加载。核对实际生效值，其他本地覆盖文件可能改变结果。

```sh
sudo fail2ban-client -t && sudo fail2ban-client reload
sudo fail2ban-client status
sudo fail2ban-client get sshd maxretry
sudo fail2ban-client get sshd bantime
# 仅方案 B，预期分别为 3 和 -1
sudo fail2ban-client get sshd-password maxretry
sudo fail2ban-client get sshd-password bantime
```

从第二个终端验证登录和隧道，不用自己的公网 IP 故意试错。误封时从独立控制台运行 `sudo fail2ban-client set sshd-password unbanip <IP>`，必要时对 sshd 也执行一次。回退时恢复原文件，首次安装只移走本次新增的配置，重新检查并加载，核对封禁列表与 nftables。不要清空整个防火墙。

## 网站与 API

1. **收窄入口。** 云安全组与主机同时核对 IPv4、IPv6。只暴露必要的 SSH 和网站端口，数据库、统计与鉴权服务留在内网或回环。Docker 端口显式绑定 127.0.0.1，注意 [Docker 发布端口的版本差异](https://docs.docker.com/engine/network/port-publishing/)。公网 Caddy 使用主机网络，单独核对监听和权限。
2. **明确谁提供来源地址。** 当前 Caddy 覆写 X-CPA-Peer，使用直连对端。开启 Cloudflare 代理前应限制源站只接受可信入口，配置 [Caddy 可信代理](https://caddyserver.com/docs/caddyfile/options#trusted-proxies) 与 [Cloudflare 来源头](https://developers.cloudflare.com/fundamentals/reference/http-headers/#cf-connecting-ip)，再使用解析后的客户端地址。验证外部伪造头不会改变来源，同时两个不同出口不会共享计数。
3. **按业务选择保护。** [CPA 部署说明](HTTPS_DEPLOYMENT.md)列出具体阈值。管理端会暂时拒绝该来源的正确密钥，API 对有效请求头密钥仍交给 CPA 决定权限。缺失密钥、URL 参数和其他认证方式不在 API 计数范围。只支持配置中字符串 API Key 列表，不应复制到其他网站直接验证用户密码。多用户站点应结合账户维度、MFA 和恢复机制，参考 [OWASP 认证指南](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html#login-throttling)。
4. **明确限制。** 每类最多 2048 个来源，容量满会逐出旧记录，包括仍在冷却的记录。重启会丢失计数。IP 限制不能防止分布式尝试，也不能替代请求体大小、并发和费用控制。不要记录原始密钥、会话、请求正文或含密钥的 URL。
5. **验收与回退。** 在有 bcrypt、PyYAML 的隔离环境运行 `python3 -B deploy/management-auth/test_limits.py`。另测 HTTPS、匿名拒绝、正确及错误密钥、429 的 Retry-After、轮换、POST 正文和 SSE 首包。检查鉴权服务故障时的行为。当前 [forward_auth](https://caddyserver.com/docs/caddyfile/directives/forward_auth) 是公网 API 和管理端的共同依赖，故障会阻断请求。保留 SSH 备用入口。升级前成对备份并成对恢复 Caddyfile 和鉴权脚本，先验证配置，再重载并复测。单文件绑定挂载要确认容器读到了新文件。

仓库只存放脱敏模板、测试与说明。实际密钥、认证文件、证书私钥、封禁数据库、访问日志和备份均留在受控环境。
