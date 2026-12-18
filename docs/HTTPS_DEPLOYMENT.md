# 可选的公网 HTTPS 入口

新服务器先按[安全基线](SECURITY_BASELINE.md)选定 SSH 策略，并检查来源地址、端口和恢复路径。

适用于 Linux 主机网络模式。先按 [私有部署](../deploy/README.md) 验证隧道入口，保留回退路径。以下操作在目标机仓库根目录执行，仅用于新安装。已有实例先检查同名容器和端口占用，避免覆盖。

1. 检查 deploy/management-auth/management_auth.py 中的 CPA_CONFIG 路径。默认 /srv/cpa-personal-ssh/config/config.yaml，要求 management.secret-key 已为 bcrypt 哈希。确认 UID/GID 10001 能读取，禁止全局开放配置权限。安装 python3-bcrypt、python3-yaml、util-linux 和 Docker Compose v2。
2. 准备入口文件。证书目录留在仓库外。

```bash
dest=/srv/cpa-public-https
sudo install -d -o root -g 10001 -m 750 "$dest"
sudo install -d -o root -g root -m 700 "$dest/data" "$dest/runtime-config"
sudo install -m 644 deploy/public-https/{Caddyfile,compose.yaml} "$dest/"
sudo install -m 644 deploy/management-auth/management_auth.py "$dest/auth_worker.py"
sudo install -m 644 deploy/management-auth/cpa-auth@.{service,socket} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now cpa-auth@1832{1,2}.socket
sudo systemctl enable --now cpa-auth@1832{1,2}.service
curl -i -H 'X-CPA-Peer: 127.0.0.1' http://127.0.0.1:18322/verify
```

3. 使用 Bash 执行上面的命令。未带密钥应返回 401。若服务未启动，先检查配置路径、权限及依赖。把目标 Caddyfile 中两处 cpa.example.org 均替换为实际主机名，按 [DNS 指南](DNS_MIGRATION.md) 检查解析和防火墙。
4. 执行 `sudo docker compose -f /srv/cpa-public-https/compose.yaml up -d`。Caddy 自动申请并续签证书。持久化 data 和 runtime-config，禁止提交其内容。
5. 验证证书、首页、管理登录、统计页和流式请求。匿名管理请求及匿名模型列表应被拒绝，公网 /healthz 应为 404。鉴权服务不可用时切回 SSH，禁止移除鉴权绕过故障。

回退时仅停止此独立 Compose 项目，保留证书卷及内部服务。

## 认证失败保护

如需按容量保留脱敏的鉴权事件，参见[安全中心采集说明](SECURITY_EVENTS.md)。该组件可选，独立于鉴权决策和推理请求。

公网 Caddy 按路径选择两个独立的本机进程。管理请求交给 127.0.0.1:18322 的 /verify 检查管理密钥。模型请求交给 127.0.0.1:18321 的 /check-api 进行错误密钥限频。API 预检只对照 access.api-keys 字符串列表和请求头，204 表示继续交给 CPA。无密钥和未达到限频条件的错误密钥也可能得到预检 204，最终能否调用及凭证范围由 CPA 强制校验。公开入口匿名 /v1/models 必须返回 401 或 403。不要把内部预检当作登录结果。

systemd 单独持有两个回环监听端口。工作进程通过 setpriv 切换到 UID/GID 10001，接收对应监听描述符，只提供一种检查。每个进程最多 24 个并发工作线程，内存高水位 48 MiB、上限 64 MiB。退出后约 500 毫秒开始恢复，60 秒内最多启动 8 次。重启期间新连接可在监听队列等待，正在处理的请求仍可能失败。鉴权不可用时对应入口返回错误，禁止改成无条件放行。主机、Caddy、配置文件、CPA 仍为共享依赖。两套服务都需要读取同一份 YAML，配置整体损坏可能同时影响两边。

检查服务与启动限制，先修复权限、配置或依赖错误，再恢复受影响的实例。下例仅恢复 API 预检，管理端使用 18322。

```bash
sudo systemctl show cpa-auth@1832{1,2}.service -p ActiveState -p NRestarts -p MemoryCurrent
sudo journalctl -u cpa-auth@18321.service -n 20
sudo systemctl reset-failed cpa-auth@18321.{socket,service}
sudo systemctl start cpa-auth@18321.{socket,service}
```

升级旧版时先备份旧脚本、单元和 Caddyfile。保留原 18320 服务运行，另行安装新进程并验证。确认没有活跃流式传输后，校验 Caddyfile 并按 [Caddy 信号说明](https://caddyserver.com/docs/command-line#signals) 重载。文件单独绑定到容器时须核对容器内配置内容。复查新路由和公网认证通过后才停用旧单元。回退先启动旧单元并验证，再还原旧 Caddyfile 并重载。恢复确认前不要停用新监听。保留 SSH 备用入口。

- Caddy 使用 TCP 对端地址覆盖 X-CPA-Peer。适用于 DNS 直连。接入 CDN 或其他代理前须先配置可信代理和客户端地址解析，避免多个用户共用封禁记录。
- 管理端每个 IP 在 10 分钟内累计 5 次错误进入冷却，30 秒内相同错误密钥合并，缺少密钥不计，成功清零。冷却期间该 IP 不能登录管理端。依次限制 15 分钟、1 小时、24 小时。
- API 每个 IP 在 5 分钟内累计 30 次错误后，仅限制无效请求头密钥，依次限制 10 分钟、1 小时、24 小时。有效 Key 仍交给 CPA。两类限制均返回 429 和 Retry-After，分别保存最多 2048 个来源，重启鉴权服务会清空记录。

## Debian 13 SSH 保护

在确认有备用控制台后，将 deploy/management-auth/sshd-password.conf 安装到 /etc/fail2ban/filter.d/，将同目录的 90-cpa-ssh.local 安装到 /etc/fail2ban/jail.d/。检查 SSH 服务名为 ssh.service 且端口为 22，执行 `fail2ban-client -t`，通过后执行 `fail2ban-client reload`。

- sshd-password 只统计 Failed password。同一来源 IP 在滚动 10 分钟内累计第 3 次密码失败，永久封禁该 IP 的 TCP 22，直到手动解封。来自同一公网 IP 的 SSH 密钥连接也会受阻。请保留 Fail2ban 持久数据库。
- sshd 排除上述密码记录，其他匹配事件仍按 10 分钟内 2 次、首次 10 分钟、最长 24 小时处理。不同规则可以同时生效。
- 误封时使用云控制台执行 `fail2ban-client set sshd-password unbanip <客户端公网IP>`。若仍在另一个列表中，再执行 `fail2ban-client set sshd unbanip <客户端公网IP>`。模板不修改 SSH 登录方式。
