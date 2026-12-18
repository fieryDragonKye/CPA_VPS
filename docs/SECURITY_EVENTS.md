# 安全中心部署与回退（4.1–4.4）

先完成[公网双进程鉴权](HTTPS_DEPLOYMENT.md)和[资源监测](RESOURCE_WATCH.md)。4.1–4.3 的汇总接口只读，4.4 单独使用本机管理套接字。本文的 IP 脱敏说明只适用于鉴权事件库，网关错误日志、Fail2ban 和解封审计各有自己的记录策略。

## 4.1 鉴权事件

适用于 Linux、systemd、Python 3.10+ 和本项目两个 cpa-auth 工作进程。仅采集接入后的公网管理校验和 API 请求头预检。没有网页、解封入口或管理写接口，不修改 SSH、Fail2ban、TOTP 或 CPA 用量队列。

## 记录口径

| 事件 | 含义 |
|---|---|
| admin_verified | 管理请求通过密钥检查，包含页面轮询。不能用于计算登录次数 |
| admin_missing / admin_invalid | 缺少或未通过密钥验证。相同错误可能被限频器去重，但请求事件仍按次计数 |
| admin_busy / admin_error | 校验繁忙或不可用，不能算成密码错误 |
| api_match / api_mismatch / api_missing | 请求头候选密钥至少一个匹配、全部不匹配、未提供。最终权限和请求结果由 CPA 判定 |
| api_error | API 预检不可用 |
| admin_limit / api_limit | 开始一轮临时限制 |
| admin_blocked / api_blocked | 该请求命中已有临时限制 |

SQLite 的 events 表按 UTC 分钟、事件类型和来源标识聚合，保留首次与末次接收时间、次数及最后一次建议重试时间。汇总按 SUM(hits) 计算。来源数不能代表设备数。同一公网出口的用户会合并，网络切换可能产生新来源。重试时间不代表实时封禁状态，重启进程会清空它负责的临时限制。后续查看实时限制需要单独读取状态。

## 隔离与容量

鉴权端仅非阻塞发送二进制事件类型、等待秒数和来源地址到本机 Unix 数据报套接字。套接字属组 10001，接收端再检查内核传来的 UID 10001。该身份由多个本机服务共享，事件不具备防篡改审计保证。鉴权端不打开数据库，不等待写入。发送失败、队列已满和进程突然退出可能导致事件缺失。存储故障限频写入本机 journal。未进入鉴权处理器的请求不计入统计。

接收进程使用独立动态用户。原始 IP 只在本机内存处理，落盘前使用实例随机密钥生成 128 位 HMAC 来源标识。不保存明文 IP、API Key、管理密钥、请求头、设备信息、URL、正文或模型输出。不要把 /var/lib/cpa-security 中的 source.key 或 security.sqlite 提交到 Git。密钥丢失时停止新写入，先恢复同一实例密钥。备份数据库时应把密钥分开保管。

总预算 512 MiB，主库页上限 480 MiB，其余预留给临时回滚日志等开销。使用页达到主库上限 95% 时分批清理最早的 1024 个聚合行。按空闲页复用，不按日期淘汰。目录整体没有文件系统硬配额。可用空间小于 1 GiB 时跳过写入。最多每批 128 条，低流量约一秒落盘。无外部网络监听，不依赖 Docker Socket。

## 验证与上线顺序

1. 在 deploy/management-auth 运行 `python3 -B -m unittest test_limits test_security_events`。先核对目录权限、UID、现有单元与旧脚本，备份到仓库之外，保留 SSH。下列步骤适用于已经运行双鉴权进程的实例。
2. 安装接收器和两个安全事件单元，执行 daemon-reload，先启用套接字和接收器。确认服务运行、数据库目录为 0700、套接字为 0620 且组号为 10001。不要把整个业务配置挂到接收器。

```sh
sudo install -d -m 755 /usr/local/lib/cpa-security
sudo install -m 644 security_events.py /usr/local/lib/cpa-security/
sudo install -m 644 cpa-security-events.socket cpa-security-events.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now cpa-security-events.socket cpa-security-events.service
sudo systemctl is-active cpa-security-events.socket cpa-security-events.service
sudo stat -Lc '%a %u %g' /run/cpa-security-events.sock /var/lib/cpa-security
```

3. 安装新版 management_auth.py 到 /srv/cpa-public-https/auth_worker.py，将 10-security-events.conf 放入 /etc/systemd/system/cpa-auth@.service.d/，再执行 daemon-reload。选择空闲窗口先重启管理进程 18322，验证管理请求和数据落盘后，再重启 API 进程 18321。各自的临时限制会清空，在途请求可能需重试。无需重启 Caddy 或 CPA。
4. 通过 HTTPS 核对匿名拒绝、合法管理查询和模型列表，使用 SQLite 只读连接核对分类及次数，避免打印身份标识。确认原有容器和网关未变，查看进程实际内存、写入错误和已有资源告警。
5. 回退先移除新增的鉴权 drop-in 并恢复两进程共用的原脚本，再逐个重启验证。最后停用安全事件 socket 和 service，保留数据库与来源密钥。不要删除或覆盖真实业务记录。

## 4.2 只读安全概览

管理页路由为 `#/security`。仅加载安全中心时请求同源 `GET /v8/management/extensions/insights/security`，沿用原有管理密钥、来源检查和禁止缓存策略。页面可见时每分钟读取一次，来源时间戳由服务端校验。未配置快照会返回 503，不影响其他统计接口。

页面显示最近 1440 个 UTC 分钟桶的管理密钥错误、请求头 API Key 未匹配、新触发和命中限制的次数。缺少密钥、校验繁忙、配置故障不算错误密钥。显示最早事件时间，避免误认为已经积累完整的一天。覆盖期内若采集曾经中断，计数可能偏低。服务面板覆盖五个容器、两个鉴权进程和一个事件采集服务，表示进程或容器状态，不能推断模型上游是否可用。

主机汇总脚本每分钟读取安全库和过去 24 小时的资源样本，生成受限字段的 JSON 文件。资源曲线使用实际采样间距，间隔超过 190 秒时断线。图上数值为区间样本，可能遗漏两次采样间的峰值。主机不向管理页面输出来源标签、PID、原始日志、数据库路径或密钥。

### 上线和回退

1. 先确认 4.1 和 cpa-resource-watch 已正常工作。将 deploy/ops/security_snapshot.py 安装到 /opt/cpa-personal/operations/。建立专用目录 /var/lib/cpa-overview，所有者 root、组 10001、权限 0750。不要放入其他文件。保存原统计镜像及生效的 Compose 配置。
2. 安装 deploy/ops/cpa-overview.service 与 cpa-overview.timer，重载单元并启用计时器。先手动运行一次任务，确认 summary.json 权限为 0640、时间有效、总大小不超过 128 KiB。目录不可由统计容器写入。
3. 用更新后的统计服务和单文件管理前端构建新镜像。使用 deploy/ops/overview.compose.yaml 作为附加配置，或将其中唯一的目录挂载合入现有 insights 服务，保持重启后生效。仅挂载汇总目录，禁止挂载安全数据库、密钥、Docker Socket 或宿主机日志。先用 docker compose config 核对其余服务没有改动。
4. 单独替换 insights。验证匿名 401、管理密钥 200、数据过期提示、时间范围切换与移动端显示。核对用量采集、凭据分析和原有鉴权入口。回退只还原统计镜像及其挂载，停用 4.2 计时器，保留 4.1 和原始历史。
5. 开发验证使用 web 目录的 `bun run verify`、insights 目录的 `python -B -m unittest discover` 及 deploy/ops 目录的 `python -B -m unittest test_security_snapshot`。

## 4.3 只读事件明细

部署时，构建目录若使用 umask 0077，复制进镜像的静态页面可能只有 root 能读取。将公开的 management.html 设为 0644，保留汇总文件 0640 和密钥原权限。切换前使用镜像默认用户在无网络容器中读取页面并比对构建产物，切换后通过 HTTPS 再次核对页面内容。仅检查统计服务的健康状态无法发现页面读取失败。

4.3 沿用 4.2 的受保护汇总接口、只读挂载和每分钟一次的计时器。升级时需同时更新主机汇总脚本和管理前端，旧快照缺少 history 时自动隐藏明细。回退时还原旧脚本和前端，等待下一次汇总覆盖文件。不要给 Web 容器挂载 Fail2ban 套接字。

- 近 24 小时的计数覆盖整个查询区间。明细从最近 4096 条分钟聚合记录中取样，访问记录、异常来源、限制记录和 API 预检各显示最近 80 条，每页 8 条。同一条记录可出现在多个标签页，不能跨页签相加。筛选只作用于当前页签已加载的记录。
- 使用主机已有的 HMAC 来源标识再做带命名空间的 SHA-256 摘要，页面只显示 12 位十六进制短标签。短标签可能碰撞，不能用来识别个人或执行封禁。自动刷新也会触发管理校验，预检通过不能证明已调用模型。
- SSH 两个 jail 的当前封禁数通过主机固定的只读状态查询分别获取，可能有重复来源。状态不可用或汇总过期时显示破折号。CPA 限制记录中的建议重试时间仅反映事件发生时的状态。页面不提供封禁或解封操作。

## 4.4 SSH 单条解封（可选）

启用后，同源 HTTPS 页面可在「限制记录」内主动查看 SSH 封禁详情。列表来自 Fail2ban 的 sshd 和 sshd-password，每页 10 项。原因按规则归类，无法提供原始登录会话、准确失败次数或用户身份。不同规则可封禁同一 IP。解封只针对所选一条规则，其他规则和 CPA 历史记录不变。只读汇总按分钟更新，操作后应重新打开实时列表核实。

### 权限与审计

- 持有管理密钥的人均能查看完整 IP 并申请解封。输入 IP 用于防误操作，不能替代第二因素。使用共享管理密钥时，来源地址不能证明个人身份。仅适用于由 Caddy 直接接收客户端连接的部署，增加 CDN 后须重新评估来源识别。
- Caddy 在管理认证成功后才将固定路径转发到专用 Unix 套接字，覆盖来源头，移除认证头及 Cookie。该套接字信任 Caddy，必须保持目录 0700、套接字 0600，禁止对外映射。不要给容器挂载 Fail2ban 原始套接字。仅允许宿主机上受信任的 root 和专用 Caddy 实例访问新目录。
- 单进程保存最多 64 个一次性确认令牌，绑定来源、规则及 IP，60 秒有效。执行前重新检查名单，写入 started 后才解封，随后复查。若原封禁解除后同一 IP 立即被同一规则重新封禁，单凭地址无法区分两次封禁。结果不明时先核实，禁止自动重试。
- /var/lib/cpa-ssh-admin/audit.sqlite 保存最近 10000 条操作事件，主库上限 4096 页，页面展示最近 20 条。包含时间、完整管理来源 IP、目标 IP、规则和结果。一次操作可能产生多条记录。查询和取消不写入此库。该库不是防篡改日志，按敏感数据管理。

### 部署与回退

1. 确认有独立救援通道。备份现有 Caddyfile、有效 Compose、管理页面及镜像引用。保留现网域名和其他规则，仅合入 deploy/public-https/Caddyfile 中管理鉴权后的 sshAdmin 路由。绝不能用示例域名覆盖真实站点。
2. 检查 Fail2ban 两条规则及 /usr/bin/fail2ban-client。将 deploy/ops/ssh_admin.py 安装至 /opt/cpa-personal/operations，由 root 持有且仅 root 可写。安装同目录 cpa-ssh-admin.socket 和 .service 到 /etc/systemd/system，校验单元，重载并启用 socket，服务按需启动。确保主机重启后套接字目录先于网关容器就绪。
3. 将 deploy/public-https/ssh-admin.compose.yaml 的只读挂载合入生效配置，核对 Caddy 用户可访问套接字。先验证配置，安排窗口重建公网网关，可能中断在途流式调用。按 4.3 流程替换管理页面。无需更改 CPA 核心、SSH 登录策略、原始封禁规则或统计数据库。
4. 仅用查询验证匿名拒绝、管理鉴权和数据一致性。模拟解封使用 deploy/ops 下的 python -B -m unittest test_ssh_admin，禁止拿真实 IP 试解封。回退时恢复页面、网关配置和挂载，停用新 socket 和服务，保留审计库。回退代码无法恢复已解除的封禁。
