# 可选的公网 HTTPS 入口

新服务器先按[安全基线](SECURITY_BASELINE.md)选定 SSH 策略，并检查来源地址、端口和恢复路径。

适用于 Linux 主机网络模式。先按 [私有部署](../deploy/README.md) 验证隧道入口，保留回退路径。以下操作在目标机仓库根目录执行，仅用于新安装。已有实例先检查同名容器和端口占用，避免覆盖。

1. 检查 deploy/management-auth/management_auth.py 中的 CPA_CONFIG 路径。默认 /srv/cpa-personal-ssh/config/config.yaml，要求 management.secret-key 已为 bcrypt 哈希。确认 UID/GID 10001 能读取，禁止全局开放配置权限。安装 python3-bcrypt、python3-yaml、util-linux 和 Docker Compose v2。
2. 准备入口文件。证书目录留在仓库外。

```bash
dest=/srv/cpa-public-https
sudo install -d -o root -g 10001 -m 750 "$dest"
sudo install -d -o root -g root -m 700 "$dest/data" "$dest/runtime-config"
sudo install -m 644 deploy/public-https/{Caddyfile,compose.yaml} deploy/management-auth/management_auth.py "$dest/"
sudo install -m 644 deploy/management-auth/cpa-public-management-auth.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now cpa-public-management-auth.service
curl -i -H 'X-CPA-Peer: 127.0.0.1' http://127.0.0.1:18320/verify
```

3. 使用 Bash 执行上面的命令。未带密钥应返回 401。若服务未启动，先检查配置路径、权限及依赖。把目标 Caddyfile 中两处 cpa.example.org 均替换为实际主机名，按 [DNS 指南](DNS_MIGRATION.md) 检查解析和防火墙。
4. 执行 `sudo docker compose -f /srv/cpa-public-https/compose.yaml up -d`。Caddy 自动申请并续签证书。持久化 data 和 runtime-config，禁止提交其内容。
5. 验证证书、首页、管理登录、统计页和流式请求。匿名管理请求及匿名模型列表应被拒绝，公网 /healthz 应为 404。鉴权服务不可用时切回 SSH，禁止移除鉴权绕过故障。

回退时仅停止此独立 Compose 项目，保留证书卷及内部服务。

## 认证失败保护

公网 Caddy 与管理鉴权脚本须配套更新和回退。两个入口都依赖本机 18320 服务，服务不可用会影响公网 API。脚本读取 access.api-keys 中的字符串列表。API 预检只针对请求头中的密钥，最终鉴权及凭证权限由 CPA 执行。保留 SSH 隧道作为备用入口。

- Caddy 使用 TCP 对端地址覆盖 X-CPA-Peer。适用于 DNS 直连。接入 CDN 或其他代理前须先配置可信代理和客户端地址解析，避免多个用户共用封禁记录。
- 管理端每个 IP 在 10 分钟内累计 5 次错误进入冷却，30 秒内相同错误密钥合并，缺少密钥不计，成功清零。冷却期间该 IP 不能登录管理端。依次限制 15 分钟、1 小时、24 小时。
- API 每个 IP 在 5 分钟内累计 30 次错误后，仅限制无效请求头密钥，依次限制 10 分钟、1 小时、24 小时。有效 Key 仍交给 CPA。两类限制均返回 429 和 Retry-After，分别保存最多 2048 个来源，重启鉴权服务会清空记录。

## Debian 13 SSH 保护

在确认有备用控制台后，将 deploy/management-auth/sshd-password.conf 安装到 /etc/fail2ban/filter.d/，将同目录的 90-cpa-ssh.local 安装到 /etc/fail2ban/jail.d/。检查 SSH 服务名为 ssh.service 且端口为 22，执行 `fail2ban-client -t`，通过后执行 `fail2ban-client reload`。

- sshd-password 只统计 Failed password。同一来源 IP 在滚动 10 分钟内累计第 3 次密码失败，永久封禁该 IP 的 TCP 22，直到手动解封。来自同一公网 IP 的 SSH 密钥连接也会受阻。请保留 Fail2ban 持久数据库。
- sshd 排除上述密码记录，其他匹配事件仍按 10 分钟内 2 次、首次 10 分钟、最长 24 小时处理。不同规则可以同时生效。
- 误封时使用云控制台执行 `fail2ban-client set sshd-password unbanip <客户端公网IP>`。若仍在另一个列表中，再执行 `fail2ban-client set sshd unbanip <客户端公网IP>`。模板不修改 SSH 登录方式。
