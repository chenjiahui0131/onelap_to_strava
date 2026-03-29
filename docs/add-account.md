# 添加账号流程

本文档约定后续新增同步账号的标准流程。

## 推荐输入格式

准备一个本地文本文件，例如 `account_info.txt`：

```text
OneLap账号: YOUR_ONELAP_USERNAME
OneLap密码：YOUR_ONELAP_PASSWORD
Strava Client ID: YOUR_STRAVA_CLIENT_ID
Strava Client Secret: YOUR_STRAVA_CLIENT_SECRET
```

## 标准步骤

1. 本地验证并写入 `.sync_accounts.json`

```bash
python3 add_sync_account.py account_info.txt
```

2. 本地完成一次 Strava OAuth 授权

```bash
python3 authorize_strava_account.py YOUR_ACCOUNT_NAME
```

3. 确认本地生成了对应 token 文件

```bash
ls .strava_tokens/
```

4. 需要上线时，再部署到 Ubuntu

说明：

- 默认先在本地完成加账号和授权
- 默认不要在未完成本地授权时就把新账号部署到 Ubuntu
- 像 `account_info.txt` 这种临时敏感文件，只用于本地导入；导入成功后应立即删除
- 这类临时敏感文件不应提交到 Git
- 部署到 Ubuntu 时，需要同步：
  - 代码
  - `.sync_accounts.json`
  - 新增账号对应的 `.strava_tokens/<account>.json`
- 除非明确需要，不要覆盖 Ubuntu 上现有的生产 state

## 设计原因

这样做有几个好处：

- OneLap 登录有效性可以先在本地验证
- Strava OAuth 更适合在本地浏览器完成
- 生产环境只接收已经验证过的配置和 token
- 后续新增账号时，不需要手工改 JSON，流程更稳定
- 临时明文凭据文件不会长期留在仓库里，安全性更好
