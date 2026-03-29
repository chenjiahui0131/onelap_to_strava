# AGENTS

本文件用于约定本项目的人机协作方式，帮助后续开发保持一致、顺滑、可持续。

## 协作默认规则

- 默认在本地仓库进行功能开发、调试与重构。
- 除非用户明确要求，否则不要直接在 Ubuntu 服务器上做功能开发。
- 本地优先完成代码修改与验证，确认后再部署到远端。

## 默认部署目标

- 当用户说“部署到 Ubuntu”时，默认部署到下面这台服务器：

```bash
ssh azure
```

- 服务器上的项目目录固定为：

```bash
~/git/health_sync
```

## 运行方式约定

- 本地环境：
  - 用于开发、调试、验证新功能
  - 可以保留本地配置和临时文件
- Ubuntu 环境：
  - 用于稳定运行定时同步任务
  - 使用 `systemd` 进行调度

## 部署时的默认动作

当执行“部署到 Ubuntu”时，默认包含以下动作：

1. 将当前本地项目同步到 `azure:~/git/health_sync/`
2. 按需同步本地运行态文件：
   - `.sync_accounts.json`
   - `.strava_tokens/`
   - `.onelap_sync_state.json`
3. 在远端执行基础校验
4. 安装或刷新 `systemd` 定时任务
5. 检查服务状态与日志

默认情况下不要用本地测试状态覆盖 Ubuntu 上的生产状态，除非用户明确要求进行状态迁移或修复。

## 文档入口

- 项目说明见 [`README.md`](./README.md)
- 开发协作流程见 [`docs/workflow.md`](./docs/workflow.md)
- Ubuntu 部署说明见 [`docs/deployment-ubuntu.md`](./docs/deployment-ubuntu.md)
- 新增账号流程见 [`docs/add-account.md`](./docs/add-account.md)

## 文档维护原则

- 优先使用中文撰写项目文档。
- `AGENTS.md` 只保留稳定、全局性的协作约定。
- 具体操作步骤、部署细节、排障方法放到 `docs/`。
- 未来新增功能时，若影响协作方式或部署方式，应同步更新文档。
- 若状态文件结构发生变化，应采用“版本化 + 自动迁移 + 备份”的方式演进。
- 文档中不要记录真实账号、密码、token 或临时导入用的敏感文件内容。
- 对于被 Strava 明确拒绝的记录，默认视为永久失败，不应重复上传。
