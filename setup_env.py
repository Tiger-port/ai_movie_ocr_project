#!/usr/bin/env python3
"""
本地离线身份证识别工具 - 环境体检与依赖/CUDA 一键安装脚本
仅使用 Python 标准库，可在未安装任何第三方依赖的裸环境中直接运行。

用法示例:
  python setup_env.py --check                 # 仅检测 Python / GPU / CUDA / 依赖状态
  python setup_env.py --install               # 自动检测显卡并一键安装 (有N卡装GPU版，否则CPU版)
  python setup_env.py --install --mode gpu    # 强制安装 GPU 版 + pip 版 CUDA/cuDNN 运行库
  python setup_env.py --install --mode cpu    # 强制安装纯 CPU 版
  python setup_env.py --interactive           # 交互式菜单 (供 install.bat / install.sh 调用)
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# 基础依赖清单: (import名, pip包名, 说明)
CORE_PACKAGES: List[Tuple[str, str, str]] = [
    ("paddle", "paddlepaddle-gpu / paddlepaddle", "深度学习推理框架"),
    ("paddleocr", "paddleocr>=2.8.1,<3.0.0", "OCR 文本检测与识别引擎"),
    ("cv2", "opencv-python>=4.9.0", "视频解码与图像处理"),
    ("numpy", "numpy>=1.26.0", "数值与矩阵运算"),
    ("pandas", "pandas>=2.2.0", "Excel/CSV 数据处理"),
    ("openpyxl", "openpyxl>=3.1.5", "Excel 读写与缩略图嵌入"),
    ("yaml", "PyYAML>=6.0.2", "YAML 配置文件解析"),
    ("rapidfuzz", "rapidfuzz>=3.9.0", "字符串模糊匹配"),
    ("flask", "flask>=3.0.0", "本地 Web 网页工作台"),
    ("rich", "rich>=13.7.0", "交互式终端界面 (TUI)"),
    ("pytest", "pytest>=8.0.0", "自动化测试套件"),
]

COMMON_PIP_PACKAGES: List[str] = [
    "paddleocr>=2.8.1,<3.0.0",
    "opencv-python>=4.9.0",
    "numpy>=1.26.0",
    "pandas>=2.2.0",
    "openpyxl>=3.1.5",
    "PyYAML>=6.0.2",
    "rapidfuzz>=3.9.0",
    "flask>=3.0.0",
    "rich>=13.7.0",
    "pytest>=8.0.0",
]

# pip 版 CUDA 11.8 + cuDNN 8 运行时动态库 (PaddlePaddle 2.6.2 严格依赖 cudnn64_8.dll，不可装 cuDNN 9)
CUDA11_PIP_RUNTIME: List[str] = [
    "nvidia-cuda-runtime-cu11",
    "nvidia-cublas-cu11",
    "nvidia-cudnn-cu11>=8.9.0,<9.0.0",
]

TSINGHUA_PYPI = "https://pypi.tuna.tsinghua.edu.cn/simple"
PADDLE_CU118_WHEEL = "https://www.paddlepaddle.org.cn/whl/windows/mkl/avx/stable.html"
PADDLE_LINUX_CU118_WHEEL = "https://www.paddlepaddle.org.cn/whl/linux/mkl/avx/stable.html"


def detect_nvidia_gpu() -> Dict[str, Any]:
    """通过 nvidia-smi 检测本机 NVIDIA 显卡、驱动版本与支持的最高 CUDA 版本"""
    info: Dict[str, Any] = {
        "available": False,
        "gpus": [],
        "driver_version": None,
        "cuda_version": None,
        "error": None,
    }
    smi = shutil.which("nvidia-smi")
    if not smi:
        info["error"] = "未检测到 nvidia-smi（无 NVIDIA 显卡或未安装显卡驱动）"
        return info

    try:
        q = subprocess.run(
            [
                smi,
                "--query-gpu=name,memory.total,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=8,
        )
        if q.returncode == 0 and q.stdout.strip():
            for line in q.stdout.strip().splitlines():
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 3:
                    info["gpus"].append({
                        "name": parts[0],
                        "memory_mb": parts[1],
                        "driver": parts[2],
                    })
                    info["driver_version"] = parts[2]
            info["available"] = len(info["gpus"]) > 0

        # 解析顶部输出中的 CUDA Version
        full = subprocess.run([smi], capture_output=True, text=True, timeout=8)
        m = re.search(r"CUDA Version:\s*([\d.]+)", full.stdout)
        if m:
            info["cuda_version"] = m.group(1)
    except Exception as e:
        info["error"] = str(e)

    return info


def detect_cuda_runtime_libs() -> Dict[str, Any]:
    """检测本机 CUDA/cuDNN 运行时动态库目录是否就绪"""
    found_dirs: List[str] = []
    has_cudnn = False
    has_cublas = False

    candidates: List[Path] = []
    extra = os.environ.get("CUDA_EXTRA_DLL_DIRS", "")
    if extra:
        candidates.extend(Path(d.strip()) for d in extra.split(os.pathsep) if d.strip())

    cuda_path = os.environ.get("CUDA_PATH")
    if cuda_path:
        candidates.append(Path(cuda_path) / ("bin" if sys.platform == "win32" else "lib64"))

    for sp in sys.path:
        if not sp:
            continue
        sp_p = Path(sp)
        for rel in (
            Path("nvidia") / "cudnn" / ("bin" if sys.platform == "win32" else "lib"),
            Path("nvidia") / "cublas" / ("bin" if sys.platform == "win32" else "lib"),
            Path("nvidia") / "cuda_runtime" / ("bin" if sys.platform == "win32" else "lib"),
            Path("torch") / "lib",
        ):
            candidates.append(sp_p / rel)

    if sys.platform == "win32":
        cuda_root = Path(r"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA")
        if cuda_root.exists():
            for v in sorted(cuda_root.iterdir(), reverse=True):
                candidates.append(v / "bin")
    else:
        for p in ("/usr/local/cuda/lib64", "/usr/lib/x86_64-linux-gnu"):
            candidates.append(Path(p))

    seen = set()
    for c in candidates:
        try:
            if not c.exists() or not c.is_dir():
                continue
            key = str(c.resolve())
            if key in seen:
                continue
            seen.add(key)

            files = [f.name.lower() for f in c.iterdir() if f.is_file()]
            if sys.platform == "win32":
                # PaddlePaddle 2.6.x 严格依赖 cudnn64_8.dll (cuDNN 9 的 cudnn64_9.dll 不可用)
                matched_cudnn = "cudnn64_8.dll" in files
                matched_cublas = any(fn.startswith("cublas64_11") and fn.endswith(".dll") for fn in files) or any(
                    "cublas64_" in fn and fn.endswith(".dll") for fn in files
                )
            else:
                matched_cudnn = any("libcudnn.so.8" in fn for fn in files)
                matched_cublas = any("libcublas.so" in fn for fn in files)
            if matched_cudnn or matched_cublas:
                found_dirs.append(key)
                has_cudnn = has_cudnn or matched_cudnn
                has_cublas = has_cublas or matched_cublas
        except OSError:
            continue

    return {
        "has_cudnn": has_cudnn,
        "has_cublas": has_cublas,
        "dirs": found_dirs,
    }


def detect_paddle_runtime() -> Dict[str, Any]:
    """检测 PaddlePaddle 是否已安装及是否编译了 CUDA 支持"""
    res: Dict[str, Any] = {
        "installed": False,
        "version": None,
        "compiled_with_cuda": False,
        "gpu_count": 0,
    }
    if importlib.util.find_spec("paddle") is None:
        return res

    res["installed"] = True
    try:
        import paddle  # type: ignore

        res["version"] = getattr(paddle, "__version__", "unknown")
        res["compiled_with_cuda"] = bool(paddle.is_compiled_with_cuda())
        if res["compiled_with_cuda"]:
            res["gpu_count"] = int(paddle.device.cuda.device_count())
    except Exception as e:
        res["error"] = str(e)
    return res


def detect_packages() -> List[Dict[str, Any]]:
    """检测所有核心 Python 依赖安装状态"""
    results: List[Dict[str, Any]] = []
    for mod_name, pip_spec, desc in CORE_PACKAGES:
        spec = importlib.util.find_spec(mod_name)
        installed = spec is not None
        version = None
        if installed:
            try:
                from importlib.metadata import version as pkg_version

                dist_map = {
                    "cv2": "opencv-python",
                    "yaml": "PyYAML",
                    "paddle": "paddlepaddle-gpu",
                }
                dist_name = dist_map.get(mod_name, mod_name)
                try:
                    version = pkg_version(dist_name)
                except Exception:
                    if mod_name == "paddle":
                        try:
                            version = pkg_version("paddlepaddle")
                        except Exception:
                            version = "已安装"
                    else:
                        version = "已安装"
            except Exception:
                version = "已安装"

        results.append({
            "module": mod_name,
            "package": pip_spec,
            "description": desc,
            "installed": installed,
            "version": version,
        })
    return results


def collect_env_report() -> Dict[str, Any]:
    """收集完整运行环境体检报告（供 CLI 与 Web API 共用）"""
    py_ver = sys.version_info
    py_ok = (3, 10) <= (py_ver.major, py_ver.minor) <= (3, 12)
    gpu = detect_nvidia_gpu()
    cuda_libs = detect_cuda_runtime_libs()
    paddle_rt = detect_paddle_runtime()
    packages = detect_packages()
    missing = [p["package"] for p in packages if not p["installed"]]

    # 综合判断 GPU 推理就绪状态
    gpu_ready = bool(
        gpu["available"]
        and paddle_rt["compiled_with_cuda"]
        and cuda_libs["has_cudnn"]
    )

    suggestions: List[str] = []
    if not py_ok:
        suggestions.append(
            f"当前 Python {py_ver.major}.{py_ver.minor} 不在推荐范围 (3.10~3.12)，"
            "PaddlePaddle 可能缺少预编译包。"
        )
    if missing:
        suggestions.append(f"缺少 {len(missing)} 项依赖，可执行: python setup_env.py --install")
    # 检测 PaddlePaddle 2.x 与 PaddleOCR 3.x 不兼容组合
    pocr_pkg = next((p for p in packages if p["module"] == "paddleocr"), None)
    if (
        paddle_rt.get("version")
        and pocr_pkg
        and pocr_pkg.get("version")
        and str(paddle_rt["version"]).startswith("2.")
        and str(pocr_pkg["version"]).startswith("3.")
    ):
        suggestions.append(
            f"版本不兼容：检测到 PaddlePaddle {paddle_rt['version']} 与 PaddleOCR {pocr_pkg['version']} 混装，"
            "请执行: pip install \"paddleocr>=2.8.1,<3.0.0\" 降级至 2.x 稳定版。"
        )
    if gpu["available"] and paddle_rt["installed"] and not paddle_rt["compiled_with_cuda"]:
        suggestions.append("检测到 NVIDIA 显卡，但当前安装的是 CPU 版 Paddle，可执行: python setup_env.py --install --mode gpu")
    if gpu["available"] and paddle_rt["compiled_with_cuda"] and not cuda_libs["has_cudnn"]:
        suggestions.append(
            "未检测到 cuDNN 8 动态库 (cudnn64_8.dll / libcudnn.so.8；cuDNN 9 不兼容 Paddle 2.6)，GPU 推理会自动降级至 CPU；"
            "请执行: pip install \"nvidia-cudnn-cu11>=8.9.0,<9.0.0\" 或运行 python setup_env.py --interactive 选择 [4]。"
        )

    return {
        "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "python_version": f"{py_ver.major}.{py_ver.minor}.{py_ver.micro}",
        "python_executable": sys.executable,
        "python_supported": py_ok,
        "gpu": gpu,
        "cuda_libs": cuda_libs,
        "paddle": paddle_rt,
        "gpu_ready": gpu_ready,
        "packages": packages,
        "missing_count": len(missing),
        "suggestions": suggestions,
    }


def print_report(report: Dict[str, Any]) -> None:
    """在终端以清晰易读的表格打印环境体检结果"""
    print("=" * 72)
    print("  身份证识别与重命名工具 - 运行环境与依赖体检报告")
    print("=" * 72)
    py_tag = "[OK]" if report["python_supported"] else "[WARN]"
    print(f"  操作系统 : {report['os']}")
    print(f"  Python   : {report['python_version']} {py_tag}  ({report['python_executable']})")

    gpu = report["gpu"]
    if gpu["available"]:
        gpu_desc = ", ".join(f"{g['name']} ({g['memory_mb']} MB)" for g in gpu["gpus"])
        print(f"  NVIDIA卡 : [OK] {gpu_desc} | 驱动 {gpu['driver_version']} | 最高支持 CUDA {gpu['cuda_version'] or '未知'}")
    else:
        print(f"  NVIDIA卡 : [INFO] {gpu.get('error') or '未检测到'} (将使用 CPU 模式)")

    cuda_libs = report["cuda_libs"]
    cudnn_tag = "[OK]" if cuda_libs["has_cudnn"] else "[MISS]"
    cublas_tag = "[OK]" if cuda_libs["has_cublas"] else "[MISS]"
    print(f"  CUDA库   : cuDNN {cudnn_tag} | cuBLAS {cublas_tag}")
    if cuda_libs["dirs"]:
        for d in cuda_libs["dirs"][:3]:
            print(f"             -> {d}")

    paddle_rt = report["paddle"]
    if paddle_rt["installed"]:
        mode_txt = "GPU (CUDA)" if paddle_rt["compiled_with_cuda"] else "CPU"
        print(f"  Paddle   : [OK] v{paddle_rt['version']} ({mode_txt})")
    else:
        print("  Paddle   : [MISS] 未安装")

    ready_txt = "GPU 加速已就绪" if report["gpu_ready"] else "当前将以 CPU 模式运行"
    print(f"  加速结论 : {ready_txt}")

    print("-" * 72)
    print(f"  {'状态':<8} {'模块':<12} {'版本':<14} {'说明'}")
    print("-" * 72)
    for p in report["packages"]:
        tag = "[OK]" if p["installed"] else "[MISS]"
        ver = str(p["version"] or "-")
        print(f"  {tag:<8} {p['module']:<12} {ver:<14} {p['description']}")
    print("-" * 72)

    if report["suggestions"]:
        print("  优化建议:")
        for idx, s in enumerate(report["suggestions"], 1):
            print(f"   {idx}. {s}")
    else:
        print("  所有依赖与运行环境均已就绪！可直接运行:")
        print("    Web 网页版 : python web_main.py")
        print("    交互终端版 : python app.py")
    print("=" * 72)


def _run_pip(args: List[str], mirror: Optional[str] = None) -> int:
    cmd = [sys.executable, "-m", "pip", "install", "--upgrade"]
    if mirror:
        cmd.extend(["-i", mirror])
    cmd.extend(args)
    print(f"\n>>> 执行命令: {' '.join(cmd)}\n")
    proc = subprocess.run(cmd)
    return proc.returncode


def install_environment(mode: str = "auto", use_mirror: bool = True) -> int:
    """一键安装 Python 依赖与 GPU/CUDA 运行库"""
    mirror = TSINGHUA_PYPI if use_mirror else None
    gpu_info = detect_nvidia_gpu()

    actual_mode = mode
    if mode == "auto":
        actual_mode = "gpu" if gpu_info["available"] else "cpu"
        print(f"[自动探测] 检测到{'NVIDIA 显卡，将安装 GPU 加速版' if actual_mode == 'gpu' else '无 NVIDIA 显卡，将安装 CPU 版'}。")

    # 1. 升级 pip
    _run_pip(["pip"], mirror=mirror)

    # 2. 安装 PaddlePaddle (GPU 或 CPU)
    if actual_mode == "gpu":
        print("\n[步骤 1/3] 安装 PaddlePaddle GPU 版 (CUDA 11.8)...")
        wheel_url = PADDLE_CU118_WHEEL if sys.platform == "win32" else PADDLE_LINUX_CU118_WHEEL
        rc = _run_pip(["paddlepaddle-gpu==2.6.2", "-f", wheel_url], mirror=mirror)
        if rc != 0:
            print("[警告] 指定 wheel 源安装失败，尝试从默认源安装 paddlepaddle-gpu...")
            rc = _run_pip(["paddlepaddle-gpu>=2.6.2"], mirror=mirror)
            if rc != 0:
                print("[错误] paddlepaddle-gpu 安装失败，请检查 Python 版本 (推荐 3.10~3.12) 或改用 --mode cpu。")
                return rc

        print("\n[步骤 2/3] 安装 pip 版 CUDA 11 / cuDNN / cuBLAS 运行时动态库 (免手动装完整 CUDA Toolkit)...")
        rc_cuda = _run_pip(CUDA11_PIP_RUNTIME, mirror=mirror)
        if rc_cuda != 0:
            print("[警告] pip 版 CUDA 运行库安装未完全成功，若本机已安装系统 CUDA 11.8/12.x 可忽略此提示。")
    else:
        print("\n[步骤 1/2] 安装 PaddlePaddle CPU 版...")
        rc = _run_pip(["paddlepaddle>=2.6.2"], mirror=mirror)
        if rc != 0:
            print("[错误] paddlepaddle 安装失败。")
            return rc

    # 3. 安装其余项目依赖
    step_label = "[步骤 3/3]" if actual_mode == "gpu" else "[步骤 2/2]"
    print(f"\n{step_label} 安装项目核心依赖 (PaddleOCR / OpenCV / Flask / Pandas 等)...")
    rc_common = _run_pip(COMMON_PIP_PACKAGES, mirror=mirror)
    if rc_common != 0:
        print("[错误] 部分依赖安装失败，请查看上方报错信息。")
        return rc_common

    print("\n[完成] 依赖安装流程结束，正在重新体检环境...\n")
    print_report(collect_env_report())
    return 0


def interactive_menu() -> int:
    """交互式环境管理菜单"""
    report = collect_env_report()
    print_report(report)

    print("\n请选择操作:")
    print("  [1] 自动检测并一键安装全部依赖 (有 NVIDIA 显卡装 GPU+CUDA 版，否则装 CPU 版)")
    print("  [2] 强制安装 GPU 加速版 (含 pip 版 CUDA/cuDNN 运行库)")
    print("  [3] 强制安装纯 CPU 版")
    print("  [4] 仅补装 pip 版 CUDA/cuDNN 运行库 (已装 paddlepaddle-gpu 但缺 cudnn64_8.dll)")
    print("  [0] 退出")

    choice = input("\n请输入数字编号 [默认 1]: ").strip() or "1"
    if choice == "0":
        return 0
    if choice == "1":
        return install_environment(mode="auto", use_mirror=True)
    if choice == "2":
        return install_environment(mode="gpu", use_mirror=True)
    if choice == "3":
        return install_environment(mode="cpu", use_mirror=True)
    if choice == "4":
        rc = _run_pip(CUDA11_PIP_RUNTIME, mirror=TSINGHUA_PYPI)
        print_report(collect_env_report())
        return rc

    print("无效选项。")
    return 1


def main() -> None:
    parser = argparse.ArgumentParser(
        description="运行环境体检与依赖/CUDA 一键安装工具",
        formatter_class=argparse.RawTextHelpFormatter,
    )
    parser.add_argument("--check", action="store_true", help="仅运行环境与依赖体检并输出报告")
    parser.add_argument("--install", action="store_true", help="一键安装项目依赖")
    parser.add_argument(
        "--mode",
        choices=["auto", "gpu", "cpu"],
        default="auto",
        help="安装模式: auto(自动检测显卡) / gpu / cpu",
    )
    parser.add_argument("--no-mirror", action="store_true", help="不使用国内 PyPI 镜像，直连官方源")
    parser.add_argument("--interactive", action="store_true", help="启动交互式安装菜单")
    args = parser.parse_args()

    if args.interactive:
        sys.exit(interactive_menu())
    if args.install:
        sys.exit(install_environment(mode=args.mode, use_mirror=not args.no_mirror))

    # 默认行为：执行体检
    report = collect_env_report()
    print_report(report)
    sys.exit(0 if report["missing_count"] == 0 else 1)


if __name__ == "__main__":
    main()
