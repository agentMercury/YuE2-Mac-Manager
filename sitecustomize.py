#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sitecustomize.py — 在项目虚拟环境中自动放宽 mlx-yue 的内存压力判定。

Python 启动时若当前工作目录（或 sys.path 首位）在 sys.path 中，会自动导入 sitecustomize。
本文件由 YuE2 Mac Manager 同步到项目目录，使 `mlx-yue` CLI 在不改动上游源码的前提下，
允许在用户显式选择时于 macOS 内存压力等级 2 / 4 下继续运行。

环境变量：
    MLX_YUE_MAX_PRESSURE_LEVEL  允许的最大内存压力等级；1=严格（默认，不打补丁）。
    MLX_YUE_PRESSURE_RELAXED_LOG  设为 1 时打印放宽事件。

实现方式：把 sitecustomize 所在目录插入 sys.path 首位，使 `import lyra` 解析到项目内副本；
若项目内没有 lyra 包，则不做任何事，由已安装的包正常工作。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _level() -> int:
    raw = os.environ.get("MLX_YUE_MAX_PRESSURE_LEVEL", "1").strip()
    try:
        level = int(raw)
    except ValueError:
        return 1
    return level if level in (1, 2, 4) else 1


def _install_patch(level: int) -> None:
    try:
        from lyra import measure
    except Exception:
        return
    original = getattr(measure.GPUExecution, "_check_sample", None)
    if original is None or getattr(original, "_mlx_yue_relaxed", False):
        return

    def _check_sample(self, sample):
        try:
            pressure = sample.get("system_memory_pressure_level")
        except Exception:
            pressure = None
        if pressure is not None and 1 < int(pressure) <= level:
            relaxed = dict(sample)
            relaxed["system_memory_pressure_level"] = 1
            if os.environ.get("MLX_YUE_PRESSURE_RELAXED_LOG") == "1":
                print(
                    f"[sitecustomize] 内存压力 level={pressure} 已被放宽（允许上限 {level}），继续执行。",
                    file=sys.stderr, flush=True,
                )
            return original(self, relaxed)
        return original(self, sample)

    _check_sample._mlx_yue_relaxed = True  # type: ignore[attr-defined]
    measure.GPUExecution._check_sample = _check_sample
    print(f"[sitecustomize] 内存压力放宽已启用：允许 level ≤ {level}", file=sys.stderr, flush=True)


def main() -> None:
    level = _level()
    if level <= 1:
        return
    _install_patch(level)


main()
