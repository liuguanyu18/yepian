# 独立部署工具

支持范围：联网环境下的 Ubuntu Server 22.04/24.04 LTS x86_64，以及 Windows 10/11/Server x86_64。

1. 复制 `config/deployment.example.env` 为 `config/deployment.env`；
2. 填写部署者自己的地址、账户、端口、模型地址和密钥；
3. Linux 依次执行 `linux/check.sh`、`linux/install.sh`、`linux/verify.sh`；
4. Windows 依次执行 `windows/check.ps1`、`windows/install.ps1`、`windows/start.ps1`、`windows/verify.ps1`。

脚本不会使用交付方的服务器、账户或开发路径。完整步骤和网络说明见 `docs/工程师接入README.md`。

