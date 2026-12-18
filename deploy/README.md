# Linux 私有部署模板

2 GiB 主机可选用[日志预算与资源监测](../docs/RESOURCE_WATCH.md)，独立于用量队列运行。

[安全中心](../docs/SECURITY_EVENTS.md)按阶段安装。`ops/overview.compose.yaml` 只叠加到业务 Compose，向 insights 提供只读汇总目录。`public-https/ssh-admin.compose.yaml` 只叠加到公网 Caddy，需先启用宿主机管理套接字。两份模板都不包含实例密钥。

首次部署或复用到其他网站时，请先阅读[通用服务器防护与验收](../docs/SECURITY_BASELINE.md)。SSH 提供临时和永久两种策略，只选一种。

默认使用 SSH 隧道。需要公网访问时，先阅读[网络架构](../docs/NETWORK_ARCHITECTURE.md)和[HTTPS 部署步骤](../docs/HTTPS_DEPLOYMENT.md)。

迁移已启用 API Key 凭证绑定的实例时，先阅读[生产版本与迁移检查](../docs/MIGRATION.md)。默认下载的官方程序不含本仓库的权限补丁。

这是供新实例使用的源码模板，不是原VPS文件镜像。不要在现有生产目录直接执行初始化。

1. 用Node24/Bun1.3.14构建web，设置VERSION=v8.0.23-personal.6。
2. 仓库根运行 `python tools/prepare-assets.py --arch amd64`（arm64主机选arm64）。工具按lock.json下载CPA v8.1.8普通插件支持包，验证官方checksums，仅提取程序；生成的vendor、assets均被Git忽略。不要选择no-plugin包。
3. Docker基础镜像来源固定在lock.json，不使用latest；先拉取两个对应reference。没有网络时可在可信环境核对digest后离线docker load，不修改全局网络规则绕过问题。
4. 在Linux空目录初始化：

```sh
sudo mkdir -p /opt/cpa-personal
sudo python3 deploy/scripts/prepare-instance.py --instance /srv/cpa-personal --env-file /opt/cpa-personal/instance.env
sudo docker compose -f deploy/docker-compose.yml --env-file /opt/cpa-personal/instance.env build --pull=false
sudo docker compose -f deploy/docker-compose.yml --env-file /opt/cpa-personal/instance.env up -d --wait
```

程序生成新管理密钥、客户端Key、空Auth目录与空统计目录，不打印密钥。非root初始化需要按提示设置UID/GID10001权限。脚本拒绝覆盖非空实例；检查UID冲突。

容器通过network-owner共享网络命名空间，CPA127.0.0.1:8317、统计127.0.0.1:8320、网关8080；宿主仅发布127.0.0.1:18318。allow-remote=false与管理鉴权保持。不要把它改为0.0.0.0端口映射。

SSH配置使用自己的服务器别名，例如`cpa-vps`：

```sh
ssh -N -T -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=3 -L 127.0.0.1:18317:127.0.0.1:18318 cpa-vps
```

打开http://127.0.0.1:18317/management.html。前台隧道窗口关闭会断开本机访问；不会停止VPS服务。SSH认证与管理密钥是两套凭据。

首次启动不预装任何第三方插件、不导入OAuth或代理。需要私人插件时，先在兼容环境构建plugin，备份后放入实例plugins/linux/对应架构，设置全局插件开关与对应store.version/release-tag。不要混用同ID的多个库。官方商店更新可能覆盖私人主题。

network-owner更换后所有共享者需要一并重建；不要只替换网络锚点。CPA单容器在锚点保持时可以受控重启，但必须确认没有活跃请求。Compose的unless-stopped支持Docker启动后恢复；宿主Docker自启由服务器管理员配置。

## 后端与插件兼容性

只为CPA设置TMPDIR=/run/cpa-plugin-tmp及96MiB上限的私有exec tmpfs，用于新版插件加载器的shadow副本。原/tmp保持noexec，其他容器不改变；该上限计入CPA内存预算，不是预先占满。不要把shadow目录放进插件扫描目录，也不要为此取消只读根文件系统。

Personal.6 保留现有前端依赖。Linux amd64 运行验收不能替代 arm64 验收；arm64 必须单独编译并验证对应的 .so。初始化工具使用 Python 标准库生成块状 YAML，并为插件保留普通字段名。手工添加 FreeTier 配置时，使用块状 YAML 以兼容其简化解析器。AR 接入的构建与启用步骤见[插件说明](../plugin-agentrouter/PERSONAL.md)。

已有实例升级必须先备份配置/Auth/插件状态、用SQLite backup API创建一致快照，并确认请求空闲。仅重建CPA、保留稳定的network-owner、网关与统计容器；用旧镜像及旧Compose参数回滚代码，保留升级后新增统计，勿直接覆盖旧数据库。正式实例的密钥、代理、重试及账号配置不由此模板覆盖。后端升级不能保证修复所有HTTP/2 PROTOCOL_ERROR或SSH断线。

## 迁移既有实例

在源机仍可用时，私下保存运行中的镜像、网关配置、CPA 配置、认证文件、插件库及状态、管理密钥和客户端 Key。用 SQLite backup API 获取一致的用量数据库副本。普通日志可以按需排除。

先在目标机的隔离网络中验证容器、管理页面、凭证列表和统计接口。切换时让源机请求结束并暂停旧实例，再同步最终的凭证和数据库，避免两台机器同时刷新同一批 OAuth 凭证。

如果改用直连，在目标机核对 `requests.proxy-url`、凭证级代理及代理环境变量，确认未引用源机的内部网桥。目标机保留宿主回环监听。通过独立隧道验证后，可把原本的本机端口转发到新 VPS，让客户端继续使用原地址及 Key。

## 备份恢复

停止CPA和统计写入并确认无任务后：

```sh
sudo python3 deploy/scripts/snapshot.py backup --source /srv/cpa-personal --to /srv/private-backups/cpa-YYYYMMDD --offline-confirmed
sudo python3 deploy/scripts/snapshot.py restore --source /srv/private-backups/cpa-YYYYMMDD --to /srv/cpa-restored --offline-confirmed
```

备份包含秘密，必须私有保存，绝不能提交Git。恢复只能到新目录。模板日志仍为文件日志开启、详细请求日志关闭、20MiB/3错误文件；统计90天/25万条由服务维护。Docker stdout/stderr使用独立轮转。

这些模板从已验证部署提取，但仓库重排后的完整Compose尚需新环境启动验收；不要把语法检查或单元测试当成已部署成功。
