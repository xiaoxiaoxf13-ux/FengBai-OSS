# 🍁 枫白工作台 · FengBai

在一台电脑上发布 Python 项目，多台执行机分别签收、授权和运行。可重放的任务遇到受支持的异常时，由**出错的那台电脑**调用模型生成修复，验证后从断点续跑。主控可以独立复测，再把通过验收的版本分发给原来的设备。

**v0.2.0-alpha.1**　·　Windows　·　Python 3.10+　·　[MIT](LICENSE)

![枫白工作台](docs/workbench.png)

## 先在一台电脑上试用

1. 安装 Python，确认终端能执行 `python --version`。解压后双击 **启动工作台.cmd**，打开 [本机工作台](http://127.0.0.1:18776/)。
2. 想体验实际模型修复，进入 **AI 自修复**，按下节配置模型并导入示例。单台电脑可同时承担执行与验收。
3. 暂时不接模型，可以在「使用指南」底部选择 **运行故障演示**，查看差异并点击 **应用示例修复并续跑**。此入口使用预置补丁，离线演示两批数据如何复用。
4. 用完双击 **停止工作台.cmd**。关闭浏览器不会停止服务。

基础功能只用 Python 标准库。AI 功能需可用的模型入口。仅开启同步监听的主控需额外安装 `cryptography>=42`。下文命令均在项目根目录的 PowerShell 中执行。

## 让执行机调用 AI 修复

### 选择模型

**Codex CLI**　先在执行机安装并登录 Codex CLI，确认 `codex exec --help` 可用。在「AI 自修复」中启用本机 Codex，设置只对当前服务进程生效。也可以在启动前设置 `$env:FENGBAI_AI = 'codex'`，可选用 `FENGBAI_AI_MODEL` 指定模型。调用采用临时目录、只读模式和独立会话，忽略用户的 CLI 配置文件。

**OpenAI 兼容接口**　用服务商实际地址与模型名替换下例。如服务需要 Bearer 密钥，通过本机环境变量 `FENGBAI_AI_KEY` 提供，不要写进项目文件。仅回环地址允许 HTTP，其他地址须使用 HTTPS。填写完整接口路径，不带查询参数。

```powershell
python fengbai.py stop
$env:FENGBAI_AI = 'openai'
$env:FENGBAI_AI_URL = 'http://127.0.0.1:8000/v1/chat/completions'
$env:FENGBAI_AI_MODEL = '你的模型名'
python fengbai.py start --open
```

环境变量在启动时生效，修改后用同一个终端重启服务。默认关闭 AI。模型请求包含异常类型、行号、报错行、`transform` 函数源码与字段映射，验收时还会包含候选修改。请先确认这些内容允许发给所选模型。调用可能产生费用。

### 跑通一次修复与验收

1. 在「AI 自修复」导入 [分批库存汇总示例](examples/repair_project/)，也可以运行 `python fengbai.py sample` 后刷新。导入只保存本机版本。
2. 在「任务中心」运行 **分批库存汇总 · AI 修复示例**。新版数据用 `units`，旧逻辑读取 `quantity`，触发 `KeyError`。执行机向模型请求单行修改。
3. 查看运行记录。成功时应看到测试通过、复用 2 步、完成 3 步，业务校验确认两批库存合计 20。模型不可用、修改越界或测试失败都会停止，不会套用离线补丁。
4. 在主控查看修复回执，选择手动复测并发布，或在配置主控模型后开启自动验收并发布。主控会从原版本独立复测，已启用模型时也会请求独立的 AI 审查。自动验收会处理已有的待验收回执，启动前设置 `FENGBAI_AUTO_PUBLISH=1` 可默认开启。
5. 确认出现新版本，再运行修复版。已修正的字段应直接通过。**续跑成功与新版本发布是两个状态**。发布生成新的项目快照，原始源码目录保持不变。

![故障现场与修复差异](docs/repair.png)

## 在局域网同步到其他电脑

![主控看到设备签收修复版及再次运行的回执](docs/devices.png)

两端安装同一版工作台。每台电脑只在本机管理任务。首次联调请只在主控导入示例，避免执行机已有同一项目编号的本地副本。

1. **主控开启同步。** 执行 `python -m pip install -r requirements-sync.txt`。在「同步中心」选择主控本机的私有 IPv4 地址和一个未占用的同步端口，开启 HTTPS 监听。管理页面仍只监听回环地址。仅允许可信设备访问同步端口。
2. **配对。** 主控生成一次性配对码，5 分钟内有效。在执行机的「同步中心」选择连接主控，填入完整 HTTPS 地址、证书指纹、配对码和设备名称。通过可信渠道核对指纹。每台设备使用新的配对码。
3. **发布和签收。** 主控核对项目、版本、文件列表及目标设备后发布。执行机主动拉取并检查包与依赖，主控显示每台设备的签收状态。离线设备重连后会拉取仍分配给它的版本。
4. **在执行机授权。** 核对签收版本后，点击 **授权此版本**，再到「任务中心」运行或设置每日计划。签收不会自动执行。需要自修复时，在执行机上也配置模型。
5. **更新与回滚。** 修复版验收通过后，主控向仍在原版本分发范围内的有效设备推送更新。回滚时从历史版本生成一个新版本，再选择设备发布。执行机收到新版本后需重新授权并确认计划。

主控撤销设备会阻止后续同步，执行机已保存的代码、授权和计划仍需在该机管理。同步监听配置会保留，不再使用时请在「同步中心」停止监听。重新配对会取得新设备身份，不能覆盖旧身份下的同编号项目。换绑前请备份数据并选用新的数据目录。

**只有一台电脑时**，可在第二个 PowerShell 窗口启动独立执行机。先在主控用 `127.0.0.1` 和单独的同步端口开启监听，再按上面的配对流程操作。用此窗口管理第二个实例，避免混用端口和数据目录。

```powershell
$env:FENGBAI_HOME = Join-Path $env:LOCALAPPDATA 'FengBai-Worker'
$env:FENGBAI_PORT = '18778'
python fengbai.py start --open
```

## 接入自己的代码

| 用途 | 入口 | 运行方式 |
|---|---|---|
| 本机单脚本 | `python fengbai.py add ".\examples\hello.py" --name "我的第一个任务"` | 只登记，不执行。也可把可信的 `.py` 拖到 **添加任务.cmd** |
| 可分发的 Python 项目 | `python fengbai.py project ".\你的项目目录"` | 默认 `once`，每次只执行一次，不自动修改或续跑 |
| 允许 AI 修复的项目 | 同上，在清单中启用 `replay` | 仅用于可重放的采集和纯计算，参照[示例清单](examples/repair_project/project.json) |

项目根目录需有 `project.json`，包含唯一 UUID 格式的 `id`、`name` 和 Python 入口 `entry`。不同项目使用不同编号，同项目更新保留编号。发布前检查源码与测试，不要包含凭据、客户数据或日志。项目包最多 500 个文件，压缩前后均不超过 4 MiB。依赖需各机预装，`requirements.txt` 可按行填写包名或 `包名==版本`。

启用 `replay` 时，参照示例的 [collect 与 transform](examples/repair_project/modules/job.py)、[结果校验](examples/repair_project/validation.py) 和 [测试](examples/repair_project/tests/test_job.py)。以 `ctx.step` 保存可序列化的采集结果。只允许修改 `transform` 的报错行，将一个未定义变量改成已有参数，或按清单中的 `fields` 映射修正一个读取字段。工作台验证修改并跑项目测试，最多续跑一次。发消息、写库、上架等可能产生副作用的任务请使用 `once`。

受管模式直接调用 `modules/job.py` 的 `collect(ctx)`、`transform(inputs)` 和 `validation.py` 的 `validate(inputs, result)`，不会额外执行 `main.py`。运行目录会保留采集输入与步骤结果，请使用不含敏感信息的 JSON 数据。不同机器上的工作台、代码、模型连接与运行目录相互独立。

- **单脚本管理**　`python fengbai.py list` 查看编号，用 `python fengbai.py remove 任务编号` 撤销后续运行授权。单脚本工作目录为脚本所在目录，超时 300 秒。仅校验入口文件，入口修改后需要重新登记并设置计划。
- **每日计划**　按执行机本地时间触发，每项每天最多触发一次。设置当分钟可能立即执行，任务正忙或服务关闭期间错过的计划不会补跑。工作台不会配置系统开机启动。
- **运行历史**　可按任务和状态筛选，导出当前页 JSON。普通脚本退出码为 0 只表示进程正常结束。请在脚本内独立核对业务结果，失败时返回非零退出码。

## 服务与数据

```powershell
python fengbai.py start
python fengbai.py status
python fengbai.py stop
```

`status` 显示地址和数据目录。前台调试用 `python fengbai.py serve`。工作台面向可信的单用户电脑，请勿将管理页面转发到公网。代码与测试以当前操作系统用户权限运行，独立工作目录不提供系统级沙箱。

Windows 默认数据目录为 `%LOCALAPPDATA%\FengBai-Preview`。请勿上传或复制整个数据目录给其他设备。

| 位置 | 用途 |
|---|---|
| `workbench.sqlite3`、`jobs.sqlite3` | 运行记录、每日计划、脚本路径与授权摘要 |
| `projects.sqlite3`、`releases/`、`private/sync/` | 项目版本、分发状态、回执、同步凭据与证书 |
| `runs/<运行编号>/` | 步骤结果、运行副本或 `output.log`。脚本输出上限 128 KiB，可能含敏感信息 |
| `accounts.sqlite3` | 可选本机加密账号库，不随项目同步。主密码至少 12 个字符，遗忘后无法恢复。离开账号页或闲置 5 分钟后锁定 |

## 测试与打包

```powershell
python -B -X utf8 -m unittest discover -s tests -v
python -B -X utf8 tools/package_release.py
```

多机 HTTPS 测试需先安装 `requirements-sync.txt` 中的依赖。打包脚本依据文件清单生成 `dist/` 下的 ZIP 与 SHA-256 校验文件。

[项目执行与验收](project_runs.py) · [修复规则](managed.py) · [模型接口](model_provider.py) · [多机同步](sync_center.py) · [调度记录](workbench.py) · [网页界面](web/)
