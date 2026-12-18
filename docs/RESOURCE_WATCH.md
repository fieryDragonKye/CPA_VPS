# 日志预算与资源监测

适用于 Debian 13、Python 3.11+、systemd、Docker 的 systemd cgroup v2 驱动和本项目固定的五个容器名。脚本由 root 运行，能查询 Docker，只允许管理员修改。默认业务目录为 /srv/cpa-personal-ssh，进程 UID 为 10001。其他部署先核对名称、路径和属主。

## 日常检查

```sh
sudo systemctl list-timers cpa-resource-watch.timer
sudo systemctl show cpa-resource-watch.service -p Result -p ExecMainStatus
sudo python3 -IB /opt/cpa-personal/operations/resource_report.py --hours 24
sudo python3 -IB /opt/cpa-personal/operations/resource_report.py --hours 168
sudo journalctl -u cpa-resource-watch.service -p warning --since yesterday
```

每 120 秒启动一次短进程，调度容差 5 秒。任务执行完退出，查看 timer 和最后执行结果。最新记录在 /var/lib/cpa-resource-watch/latest.json。按 UTC 日期分文件，所有 JSONL 合计预算 512 MiB。超出时先移除最早的完整旧日文件，保留当天文件及最新快照。磁盘使用率达到 90% 时只更新快照。监测不使用 CPA 管理密钥，不读取请求正文，不消费统计队列。

CPU 为整机两个样本之间的忙碌百分比。容器 cpu 为累计微秒，mem、peak、swap、sizes 为字节。peak 是容器当前 cgroup 生命周期高水位，可能早于查询窗口。主机 OOM 使用 /proc/vmstat 的 oom_kill 差值，容器另采 memory.events、重启计数和启动时间。容器在两次采样间被销毁会丢失部分细节。用内核日志与业务时间戳确认事件归属。重启增加、采样间隔超过 190 秒、主机重启、容器缺失或 unhealthy 会产生本地告警。连续相同告警每小时提醒，状态变化时立即记录。定时任务整体失效需要独立检查最新快照年龄。

## 容量策略

安装 cpa-auth@.service 后，监测同时记录两个进程的运行状态、PID、重启次数与内存。进程不可用、重启或状态读取失败会写入本机告警。短于采样间隔的异常可能遗漏，可结合 systemd 日志排查。采样不会发起登录或推理请求。

| 项目 | 策略 |
|---|---|
| 系统日志 | 512 MiB 目标、预留 5 GiB、单文件 32 MiB、MaxRetentionSec=0、运行时 32 MiB。活动文件可短时超出 |
| Fail2ban | 删除 weekly 和 maxsize，使用 size 8M 与 rotate 15，保留 flushlogs 钩子。系统定期检查，压缩后占用不固定。封禁数据库不受影响 |
| Docker | 内部四容器各 15m × 3，公网 10m × 2。仅新建或重建容器时应用，数据目录的应用日志单独管理 |
| CPA | 核心日志总预算 256 MB，原始错误文件可能包含敏感内容，保留核心 3 份限制。两个日志目录的 error-*.log 各以 128 MiB 为额外清理目标，磁盘达到 85% 时降至各 25 MiB，只处理超过 1 小时且未打开的旧文件。诊断文件 50 MiB 告警 |
| 请求临时文件 | config/logs 512 MiB 告警。仅清理属主匹配、无硬链接、上次进程遗留且 mtime 和 ctime 均早于 24 小时的已知临时文件。先检查打开的文件描述符，不跟随文件符号链接。每小时检查，磁盘或日志超限时提前检查 |
| 业务数据 | Insights 目录 1843 MiB、插件 256 MiB、Fail2ban 数据库目录 64 MiB、备份目录 2 GiB 告警。备份需单独核对恢复点，不自动删除 |

统计服务每小时检查 SQLite 在用页，超过 2 GiB 时按时间从早到晚每批最多清理 2000 条请求，超额期间约每分钟复查。已释放页留给新记录复用，WAL 和空闲页会让物理文件大于预算。取消 90 天与 25 万条淘汰条件。用量分析支持 90、180、365 天及任意历史日期区间，单次约一年。按浏览器本地日期含首尾两日筛选，长区间趋势按 UTC 日聚合。导出超过 10000 条时请分段。旧版本有按时间淘汰逻辑，回退前需保留完整快照。

磁盘达到 70%、80%、85%、90% 分级告警，剩余不足 5 GiB 独立告警。85% 起人工暂停可选诊断与新增本地备份，90% 起紧急核对增长目录并扩容或转存。可用内存低于 300 MiB、Swap 已用达到 512 MiB、容器内存达到限制的 85%、整机 CPU 区间忙碌达到 85% 时告警。收到告警先检查持续时间和缓存构成。通知仅进入系统日志。

## 复用与回退

首次安装前保存原有配置及权限，检查未占用的服务名和数据目录。以下命令在仓库根目录执行。测试使用临时目录和模拟数据。

```sh
sudo python3 -B deploy/ops/test_watch.py
sudo install -d -m 755 /etc/systemd/journald.conf.d /opt/cpa-personal/operations
sudo install -m 644 deploy/ops/90-cpa-budget.conf /etc/systemd/journald.conf.d/
sudo install -m 755 deploy/ops/resource_watch.py /opt/cpa-personal/operations/
sudo install -m 755 deploy/ops/report.py /opt/cpa-personal/operations/resource_report.py
sudo install -m 644 deploy/ops/cpa-resource-watch.service deploy/ops/cpa-resource-watch.timer /etc/systemd/system/
sudo systemd-analyze verify /etc/systemd/system/cpa-resource-watch.service /etc/systemd/system/cpa-resource-watch.timer
sudo systemctl daemon-reload
sudo systemctl restart systemd-journald
sudo systemctl enable --now cpa-resource-watch.timer
```

Fail2ban 使用已有的 /etc/logrotate.d/fail2ban，按上表修改，保留发行版的其他设置，用 `sudo logrotate -d /etc/logrotate.conf` 验证。不要重复声明同一日志。Docker 参数安排在维护窗口应用。回退先停用计时器和任务，恢复原日志、Compose 配置并移除本次新增单元和脚本，执行 daemon-reload、重启 systemd-journald，保留采样历史。已清除的过期临时文件不会恢复。
