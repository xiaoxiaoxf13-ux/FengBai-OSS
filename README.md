# 🍁 枫白 · FengBai

**让你的 Python 脚本学会自己修复。**

接口变了，字段改了，数字变成字符串了，或者 `.get("old", 0)` 悄无声息算成了 0——枫白会自动提取**脱敏类型骨架（不发送采集原始值）**交给大模型推理修复，验证通过后直接从断点续跑，还能一键生成可分享的脱敏战报图。

**v0.3.0-alpha.1**　·　Windows / Python 3.10+　·　零基础依赖　·　[MIT](LICENSE)

![枫白工作台](docs/workbench.png)

## 3 分钟跑通第一次真 AI 自愈

1. 双击 **启动工作台.cmd**，打开 [本机工作台](http://127.0.0.1:18776/)。
2. 在首页点击 **配置 AI 模型**（不用切命令行设环境变量），一键选择 **DeepSeek / SiliconFlow / OpenAI / 本地 Ollama / Codex CLI**，填好后点击 **测试连接** → **保存并启用**。API Key 使用 Windows DPAPI 加密保存在本机。
3. 在首页 **「故意搞坏它 · AI 现场自愈靶场」** 选一个场景（字段改名 / 层级加深 / 数字变字符串 / 静默归零断言拦截），也可以随便编辑模拟 JSON，点击 **运行真实 AI 自愈**。
4. 看 AI 如何只基于右侧的 **脱敏骨架预览** 现场推理修复、复用采集快照、通过断言校验，然后点击 **导出脱敏战报图** 生成分享图。

> 暂时不接模型？可以前往 **「使用指南」** 底部体验完全离线的预置补丁演示。

## 15 行代码接入自己的脚本（单文件装饰器）

不需要手建 `project.json`、也不需要建 `tests/` 目录。给函数加上 `@step`、`@healable`、`@validate`，直接拖到 **添加任务.cmd**（或运行 `python fengbai.py add 脚本.py`）即可：

```python
from fengbai_sdk import step, healable, validate

@step
def fetch_batches():
    return [{"batch": "A", "count": 7}, {"batch": "B", "units": 13}]

@healable
def summarize(rows):
    return sum(r["quantity"] if "quantity" in r else r["count"] for r in rows)

@validate
def check(rows, result):
    assert len(rows) == 2 and result > 0
```

- **纯静态 AST 检查**：识别装饰器与缺失依赖时不 `import`、不执行你的脚本；也可以在工作台「任务中心 → 接入脚本 / 依赖体检」里粘贴代码直接体检。
- **静默故障也能自愈**：即使代码用了 `row.get("quantity", 0)` 没抛异常，只要 `@validate` 的 `assert` 断言失败，同样会触发 AI 自愈。
- **修复生成器表达式**：支持 `sum(r["quantity"] for r in rows)` 等 `<genexpr>` 内层堆栈精准定位。

![故障现场与修复差异](docs/repair.png)

## 脱敏边界与隐私说明

发送给大模型的修复上下文 **不发送 `inputs.json` 中的采集原始值**（请仍确认你自己的 `transform` 函数源码不含硬编码敏感常量）：

- 工作台自动把 `inputs.json` 压缩为抽象结构骨架（如 `[{"schema": "int", "stock": {"units": "num_str"}}]`），长数字或 `customer_*` / `order_*` 等动态键名会被折叠为 `<dynamic_key>`。
- 业务校验摘要仅提取 `validate` 函数结构，字符串字面量与业务数值常量（如 `78431`）会被脱敏替换，且 `validate` 运行前会**重新从磁盘读取原始 `inputs.json`**，防止转换函数原地修改输入污染验收依据。
- 导出的 PNG / Markdown 自愈战报图完全在浏览器本地生成，默认勾选 **「分享脱敏模式」**，隐藏项目名、设备名，并屏蔽代码注释与引号内字面量。
- `model_provider` API Key 仅经 Windows DPAPI 加密存放在本机 `<FENGBAI_HOME>/private/ai_config.json`，并严格绑定原接口 URL（切换地址须重填密钥），不会出现在接口状态或项目包里。

## 进阶：多机局域网同步与不停机更新

![主控看到设备签收修复版及再次运行的回执](docs/devices.png)

1. **主控开启监听**：运行 `python -m pip install -r requirements-sync.txt`，在「同步中心」填写本机私有 IPv4 地址（如 `192.168.1.10`）和端口。
2. **三合一配对码**：主控一键生成 `fengbai://192.168.1.10:18777#<指纹>#<一次性口令>`，执行机粘贴一次自动填入地址、证书指纹和配对码（仍保留 TLS 指纹绑定与 5 分钟一次性限制）。
3. **不停机版本更新与可选自动热修**：
   - 新版本签收进入候选区时，**已授权旧版本的定时计划继续正常运行**，不会因未授权新版到达而凌晨断航。
   - 执行机离线期间产生的旧版运行回执会被主控归档保留，不会因主控发布了新版而丢失。
   - 针对受信任的纯 `transform()` 热修，执行机可按项目开启 **「纯转换自动热修」**，本机独立验证 AST 边界后自动切换运行。
4. **灵活定时调度**：支持每日定点（`09:00`）、多时间点（`09:00,14:00,21:00`）与固定间隔（每 `15m / 30m / 1h / 2h / 4h / 6h / 12h`）。

## 命令行与测试

```powershell
python fengbai.py start --open      # 启动并打开工作台
python fengbai.py add my_job.py     # 自动识别普通脚本或 @healable 单文件自愈脚本
python fengbai.py project .\dir     # 导入标准多文件项目（支持 .json/.yaml/.sql/.csv 等资源）
python fengbai.py status / stop

python -B -X utf8 -m unittest discover -s tests -v
python -B -X utf8 tools/package_release.py
```

[项目执行与验收](project_runs.py) · [修复引擎](managed.py) · [单文件装饰器 SDK](fengbai_sdk.py) · [互动自愈靶场](challenge.py) · [模型配置](model_provider.py) · [多机同步](sync_center.py)
