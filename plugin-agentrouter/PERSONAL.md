# CPA Personal 的 AR 接入组件

上游为 https://github.com/UangSC/cpa-agentrouter-continuity ，基准提交为 `f5ff7041b7166d362518dc21f31fb311204e213f`，源码插件版本 0.6.1。私人版本为 0.6.1-personal.1，保留上游与第三方 MIT 声明。

组件放在 CPA Personal 的 `plugin-agentrouter/` 下，作为独立动态库构建。插件 ID、管理接口、凭据 type 和会话状态文件名继续使用上游标识。菜单显示“AR 接入”。

`web/personal.css` 提供 Personal 的明暗配色、玻璃概要卡、输入框、表格和浮层样式。`web/personal.js` 同步同源宿主主题，提供单选下拉框的键盘交互和顶层菜单。独立打开时使用本地回退配色。原有 select 保留为业务状态来源，选中后派发 input/change 事件。

构建需要 Go 与 C 工具链，启用 CGO，以 `./cmd/ar-continuity` 为入口，使用 c-shared 输出 `cpa-agentrouter-continuity-v0.6.1-personal.1.so`。网页由 Go embed 打入共享库。修改页面后需要重新构建并热加载新版本文件。

先核对目标机 CPU、libc、插件 ABI 和工作目录。在可写的插件扫描目录内放入版本化文件，并仅为该插件设置 enabled 和 store.version/release-tag。安装前保留目标配置、既有插件及会话状态。不要原地覆盖已经加载的共享库。

AR 地址固定为 `https://agentrouter.org/v1`。运行时 AR Key 通过管理界面配置，源代码和构建包不包含任何运行时密钥。模型前缀初次建议使用 `ar`，使用户能明确选择该插件模型。

本轮按用户要求在 VPS 验证。编译可复用已有工具链，实际动态库加载、管理资源、模拟上游回归及正式页面核验在服务器或已部署服务上完成。真实 AR 首轮、续聊和工具调用需要用户的运行时 Key。
