# 可选的公网 HTTPS 入口

适用于 Linux 主机网络模式。先按 [私有部署](../deploy/README.md) 验证隧道入口，保留回退路径。以下操作在目标机仓库根目录执行，仅用于新安装。已有实例先检查同名容器和端口占用，避免覆盖。

1. 检查 deploy/management-auth/management_auth.py 中的 CPA_CONFIG 路径。默认 /srv/cpa-personal-ssh/config/config.yaml，要求 management.secret-key 已为 bcrypt 哈希。确认 UID/GID 10001 能读取，禁止全局开放配置权限。安装 python3-bcrypt、python3-yaml、util-linux 和 Docker Compose v2。
2. 准备入口文件。证书目录留在仓库外。

```sh
dest=/srv/cpa-public-https
sudo install -d -m 750 "$dest"
sudo install -m 644 deploy/public-https/{Caddyfile,compose.yaml} deploy/management-auth/management_auth.py "$dest/"
sudo install -m 644 deploy/management-auth/cpa-public-management-auth.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now cpa-public-management-auth.service
curl -i http://127.0.0.1:18320/verify
```

3. 使用 Bash 执行上面的命令。未带密钥应返回 401。若服务未启动，先检查配置路径、权限及依赖。把目标 Caddyfile 中两处 cpa.example.org 均替换为实际主机名，按 [DNS 指南](DNS_MIGRATION.md) 检查解析和防火墙。
4. 执行 `sudo docker compose -f /srv/cpa-public-https/compose.yaml up -d`。Caddy 自动申请并续签证书。持久化 data 和 runtime-config，禁止提交其内容。
5. 验证证书、首页、管理登录、统计页和流式请求。匿名管理请求及匿名模型列表应被拒绝，公网 /healthz 应为 404。鉴权服务不可用时切回 SSH，禁止移除鉴权绕过故障。

回退时仅停止此独立 Compose 项目，保留证书卷及内部服务。
