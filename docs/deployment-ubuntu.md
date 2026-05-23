# Ubuntu 部署说明

本文档说明如何将本项目部署到 Ubuntu 服务器，并使用 `systemd` 持续运行。

## 当前默认目标

- SSH 别名：

```bash
azure
```

- 项目目录：

```bash
~/git/health_sync
```

## Ubuntu 运行模型

- 使用 `systemd` 执行定时同步
- 使用 `logrotate` 控制日志体积
- 服务名：

```bash
health-sync-onelap.service
```

- 定时器名：

```bash
health-sync-onelap.timer
```

- 日志轮转配置：

```bash
/etc/logrotate.d/health-sync-onelap
```

## 首次部署建议

建议部署以下内容：

- 项目源码
- `.sync_accounts.json`
- `.strava_tokens/`
- `.onelap_sync_state.json`

这样可以避免首次部署后重复触发 OAuth 或重复同步旧记录。

但在项目进入稳定运行后，默认不应在每次部署时都覆盖远端 `.onelap_sync_state.json`。生产 state 应尽量以 Ubuntu 侧为准。

## 安装命令

在远端项目目录执行：

```bash
./install_onelap_sync_systemd.sh
```

安装脚本会同时完成两件事：

- 安装 `systemd timer`
- 安装日志轮转规则，按天切分并保留最近 7 份日志

卸载命令：

```bash
./uninstall_onelap_sync_systemd.sh
```

## 常用排查命令

查看 timer 状态：

```bash
systemctl status health-sync-onelap.timer --no-pager
```

查看 timer 触发计划：

```bash
systemctl list-timers health-sync-onelap.timer --all --no-pager
```

查看服务日志：

```bash
journalctl -u health-sync-onelap.service -n 100 --no-pager
```

如果 `journalctl` 里只看到服务失败但看不到具体 Python 异常，继续查看项目 stderr：

```bash
cd ~/git/health_sync
tail -n 100 .onelap_sync.stderr.log
```

查看项目日志：

```bash
cd ~/git/health_sync
tail -f .onelap_sync.stdout.log
tail -f .onelap_sync.stderr.log
tail -f .onelap_sync.log
```

手动触发日志轮转：

```bash
sudo logrotate -f /etc/logrotate.d/health-sync-onelap
```

## 当前协作约定

- 平时继续在本地开发
- 需要上线或验证长期运行时，再部署到 Ubuntu
- 当用户说“部署到 Ubuntu”时，默认就是部署到本文件记录的目标机
- 默认部署代码，不覆盖远端生产 state
- 如果状态结构升级，应通过脚本自动迁移，并在迁移前备份旧 state
- 如果 OneLap 详情接口中的 `durl` 失效，不要只盯 `durl` 本身，当前项目应优先使用带鉴权的 `fit_content/{base64(fitUrl)}` 下载链路
