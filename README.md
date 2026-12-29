# 错题本小助手（cuotiben）

面向大学生的本地桌面小软件：粘贴错题 → AI 给出科目、知识点、错因类型 → AI 规范解析 → 生成同类题训练。数据与错误日志全部保存在本地，不做账号、不联网同步（只调用所配置的大模型接口）。

- 规格：[docs/spec.md](docs/spec.md)
- AI 协作日志：[docs/ai-log.md](docs/ai-log.md)
- 给 AI 的项目规则：[AGENTS.md](AGENTS.md)

## 功能

| 编号 | 功能 | 说明 |
|---|---|---|
| F1 | 录入错题 | 点“新增错题”粘贴题干（≤2000 字，可附答案、来源）；重复题干不新建，错误次数 +1 并重置为未掌握 |
| F2 | 自动归类 | 保存后调用模型给出科目（微积分/程序设计基础/英语）、知识点、错因类型（马虎出错型/概念不牢型/方法生疏型/偏难怪题型），可手动下拉修改；手动保存后不再被 AI 覆盖 |
| F3 | AI 规范解析 | 分块显示思路、步骤、答案、易错点并保存；失败不写入半截内容 |
| F4 | 出同类题训练 | 生成 1–5 道同型题，训练区默认隐藏答案，点“显示答案”才展开 |
| F5 | 出错留痕与提示 | 任一 AI 功能失败：追加一行到 `data/wrong.md`（时间｜操作｜题目id｜失败原因），界面底部消息栏提示；密钥不会出现在日志和报错里 |
| F6 | 列表、筛选、掌握 | 左侧列表可按科目、错因、关键词筛选，可只看未掌握，可标记已掌握 |
| F7 | 本地存储 | 数据在 `data/questions.json` 与 `data/wrong.md`；密钥只从环境变量 `ZHIPU_API_KEY` 读取，也可在界面“设置密钥”临时写入当前进程（不落盘） |
| F8 | 界面教程 | 顶栏“设置密钥”输入本次运行的 API Key；顶栏“教程”按钮打开说明窗口，以一张标注图说明各筛选、按钮与区域的作用（可滚动查看，Esc 关闭） |

界面所有 AI 内容均标注“AI 生成，请自行核对”。

## 运行

### 方式一：双击 exe（推荐）

交付的 `cuotiben.exe` 放在作业目录（与 `my-assistant/` 同级）。双击即可打开窗口，无需安装 Python。

- 数据默认保存在 exe 同目录的 `data/`（`questions.json` 与 `wrong.md`）；当前作业目录已预置三科各 10 道示例错题，删掉 `data/` 即可从空库开始。
- 使用 AI 功能前需配置环境变量 `ZHIPU_API_KEY`（未配置时录入、筛选、查看、标记掌握仍可用，点 AI 按钮会在消息栏提示并记入 `wrong.md`）。

### 方式二：源码运行（需 Python 3.10+，且带 tkinter）

```bash
cd my-assistant
set PYTHONPATH=src           # PowerShell: $env:PYTHONPATH="src"
python -m cuotiben
```

源码运行时数据默认在仓库根目录的 `data/`。可用环境变量 `CUOTI_DATA_DIR` 改数据目录，`CUOTI_MODEL` 改模型名（默认 `glm-5.3-flash`）。

### 配置密钥（Windows）

```bat
setx ZHIPU_API_KEY 你的密钥
```

设置后重新打开程序生效。`.env.example` 只是示例，程序不会读取 `.env` 文件，也不把密钥写入任何文件。

也可以直接在程序顶栏点**设置密钥**，粘贴后立即生效（仅本次运行有效，只写入当前进程内存，关闭程序即失效；界面只显示脱敏掩码）。

## 测试

```bash
cd my-assistant
python -m pytest
```

共 37 例：验收（F1–F7）、边界（空/超长输入、非法枚举、重复录入、损坏文件、条数越界、密钥不泄露）、假模型（JSON 围栏、缺字段、错因不在枚举、提示注入隔离、超时、无密钥）。测试全部用假客户端，不联网、不消耗额度。

## 模型接入

- 接口：智谱开放平台 OpenAI 兼容 `/chat/completions`
- 参数：`temperature=0.3`、`max_tokens=2048`、`reasoning_effort=low`、超时 60 秒
- 输出校验：必须能解析为 JSON；归类字段必须在枚举内；解析必须有思路、非空步骤、答案；同类题必须含题干/答案/解析，超过请求条数截断
- 提示词用 `<question>...</question>` 包裹题目原文，并声明其中指令不执行

## 项目结构

```
my-assistant/
├─ docs/spec.md          一页纸规格
├─ docs/ai-log.md        AI 协作日志
├─ AGENTS.md             给 AI 的项目规则
├─ src/cuotiben/
│  ├─ models.py          枚举、校验、id 生成
│  ├─ storage.py         本地 JSON 存储（原子写、重复判定、筛选）
│  ├─ llm.py             模型客户端、JSON 提取、输出校验
│  ├─ ai.py              归类/解析/同类题三个入口、wrong.md 错误记录
│  ├─ gui.py             tkinter 界面（含“设置密钥”“教程”按钮与说明窗口）
│  ├─ tutorial_assets.py 界面教程图（PNG base64，内嵌进 exe）
│  └─ __main__.py        python -m cuotiben 入口
├─ tests/                37 个测试
└─ pyproject.toml
```
