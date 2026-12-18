# CPA Personal

CPA v8.1.8 后端、私人管理界面（Personal.6）、统计服务、私人主题插件及手动调用 Skills。此仓库是源码与部署模板，不包含现有服务器实例或上游账号。前端保留原有版本与依赖，不随后端升级覆盖。

```text
web/       React 管理界面；默认通过同源私有网关访问统计服务
plugin/    Codex 降智测试 0.4.7-personal.1，包含 GPT-6.2 指纹参考和判定更新
plugin-freetier/ FreeTier 2API 0.1.21-personal.1，私人界面与上游供应商实现
plugin-agentrouter/ AR Continuity 0.6.1-personal.1，AR 接入、黑蓝玻璃主题与统一控件
insights/  Python 标准库统计服务，SQLite 持久化
deploy/    Linux Docker Compose，回环监听、独立数据目录
skills/    四套可单独安装、仅显式调用的 Codex Skills
docs/      环境、安装、维护、许可证与发布注意事项
tools/     少量可复用的准备/构建工具
patches/   固定上游版本的可选源码补丁，不自动替换正式后端
```

## 环境与最小依赖

| 部分 | 环境 | 依赖 |
| --- | --- | --- |
| 管理前端 | Windows / Linux | Node.js 24、Bun 1.3.14；使用 bun.lock |
| 统计服务 | Windows / Linux，Python 3.12+ | Python 标准库，无需 pip install |
| 插件 UI 测试 | Windows / Linux | Node.js 24 内置模块 |
| Linux 插件构建 | Linux / WSL，Go 1.24.13+、C 编译器 | go.mod / go.sum；需要 CGO |
| 正式部署模板 | Linux amd64 / arm64、Docker Engine + Compose | 首次下载对应 CPA 官方发布包及锁定基础镜像 |

Windows 可开发前端和运行 UI 测试。Linux `.so` 需要在兼容的 Linux 工具链构建；不要把 Windows DLL 放入 Linux。运行容器基于 Debian Bookworm/glibc2.36，建议用 Ubuntu22.04/glibc2.35 构建插件；不能直接假设 Ubuntu24.04 宿主生成的库可以加载。

## 本地开发

```sh
cd web
bun install --frozen-lockfile
bun run dev
# 发布前：bun run verify
```

网页的后端地址与管理密钥由用户运行时填写。不要将凭据写入源码或 Vite 环境变量，前端构建变量会进入浏览器产物。

```sh
cd plugin
node scripts/test-ui.cjs
go vet ./...
go test -race ./...
```

Linux/WSL 编译传统 Codex 测试插件时运行 `sh tools/build-plugin.sh`。FreeTier 和 AR 接入各自构建为独立动态库。见[环境说明](docs/ENVIRONMENTS.md)、[FreeTier 安装说明](docs/FREETIER.md)和 [AR 接入说明](plugin-agentrouter/PERSONAL.md)。

Linux部署见[部署说明](deploy/README.md)，Skills见[安装说明](skills/README.md)。本仓库不自动安装插件、不导入OAuth、不建立代理订阅、不创建公网入口。

## 安全与维护

### 在新主机上复用安全防护

| 安装顺序 | 适用范围 | 入口 |
|---|---|---|
| 1. SSH 防护 | 使用 Fail2ban 的 Linux 主机。先确认独立救援入口，再选临时或永久策略 | [安全基线](docs/SECURITY_BASELINE.md) |
| 2. 资源与日志预算 | 按磁盘空间管理历史，迁移时核对容器名称、UID 和路径 | [资源监测](docs/RESOURCE_WATCH.md) |
| 3. 公网鉴权 | 管理密钥验证与 API 预检分别运行。最终模型权限仍由 CPA 判断 | [HTTPS 部署](docs/HTTPS_DEPLOYMENT.md) |
| 4.1–4.3 只读安全中心 | 采集鉴权事件，查看资源曲线、匿名来源与限制记录 | [安全中心部署](docs/SECURITY_EVENTS.md) |
| 4.4 可选 SSH 管理 | 查看真实封禁 IP、按规则单条解封并留存操作审计 | [权限与审计](docs/SECURITY_EVENTS.md#权限与审计) |

仅需监测时，可以停在 4.3。启用 4.4 后，管理密钥持有者拥有 SSH 解封权限。输入 IP 是操作确认，不提供独立身份验证。部署模板按需安装，更新源码不会自动修改主机。

配置编辑器在支持ETag的后端上使用If-Match保护源码和可视化保存；多步保存连续使用每次响应的新版本，冲突时停止并保留草稿，不自动覆盖重试。旧后端未提供ETag时保持原有兼容行为。此保护限于配置编辑器链路，不表示其他页面或第三方插件的所有配置写入均已加入条件写入。

请求明细可查看总耗时与首 Token 延迟（TTFT），Token 用量可展开查看。统计服务保存 CPA 的 `ttft_ms`；启动时为旧 SQLite 增加可空字段，保留原记录及去重标识。缺失、未测量和零哨兵值显示“—”，历史数据不估算补填；CSV 包含毫秒原值。TTFT 是 CPA 侧的首次 Token 计时，不一定等于浏览器首次显示文字，也不能单独判定代理线路质量。

请求明细的模型下方显示脱敏账号或来源。可识别的新失败记录在展开时显示原因分类和已记录的状态码。统计库只保存分类和状态码，启用前的失败记录保留原有数据。[失败详情与数据口径](insights/CREDENTIAL_ANALYTICS.md#用量分析的请求详情)

每次请求也可显示 USD 估算费用。Standard 参考价包含 GPT-6.2 Sol、GPT-6.2 Astra 和 GPT-6.3 Astra，导入时补充缺失模型并保留已有单价。订阅 OAuth 费用按 API 等价口径估算。[定价口径](docs/PRICING.md)

凭据分析支持账号别名、主分组、归档、单凭据详情和横向对比，与用量分析共用采集器和数据库。统计对象与认证文件分开，历史无法可靠归属时保留为“未关联”；次数表示上游执行次数。总览查询与筛选项维护已合并优化，不新增采集服务。升级前的数据库备份、统计口径及回退限制见[凭据分析维护说明](insights/CREDENTIAL_ANALYTICS.md)。

用量筛选、价格模型选择和凭据模型选择统一使用页面主题弹层；深色界面不再依赖浏览器原生候选菜单。插件筛选框对齐及提供商品牌悬停反馈保留现有玻璃风格。

需要排查 Codex 链路时，可参考[可选传输诊断补丁](patches/codex-transport-trace/README.md)。默认构建仍使用校验过的官方后端，诊断补丁需要单独编译和启用，不自动部署。

需要按客户端 API 密钥限定可用上游凭证时，参见[凭证范围补丁](patches/api-key-credential-scopes/README.md)。

网络问题的测量口径、匿名案例和日志判读见[CPA 网络排查](docs/NETWORK_TROUBLESHOOTING.md)；链式代理、主备选择、变更验收和回退边界见[VPS 节点接入与运维](docs/PROXY_OPERATIONS.md)。共享文档保留通用方法和占位示例，实例原稿与完整运行配置留在私有运维目录。

- 此仓库中的 Compose 仅发布宿主127.0.0.1:18318，通过SSH转发访问。管理API继续要求密钥。
- 密钥、真实配置、OAuth、代理订阅、日志、SQLite与备份均属于私有运行数据，不进Git。
- 插件测试消耗模型额度，不在CI或部署时自动运行真实测试。
- 私人主题版本不会自行跟进上游。商店手动更新可能覆盖主题；非纯数字版本也可能产生误导的更新提示。
- 浏览器承担动画/GPU开销，VPS规格不能代替实际客户端性能验收。
- 保留有价值的单元/回归测试；已排除个人录屏、Trace、临时诊断工具和编译器缓存。

请先阅读[GitHub发布清单](docs/PUBLISHING.md)和[上游与许可证](docs/UPSTREAM.md)。不会因为源码可见就自动取得所有组件的额外许可。
