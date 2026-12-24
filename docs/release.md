## PSASP Powerflow v2.2.0

[安装与更新](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.2.0/docs/install.md) · [变更记录](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.2.0/CHANGELOG.md) · [Windows 现场验收](https://github.com/1837620622/psasp-powerflow-skill/blob/v2.2.0/docs/verification.md)

### 运行目录与临时文件

新任务目录以用途开头，不加日期。按工具返回的 `run` 找到本次结果，时间查 `manifest.json` 中的 `utc`。自行编写的脚本若按旧格式搜索目录，请改为直接使用返回的路径。既有目录无需改名。

原生求解和实机取图子进程使用独立临时目录。退出或超时后尝试清理，只处理本次创建的缓存。保留工程 `Temp`、`native-temp`、图纸、计算结果、日志和备份。PSASP 的 `native-run.json` 会记录清理状态。

### 修复与升级

- 启动新一轮本机确认时撤销同一请求尚未使用的旧凭据。取消确认后，示例命令停止执行。
- MCP 按运行类型读取截图或原生 PNG，避免混用。CLI 和本机确认使用同一套参数检查。大表核对复用已解码的文本。
- v2.1 用户可运行 `04-update.cmd` 或 `sh 04-update.sh`。CC Switch 用户先更新仓库里的技能，再同步本机运行环境。
- 已获授权用户也可下载 `psasp-powerflow-skill-v2.2.0.zip`，核对 `SHA256SUMS.txt` 后解压。手动安装时可选 `PSASP_REGISTER_MCP=1`。默认按需运行。

自动检查覆盖合成数据、安装、自检、CLI、MCP、目录命名和清理边界。未启动厂商软件。PSASP 7.4.1 的真实求解、窗口截图和图纸仍需现场验收。
