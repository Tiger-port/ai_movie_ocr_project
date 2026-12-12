# 视频/照片身份证智能识别与按 Excel 自动重命名工具（本地离线版）

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B-green.svg)](https://www.python.org/)
[![PaddleOCR](https://img.shields.io/badge/OCR-PaddleOCR-orange.svg)](https://github.com/PaddlePaddle/PaddleOCR)

专为**本地离线环境**设计的视频与照片身份证批处理工具。集成 **PaddleOCR GPU/CPU 自适应推理**、**GB 11643-1999 (MOD 11-2) 国标校验**、**Excel 闭环先验对齐**、**多帧时域加权投票**、**存证水印编号识别** 以及 **SQLite 断点续跑缓存**。零网络依赖、零云端 API 调用，全流程保护个人敏感信息。

提供 **Web 网页工作台（Flask）**、**交互式终端（Rich TUI）** 和 **命令行（CLI）** 三种使用方式，按需选择。

> **关于本项目**：本项目通过 **Vibe Coding** 实现。开发灵感源于在校期间协助拍摄与整理学籍照片的实际需求——面对成百上千份手持身份证视频/照片与名单核对、重命名的繁琐工作，于是动手做了这个本地离线工具。希望它也能帮到有类似批量整理需求的朋友！

---

## 核心特性

1. **视频与照片双模态识别**
   - 自动识别并分流常见视频格式（`.mp4` / `.mov` / `.avi` / `.mkv` / `.m4v` 等）与静态照片（`.jpg` / `.png` / `.webp` / `.bmp` / `.tif` 等）。
   - 视频采用**双阶段自适应抽帧**（低频粗筛 + 命中后脉冲细筛 + Laplacian 清晰度评估），兼顾吞吐速度与帧质量。
   - 多版本融合 OCR（小图放大 + CLAHE 对比度增强 + 双边滤波去噪），有效应对反光、覆膜与轻度模糊。

2. **工业级身份核验与闭环对齐**
   - **GB 11643-1999 校验码算法**：严格校验 18 位身份证加权模 11-2 与出生日期合法性。
   - **形近字定向纠错**：自动校正 `0/O`、`1/I`、`8/B`、`X/K` 等 OCR 高频混淆字符。
   - **Excel 闭环先验对齐**：与人员名单库比对（身份证号为主、姓名为辅），杜绝重名误判与盲猜。
   - **多帧时域融合投票**：综合清晰度、置信度与校验码，自动拦截“多张不同身份证同框”异常并分流至复核目录。

3. **本地 Web 网页工作台（推荐）**
   - **仪表盘与批处理**：一键导入媒体/格式转换、实时进度与日志监控、支持中途停止与断点续跑。
   - **分屏人工复核台**：左侧视频点播 / 关键帧降级预览，右侧快速检索名单并一键手动重命名归档。
   - **Excel 名单与缺失人员排查**：在线查看/上传/新增名单，一键对比并导出“名单中未出现人员”清单。
   - **存证编号识别工作台**：从带水印的存证照片中批量提取 32 位 Hex 存证编号、存证时间与单位信息，支持参考表校准与写入汇总 Excel。
   - **空闲自动关机**：支持通过环境变量 `IDLE_SHUTDOWN_MINUTES` 配置空闲超时自动退出（默认 30 分钟，设 `0` 禁用）。

4. **多项目隔离与灵活重命名引擎**
   - 每个批次在 `project/<项目名>/` 下独立存放 `input_videos/`、`output_videos/`、`review/`、`data/`、`logs/`、`cache/`，互不干扰。
   - 自由定制模板（如 `{index}{name}{id_tail}`、`{index}-{name}`）、序号补零位数（`3` / `4` / `original`）与身份证尾号位数。
   - 默认启用安全的**复制模式**，重名自动递增后缀（如 `001张三002X(1).mp4`），绝不覆盖原文件。

5. **隐私保护与硬件兼容**
   - 控制台日志与 `results.csv` 默认对身份证号脱敏（如 `1101**********002X`）。
   - 针对消费级显卡限制初始显存（默认 `gpu_mem=1500`）；若运行时缺少 CUDA/cuDNN 动态库，自动安全降级至 CPU 模式执行。

---

## 目录结构

```text
ai_movie_ocr_project/
├── main.py                         # 统一 CLI 入口（支持 --web / --tui / --project / --safety-level 等）
├── app.py                          # Rich 交互式终端 (TUI) 入口
├── web_main.py                     # Flask 本地 Web 网页版入口
├── setup_env.py                    # 跨平台环境/GPU/CUDA 体检与一键安装脚本（纯标准库）
├── install.bat / install.sh        # Windows / Linux 一键建环境与安装脚本
├── start_web.bat                   # Windows 双击启动 Web 工作台脚本
├── config.yaml                     # 全局默认配置文件
├── requirements.txt                # Python 依赖清单
├── LICENSE                         # MIT 开源协议
│
├── src/
│   ├── config/                     # dataclass 强类型配置加载与序列化
│   ├── project/                    # 多批次项目工作区管理
│   ├── video/                      # 视频解码、清晰度评估与双阶段抽帧
│   ├── ocr/                        # PaddleOCR 线程安全单例、图像增强与版面解析
│   ├── identity/                   # 国标校验、形近字纠错、Excel 名单、闭环匹配与多帧融合
│   ├── pipeline/                   # BatchVideoProcessor 批处理核心调度
│   ├── evidence/                   # 存证水印编号识别与汇总 Excel 写回
│   ├── database/                   # SQLite 任务状态与断点续跑缓存
│   ├── file_ops/                   # 模板渲染、序号补零与冲突消歧
│   ├── utils/                      # 首尾块 Fast-Hash、脱敏日志/CSV 与性能统计
│   ├── tui/                        # Rich 交互式终端界面
│   └── web/                        # Flask 应用工厂、状态管理、模块化 Blueprint 与前端模板
│       ├── app.py                  # Flask 应用工厂
│       ├── state.py                # Web 共享状态与空闲看门狗
│       ├── routes/                 # pages / projects_media / review_roster / results_system / evidence
│       ├── templates/              # Jinja2 页面模板
│       └── static/                 # CSS / JS 静态资源
│
└── tests/                          # 单元、Web 接口与端到端自动化测试套件
```

> 运行期产生的 `input_videos/`、`output_videos/`、`review/`、`data/`、`cache/`、`logs/`、`project/` 均已加入 `.gitignore`，避免个人敏感数据误提交至代码仓库。

---

## 快速开始

### 1. 一键环境检测与安装（推荐）

本项目内置零依赖的环境体检与 CUDA/依赖一键安装脚本（支持自动探测 NVIDIA 显卡，无需手动下载十几 GB 的完整 CUDA Toolkit，自动安装 pip 版 CUDA/cuDNN 运行时库）：

- **Windows 用户**：直接双击运行 `install.bat`（自动创建 `.venv` 并进入安装菜单），安装后双击 `start_web.bat` 即可启动。
- **Linux / macOS 用户**：运行 `bash install.sh`。
- **命令行方式**：

```bash
# 仅执行环境体检（检测 Python、显卡、CUDA/cuDNN 与全部依赖）
python setup_env.py --check

# 自动探测显卡并一键安装（有 NVIDIA 显卡自动装 GPU+CUDA 版，否则装 CPU 版）
python setup_env.py --install

# 强制指定 GPU 或 CPU 模式（默认使用清华 PyPI 镜像，加 --no-mirror 可直连官方源）
python setup_env.py --install --mode gpu
python setup_env.py --install --mode cpu
```

> 若手动安装，也可在 Python 3.10 ~ 3.12 虚拟环境中执行 `pip install -r requirements.txt`（纯 CPU 环境将 `paddlepaddle-gpu` 替换为 `paddlepaddle`）。
> Windows 若 CUDA/cuDNN 位于自定义目录，可通过环境变量 `CUDA_EXTRA_DLL_DIRS` 指定（多路径用 `;` 分隔）。

### 2. 启动 Web 网页工作台（推荐）

```bash
python web_main.py
# 或
python main.py --web
```

启动后自动打开浏览器访问 `http://127.0.0.1:5000`：
- `/` — 仪表盘、媒体导入、格式转换与一键批处理
- `/review` — 分屏人工复核与手动重命名
- `/roster` — Excel 名单管理与缺失人员导出
- `/evidence` — 存证照片编号识别与 Excel 汇总写回
- `/files` — 项目目录文件管理
- `/results` — 结果报表与近期日志
- `/settings` — 重命名模板与系统参数配置

### 3. 启动交互式终端（TUI）

```bash
python app.py
# 或无参数直接运行
python main.py
```

### 4. 命令行批处理模式（CLI）

```bash
# 新建独立批次项目（自动在 project/ 下创建目录与模板 list.xlsx）
python main.py --new-project "20260916_批次1"

# 运行指定批次项目（支持 --resume 断点续跑）
python main.py --project "20260916_批次1" --resume

# 自定义输入/名单/输出路径与重命名模板
python main.py --input "./videos" --excel "./list.xlsx" --output "./out" \
  --template "{index}-{name}-{id_tail}" --index-digits 3 --id-tail-digits 4

# 查看待人工复核任务列表
python main.py --review

# 移动模式（默认为安全的复制模式）
python main.py --move
```

---

## 配置说明

全局参数位于 [config.yaml](config.yaml)，涵盖抽帧间隔、清晰度阈值、GPU 显存限制、国标校验开关、匹配阈值、重命名模板及隐私脱敏选项。Web 端 `/settings` 页面修改后会自动写回配置文件。

常用环境变量：
- `FLASK_SECRET_KEY`：自定义 Web 会话密钥（未设置时启动自动随机生成）。
- `IDLE_SHUTDOWN_MINUTES`：Web 服务空闲自动退出分钟数（默认 `30`，设为 `0` 禁用）。
- `CUDA_EXTRA_DLL_DIRS`：Windows 下额外附加的 CUDA/cuDNN DLL 目录。

---

## 自动化测试

```bash
python -m pytest tests/ -v
```

测试套件使用独立临时目录运行，不依赖本地真实数据，覆盖身份证国标校验、形近字纠错、版面解析、Excel 加载、多帧融合、重命名消歧、视频/图片处理、Web 路由与端到端流水线。

---

## 隐私与免责声明

- 本工具设计为**完全本地离线运行**，不会向任何外部服务器上传视频、图像或身份信息。
- 请务必遵守当地个人隐私与数据安全相关法律法规，在合法授权范围内使用本工具。

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
