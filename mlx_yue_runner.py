#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mlx_yue_runner.py — 以可选的宽松内存压力策略调用 mlx-yue CLI。

上游 lyra.measure.GPUExecution._check_sample() 硬编码要求系统内存压力等级必须为 1，
否则直接抛 MemoryError。本包装器在不放宽其他任何检查（进程占用预算、可用内存、
新增 swap）的前提下，只把「允许范围内的压力等级」视作正常，从而让用户可以选择
level=2（警告）甚至 level=4（严重）时继续生成。

用法（由 mlx_yue_http_server.py 调用）：
    MLX_YUE_MAX_PRESSURE_LEVEL=2 python mlx_yue_runner.py generate <request.json> ...

环境变量：
    MLX_YUE_MAX_PRESSURE_LEVEL  允许的最大内存压力等级；1=严格（默认，上游原样），
                                2=允许警告级，4=允许严重级。仅在 >1 时才打补丁。
    MLX_YUE_PRESSURE_RELAXED_LOG  设为 1 时把放宽事件打印到 stderr。

说明：这是对上游保护策略的显式放宽，用于内存紧张但仍希望尝试生成的场景。
放宽后系统可能出现换页、变慢甚至被 macOS 强制终止，请自行评估风险。
"""

from __future__ import annotations

import os
import sys


def _relax_level() -> int:
    raw = os.environ.get("MLX_YUE_MAX_PRESSURE_LEVEL", "1").strip()
    try:
        level = int(raw)
    except ValueError:
        return 1
    return level if level in (1, 2, 4) else 1


def _install_patch(level: int) -> None:
    """把压力等级判定放宽到 level；只改这一项，其余上游检查保持不变。"""
    if level <= 1:
        return
    try:
        from lyra import measure
    except Exception as exc:  # pragma: no cover - 由上游包决定
        print(f"[runner] 无法导入 lyra.measure，内存压力放宽未生效: {exc!r}", file=sys.stderr)
        return
    original = measure.GPUExecution._check_sample
    if getattr(original, "_mlx_yue_relaxed", False):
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
                    f"[runner] 内存压力 level={pressure} 已被放宽（允许上限 {level}），继续执行。",
                    file=sys.stderr, flush=True,
                )
            return original(self, relaxed)
        return original(self, sample)

    _check_sample._mlx_yue_relaxed = True  # type: ignore[attr-defined]
    measure.GPUExecution._check_sample = _check_sample
    print(f"[runner] 内存压力放宽已启用：允许 level ≤ {level}（其他上游检查不变）", file=sys.stderr, flush=True)


def main() -> int:
    level = _relax_level()
    if level > 1:
        _install_patch(level)
    from lyra.cli import main as cli_main

    return int(cli_main(sys.argv[1:]) or 0)


if __name__ == "__main__":
    sys.exit(main())
