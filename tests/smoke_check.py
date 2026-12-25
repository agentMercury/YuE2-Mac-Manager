#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""YuE2 Mac Manager 静态/结构自检。

不启动 Tk、不联网、不运行 macOS 命令，不改动真实用户目录：
  * Python 语法编译（内存 compile，不写 pyc）
  * 10 项依赖定义唯一性与必需字段
  * GuiApp 事件绑定/回调/self 属性引用与函数中未定义名称的 AST 检查
  * MirrorConfig 入口、国内/官方/回退环境变量行为
  * 业务代码 URL 字面量只能出现在集中配置常量处，依赖执行路径必须引用 MirrorConfig
  * 桥接副本/构建脚本/README/远程 agent 说明书必需内容，并编译文档中的 Python 示例
"""

from __future__ import annotations

import ast
import builtins
import hashlib
import importlib.util
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIN = ROOT / "yue2_mac_manager.py"
BRIDGE = ROOT / "mlx_yue_http_server.py"
GUIDE = ROOT / "mlx-yue-http-bridge-guide.md"
BUILD = ROOT / "build_mac_app.sh"
READMEFILE = ROOT / "README.md"
REMOTE = ROOT / "REMOTE_USAGE_FOR_AGENTS.md"
REQDEV = ROOT / "requirements-dev.txt"
RUNNER = ROOT / "mlx_yue_runner.py"
SCUSTOM = ROOT / "sitecustomize.py"
# 桥接脚本已按新模型目录规范本地演进（独立 VAE 目录 + 可选 --require-ac），不再与旧版上游副本逐字节一致。
EXPECTED_BRIDGE_SHA256 = "25bf4e4ca3711a6c4707a8bb67a3350a0b1b0193eafda61e5d6cde1f07828234"
FENCE = chr(96) * 3

RESULTS = []


def check(name, condition, detail=""):
    ok = bool(condition)
    RESULTS.append((name, ok, detail))
    print(("  [PASS] " if ok else "  [FAIL] ") + name + (f" — {detail}" if detail and not ok else ""))
    return ok


def load_main():
    sys.dont_write_bytecode = True
    name = "yu_e2_mac_manager_under_smoke_test"
    spec = importlib.util.spec_from_file_location(name, str(MAIN))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def compile_path(path):
    source = Path(path).read_text(encoding="utf-8")
    compile(source, str(path), "exec")
    return source


def target_names(node):
    names = []
    if isinstance(node, ast.Name):
        names.append(node.id)
    elif isinstance(node, (ast.Tuple, ast.List)):
        for item in node.elts:
            names.extend(target_names(item))
    elif isinstance(node, ast.Starred):
        names.extend(target_names(node.value))
    return names


def module_level_names(tree):
    names = set()

    def visit_body(stmts):
        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(stmt.name)
            elif isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    names.add((alias.asname or alias.name).split(".")[0])
            elif isinstance(stmt, ast.ImportFrom):
                for alias in stmt.names:
                    names.add(alias.asname or alias.name)
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                for t in targets:
                    names.update(target_names(t))
            elif isinstance(stmt, (ast.If, ast.For, ast.While, ast.With, ast.Try)):
                for field in ("body", "orelse", "finalbody"):
                    block = getattr(stmt, field, [])
                    if isinstance(block, list):
                        visit_body(block)
                if isinstance(stmt, ast.Try):
                    for handler in stmt.handlers:
                        if handler.name:
                            names.add(handler.name)
                        visit_body(handler.body)
                if isinstance(stmt, ast.For):
                    names.update(target_names(stmt.target))
                if isinstance(stmt, ast.With):
                    for item in stmt.items:
                        if item.optional_vars is not None:
                            names.update(target_names(item.optional_vars))

    visit_body(tree.body)
    names.update({"__file__", "__name__", "__builtins__", "__spec__", "__loader__", "__package__", "__doc__"})
    return names


def function_local_names(func):
    local = set()
    args = func.args
    for arg in list(args.args) + list(args.posonlyargs) + list(args.kwonlyargs):
        local.add(arg.arg)
    if args.vararg:
        local.add(args.vararg.arg)
    if args.kwarg:
        local.add(args.kwarg.arg)
    for node in ast.walk(func):
        if isinstance(node, ast.arg):
            local.add(node.arg)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            local.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node is not func:
            local.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                local.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, ast.ExceptHandler) and node.name:
            local.add(node.name)
    return local


def analyze_ast(app, tree, source):
    builtin_names = set(dir(builtins))
    mod_names = module_level_names(tree)
    missing = {}

    for node in tree.body:
        funcs = []
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs = [node]
        elif isinstance(node, ast.ClassDef):
            funcs = [n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        for func in funcs:
            local = function_local_names(func)
            for sub in ast.walk(func):
                if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                    if sub.id in local or sub.id in mod_names or sub.id in builtin_names or sub.id == "__class__":
                        continue
                    missing.setdefault(sub.id, []).append(getattr(sub, "lineno", 0))
    check("AST：无未定义函数/裸名称引用", not missing, str(missing))

    gui_cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "GuiApp"), None)
    if not check("AST：找到 GuiApp 类定义", gui_cls is not None):
        return
    methods = {n.name for n in gui_cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    class_attrs = set()
    for stmt in gui_cls.body:
        if isinstance(stmt, ast.Assign):
            for t in stmt.targets:
                if isinstance(t, ast.Name):
                    class_attrs.add(t.id)
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            class_attrs.add(stmt.target.id)
    instance_attrs = set()
    for sub in ast.walk(gui_cls):
        if isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name) and sub.value.id == "self" and isinstance(sub.ctx, ast.Store):
            instance_attrs.add(sub.attr)
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id == "setattr" and len(sub.args) >= 2:
            target, attr_name = sub.args[0], sub.args[1]
            if isinstance(target, ast.Name) and target.id == "self" and isinstance(attr_name, ast.Constant) and isinstance(attr_name.value, str):
                instance_attrs.add(attr_name.value)
    unknown_self = {}
    for sub in ast.walk(gui_cls):
        if isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name) and sub.value.id == "self" and isinstance(sub.ctx, ast.Load):
            if sub.attr not in methods and sub.attr not in class_attrs and sub.attr not in instance_attrs:
                unknown_self.setdefault(sub.attr, []).append(sub.lineno)
    check("界面：所有 self 方法/属性引用均已定义", not unknown_self, str(unknown_self))

    callbacks = []
    for sub in ast.walk(gui_cls):
        if isinstance(sub, ast.keyword) and sub.arg == "command" and sub.value is not None:
            if isinstance(sub.value, ast.Attribute) and isinstance(sub.value.value, ast.Name) and sub.value.value.id == "self":
                callbacks.append((sub.value.attr, sub.value.lineno))
            elif isinstance(sub.value, ast.Lambda):
                for inner in ast.walk(sub.value):
                    if isinstance(inner, ast.Attribute) and isinstance(inner.value, ast.Name) and inner.value.id == "self":
                        callbacks.append((inner.attr, inner.lineno))
    bad_callbacks = [(name, line) for name, line in callbacks if name not in methods]
    check("界面：command 按钮事件绑定都有真实处理函数", not bad_callbacks, str(bad_callbacks))
    expected_handlers = [
        "on_check_env", "on_install_all", "on_uninstall_all_shortcut", "on_show_dep_commands", "on_dep_install",
        "on_dep_remove", "on_dep_open", "on_dep_guide", "on_save_mirrors", "on_test_all_mirrors",
        "on_show_effective_env", "on_bridge_start", "on_bridge_stop", "on_bridge_restart", "on_copy_lan_url",
        "on_view_bridge_log", "on_random_token", "on_toggle_token", "on_generate_submit", "on_generate_refresh",
        "on_generate_download", "on_open_downloads_dir", "on_open_cli_output", "on_open_bridge_output",
        "on_refresh_outputs", "on_copy_selected_output_path", "on_play_output", "on_delete_output",
        "on_remove_empty_job_dirs", "on_apply_log_filter", "on_clear_log_view", "on_open_log_dir",
        "on_uninstall_cancel", "on_uninstall_confirm", "on_close",
    ]
    absent_handlers = [n for n in expected_handlers if n not in methods]
    check("界面：八个页签/确认/关闭等核心事件处理器齐全", not absent_handlers, str(absent_handlers))
    for method in ("_handle_log", "_drain_queue", "_tick", "_after_project_deleted"):
        check(f"界面：存在方法 {method}", method in methods)

    forbidden_button = re.findall(r'text\s*=\s*"(?:启动|关闭|停止)\s*mlx[-_]?Yue2[^"]*"', source, flags=re.IGNORECASE)
    check("边界：没有模型启动/关闭/热加载按钮（说明文字不算按钮）", not forbidden_button, str(forbidden_button))


def check_theme_design(app, tree, source):
    palette = getattr(app, "STUDIO_PALETTE", {})
    required_keys = {
        "bg", "surface", "surface_alt", "border", "sidebar", "sidebar_hover", "sidebar_active", "sidebar_text",
        "sidebar_text_active", "text", "text_secondary", "muted", "accent", "accent_hover", "accent_active",
        "accent_soft", "on_accent", "success", "success_soft", "danger", "danger_hover", "danger_soft",
        "warning", "warning_soft", "info", "info_soft", "terminal_bg", "terminal_border", "terminal_text",
        "terminal_muted", "terminal_env", "terminal_ok", "terminal_warn", "terminal_err", "terminal_stderr",
        "success_bright", "danger_bright",
    }
    check("主题：STUDIO_PALETTE 调色板完整", required_keys <= set(palette), str(sorted(required_keys - set(palette))))
    check("主题：浅色工作台 + 墨夜侧栏 + 琥珀强调 + 语义状态色",
          palette.get("bg") == "#F3F5F9" and palette.get("surface") == "#FFFFFF" and palette.get("sidebar") == "#0F172A"
          and palette.get("accent") == "#F59E0B" and palette.get("danger") == "#DC2626" and palette.get("success") == "#047857")
    check("主题：跨平台字体候选表存在（UI 与等宽）", isinstance(getattr(app, "STUDIO_FONT_UI_CANDIDATES", None), dict)
          and isinstance(getattr(app, "STUDIO_FONT_MONO_CANDIDATES", None), dict)
          and {"Darwin", "Windows", "Linux"} <= set(app.STUDIO_FONT_UI_CANDIDATES) and "PingFang SC" in app.STUDIO_FONT_UI_CANDIDATES["Darwin"])
    gui_cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "GuiApp"), None)
    methods = {n.name for n in gui_cls.body if isinstance(n, ast.FunctionDef)} if gui_cls else set()
    needed_methods = (
        "_resolve_ui_fonts", "_ui_font", "_init_ui_theme", "_make_card", "_card_section", "_make_button", "_make_pill",
        "_set_pill_tone", "_style_text", "_make_scrollable_tree", "_draw_logo", "_make_nav_item", "_draw_nav_icon",
        "_set_nav_hover", "_set_nav_active", "_show_page", "_build_recent_dock", "_toggle_recent_dock",
        "_configure_log_tags", "_log_tag_for_line", "_set_probe_tone", "_job_row_tag",
        "_expand_recent_dock", "_on_page_mousewheel",
    )
    missing = [name for name in needed_methods if name not in methods]
    check("主题：字体解析、ttk 样式与组件工厂方法齐全", not missing, str(missing))
    check("主题：显式启用内置 clam 主题", 'theme_use("clam")' in source)
    check("主题：Primary/Secondary/Ghost/Danger/DangerText 按钮样式与 hover/disabled 映射",
          all(s in source for s in ("Primary.TButton", "Secondary.TButton", "Ghost.TButton", "Danger.TButton", "DangerText.TButton"))
          and "style.map(" in source and '("active"' in source and '"disabled"' in source or '("!disabled"' in source)
    check("主题：卡片为白底细描边 + 可复用 Pill/文本预设/带双向滚动条的表格工厂",
          'highlightbackground=palette["border"]' in source and "_make_pill" in source and "_style_text" in source
          and "xscrollcommand=hscroll.set" in source and "yscrollcommand=vscroll.set" in source)
    # 未引入外部 GUI/图片库
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split(".")[0])
    forbidden_imports = sorted(name for name in imports if name.lower() in {"ttkbootstrap", "customtkinter", "pyqt5", "pyqt6", "pyside6", "wx", "pil", "cairosvg"})
    check("主题：无第三方 UI/图片依赖（保持标准库 Tkinter）", not forbidden_imports, str(forbidden_imports))
    check("导航：八个页面注册到 _pages，经 _show_page 统一切换", 'self._pages[key] = outer' in source and 'self._show_page("overview")' in source
          and '_show_page("uninstall")' in source and '_show_page("generate")' in source and '_set_nav_active(key)' in source)
    notebook_refs = []
    if gui_cls is not None:
        for sub in ast.walk(gui_cls):
            if isinstance(sub, ast.Attribute) and sub.attr == "notebook":
                notebook_refs.append(sub.lineno)
    check("导航：已移除旧的顶部 ttk.Notebook 页签调用", not notebook_refs, str(notebook_refs))
    check("导航：侧栏墨夜品牌、Logo Canvas、数字快捷键与键盘激活绑定", "MAC MANAGER" in source and "_draw_logo" in source
          and '<{modifier}-Key-{index}>' in source and '"<Return>", "<space>"' in source)
    check("总览：三张 KPI 卡片（运行环境/依赖就绪度/项目输出）与条件警告条", all(token in source for token in (
        "kpi_env_var", "kpi_python_var", "ready_count_var", "ready_progress", "kpi_project_var", "kpi_model_var", "kpi_cli_var", "overview_warning_label")))
    check("镜像：探测结果语义着色（ok/err/pending）", all(token in source for token in ("ResultOk.TLabel", "ResultErr.TLabel", "ResultPending.TLabel", "_set_probe_tone")))
    check("日志：深色终端预设与 CMD/ENV/OK/WARN/ERR/STDERR/STDOUT 标签着色", all(token in source for token in (
        'terminal=True', '"CMD"', '"ENV"', '"OK"', '"WARN"', '"ERR"', '"STDERR"', '"STDOUT"', '"DEFAULT"')))
    check("生成：活动任务不确定进度条可启动/停止且终态收起", 'mode="indeterminate"' in source and "_job_progress_running" in source
          and "self.job_progress.start(12)" in source and "self.job_progress.stop()" in source and "self.job_progress.pack_forget()" in source)
    check("任务/依赖：Treeview 语义标签已配置并按状态应用", all(token in source for token in (
        'tag_configure("installed"', 'tag_configure("completed"', 'tags=(tag,)')))
    check("输出：音频计数胶囊与空态提示已同步", "outputs_count_pill" in source and "outputs_empty_label" in source and "outputs_count_var.set" in source)
    check("底部 Dock：默认收起活动区、保留标题条，提交/发现新任务自动展开，可手动收起/展开",
          "_toggle_recent_dock" in source and "_expand_recent_dock" in source and 'self.recent_toggle_var.set("展开 ▴")' in source
          and 'self.recent_toggle_var.set("收起 ▾")' in source and "self._recent_dock_open = False" in source
          and "if newly_added and not self._recent_dock_open" in source)
    check("布局：每个页面包在带垂直滚动条的 Canvas 容器中，内容高度超出时可滚动，支持鼠标滚轮",
          "_page_canvases" in source and 'canvas = tk.Canvas(outer' in source and 'scrollbar = ttk.Scrollbar(outer, orient="vertical"' in source
          and 'c.configure(scrollregion=c.bbox("all"))' in source and 'c.itemconfigure(wid, width=event.width)' in source
          and 'canvas.yview_scroll(direction * 3, "units")' in source and '"<MouseWheel>"' in source)
    check("卸载：危险警示条 + 大号预计释放指标 + 路径/确认区保留 DELETE", "danger_soft" in source and "uninstall_estimate_var" in source
          and 'self._make_button(confirm_row, "取消 / 恢复默认安全范围"' in source and "Danger.TButton" in source)
    check("图标：窗口与构建使用项目内 AppIcon 图标资源",
          "def bundled_icon_path" in source and "iconphoto" in source and "AppIcon_1024.png" in source
          and "--icon \"$APP_ICON\"" in BUILD.read_text(encoding="utf-8")
          and "AppIcon.icns" in BUILD.read_text(encoding="utf-8"))
    check("对话框：文本帮助窗口统一主题", 'win.configure(background=palette["bg"])' in source and "def _show_text_dialog" in source)


def check_url_literals(tree, source):
    allowed_targets = {
        "PYPI_OFFICIAL", "PYPI_MIRROR_DEFAULT", "HF_OFFICIAL", "HF_MIRROR_DEFAULT", "GITHUB_OFFICIAL_PREFIX",
        "GITHUB_MIRROR_DEFAULT", "REPO_OFFICIAL_URL", "BREW_OFFICIAL_REMOTE", "CORE_OFFICIAL_REMOTE",
        "BREW_MIRROR_DEFAULT", "CORE_MIRROR_DEFAULT", "REPO_ARCHIVE_URL", "GITHUB_EXTRA_MIRRORS",
    }
    allowed_nodes = set()
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign):
            targets = [t.id for t in stmt.targets if isinstance(t, ast.Name)]
            if any(t in allowed_targets for t in targets):
                for sub in ast.walk(stmt.value):
                    allowed_nodes.add(id(sub))
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "MirrorConfig":
            for stmt in node.body:
                if isinstance(stmt, ast.Assign):
                    for t in stmt.targets:
                        if isinstance(t, ast.Name) and t.id == "UV_INSTALL_URL":
                            for sub in ast.walk(stmt.value):
                                allowed_nodes.add(id(sub))
                elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.target.id == "UV_INSTALL_URL" and stmt.value is not None:
                    for sub in ast.walk(stmt.value):
                        allowed_nodes.add(id(sub))
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                docstrings.add(id(first.value))
    offending = []
    url_re = re.compile(r"https?://[A-Za-z0-9]")
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in allowed_nodes and id(node) not in docstrings:
            if url_re.search(node.value):
                offending.append((node.lineno, node.value[:100]))
    check("网络路径：模块内 http(s) URL 字面量仅存在于集中镜像/上游配置常量", not offending, str(offending[:8]))

    dep_cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "DepManager"), None)
    if dep_cls is None:
        check("网络路径：找到 DepManager", False)
        return
    method_by_name = {n.name: n for n in dep_cls.body if isinstance(n, ast.FunctionDef)}
    required_refs = {
        "_install_repo": ["github_candidates", "github_archive_candidates", "_env", "_emit_progress", "_download_file"],
        "_install_venv": ["_make_attempts"],
        "_install_python312": ["_make_attempts"],
        "_install_ffmpeg": ["_make_attempts"],
        "_install_model": ["hf_endpoints", "managed_env_vars"],
        "_install_uv": ["MirrorConfig"],
        "_make_attempts": ["_env", "managed_env_vars"],
    }
    bad_paths = []
    for method, refs in required_refs.items():
        node = method_by_name.get(method)
        if node is None:
            bad_paths.append(method + ":missing")
            continue
        attrs = {sub.attr for sub in ast.walk(node) if isinstance(sub, ast.Attribute)}
        names = {sub.id for sub in ast.walk(node) if isinstance(sub, ast.Name)}
        for ref in refs:
            if ref == "MirrorConfig":
                if "MirrorConfig" not in names:
                    bad_paths.append(f"{method}:{ref}")
            elif ref not in attrs:
                bad_paths.append(f"{method}:{ref}")
    check("网络路径：安装/克隆/同步/模型/Homebrew 均引用 MirrorConfig 候选或环境变量入口", not bad_paths, str(bad_paths))


def check_dynamic_constants(app):
    deps = app.make_dependencies()
    ids = [d.id for d in deps]
    check("依赖：恰好 10 项", len(deps) == 10, str(len(deps)))
    check("依赖：id 唯一", len(ids) == len(set(ids)), str(ids))
    check("依赖：顺序和必需/可选集合正确",
          tuple(ids) == ("uv", "python312", "git", "repo", "venv", "ar8bit", "nar_bf16", "vae", "ffmpeg", "bridge_script")
          and [d.id for d in deps if d.optional] == ["ffmpeg"] and len(app.DEPENDENCY_ORDER) == 10,
          str(ids))
    check("依赖：每项有名称、说明、检查命令、安装命令与显示字段",
          all(d.name and d.desc and d.check_cmd and d.install_cmd and d.install_label for d in deps))
    check("依赖：ffmpeg 默认不在一键安装强制范围（GUI 勾选默认 False）", "var_install_ffmpeg = tk.BooleanVar(value=False)" in MAIN.read_text(encoding="utf-8"))
    patterns = app.MODEL_PATTERNS
    check("模型：下载清单包含 verify_conversion 要求的完整转换文件与独立 VAE",
          all(name in patterns["ar8bit"] for name in app.MODEL_REQUIRED_FILES)
          and "nar-bf16.safetensors" in patterns["nar_bf16"]
          and all(name in patterns["vae"] for name in ("vae/model.safetensors", "vae/config.json", "vae/weights_manifest.json",
                                                        "vae/LICENSE", "vae/THIRD_PARTY_NOTICES.md",
                                                        "vae/licenses/SnakeBeta-NVIDIA-MIT.txt",
                                                        "vae/licenses/stable-audio-tools-MIT.txt")))
    home = app.ConfigStore().home
    cfg_tmp = app.default_config(home)
    check("模型：VAE 默认目录在转换目录之外，避免 verify_conversion unexpected 子目录",
          Path(cfg_tmp["vae_dir"]).parent != Path(cfg_tmp["model_dir"])
          and cfg_tmp["vae_dir"].endswith("mlx-Yue2-3B-vae"))
    cfg = app.default_config(home)
    needed = {
        "project_dir", "model_dir", "vae_dir", "cli_output_dir", "bridge_jobs_dir", "bridge_host", "bridge_port",
        "bridge_token", "use_domestic_mirrors", "fallback_to_official", "pypi_index_url", "hf_endpoint",
        "github_mirror_prefix", "brew_git_remote", "brew_core_remote", "uv_python_mirror",
    }
    check("配置：config.json 关键字段齐全", needed <= set(cfg), str(needed - set(cfg)))
    check("配置：默认桥接 0.0.0.0:8765、国内镜像开启、自动回退开启",
          cfg["bridge_host"] == "0.0.0.0" and cfg["bridge_port"] == 8765 and cfg["use_domestic_mirrors"] is True and cfg["fallback_to_official"] is True)
    check("配置：Token 默认随机生成且不是 change-me",
          len(str(cfg["bridge_token"])) >= 24 and cfg["bridge_token"] != app.default_config(home)["bridge_token"] and cfg["bridge_token"] != "change-me")
    m = app.MirrorConfig.from_config(cfg)
    dom = m.env(official=False)
    off = m.env(official=True)
    check("镜像：国内环境变量 PIP/UV/HF 与 Homebrew 镜像生效",
          dom.get("PIP_INDEX_URL") == app.PYPI_MIRROR_DEFAULT and dom.get("UV_INDEX_URL") == app.PYPI_MIRROR_DEFAULT
          and dom.get("UV_DEFAULT_INDEX") == app.PYPI_MIRROR_DEFAULT and dom.get("HF_ENDPOINT") == app.HF_MIRROR_DEFAULT
          and dom.get("HOMEBREW_BREW_GIT_REMOTE") == app.BREW_MIRROR_DEFAULT and dom.get("HOMEBREW_CORE_GIT_REMOTE") == app.CORE_MIRROR_DEFAULT
          and "UV_PYTHON_INSTALL_MIRROR" not in dom)
    check("镜像：官方回退环境切回 pypi.org / huggingface.co / 官方 Homebrew，且不注入 uv Python 镜像",
          off.get("PIP_INDEX_URL") == app.PYPI_OFFICIAL and off.get("UV_INDEX_URL") == app.PYPI_OFFICIAL
          and off.get("HF_ENDPOINT") == app.HF_OFFICIAL and off.get("HOMEBREW_BREW_GIT_REMOTE") == app.BREW_OFFICIAL_REMOTE
          and "UV_PYTHON_INSTALL_MIRROR" not in off)
    cand = m.github_candidates()
    check("镜像：GitHub clone 优先前缀拼接、回退官方 URL",
          len(cand) >= 2 and cand[0][1] == app.GITHUB_MIRROR_DEFAULT + app.REPO_OFFICIAL_URL and any(item[1] == app.REPO_OFFICIAL_URL and item[2] for item in cand))
    eps = m.hf_endpoints()
    check("镜像：模型端点优先 hf-mirror、回退官方 Hugging Face",
          len(eps) == 2 and eps[0][1] == app.HF_MIRROR_DEFAULT and eps[1][1] == app.HF_OFFICIAL and eps[1][2] is True)
    cfg2 = dict(cfg, use_domestic_mirrors=False)
    m2 = app.MirrorConfig.from_config(cfg2)
    check("镜像：关闭国内源仅使用官方源",
          m2.env(False).get("PIP_INDEX_URL") == app.PYPI_OFFICIAL and m2.env(False).get("HF_ENDPOINT") == app.HF_OFFICIAL
          and len(m2.github_candidates()) == 1 and m2.github_candidates()[0][1] == app.REPO_OFFICIAL_URL
          and [e[1] for e in m2.hf_endpoints()] == [app.HF_OFFICIAL] and "UV_PYTHON_INSTALL_MIRROR" not in m2.env(False))
    cfg3 = dict(cfg, fallback_to_official=False)
    m3 = app.MirrorConfig.from_config(cfg3)
    check("镜像：关闭自动回退时不生成官方备选端点/URL",
          len(m3.github_candidates()) >= 1 and all(not item[2] for item in m3.github_candidates()) and len(m3.hf_endpoints()) == 1)
    cfg4 = dict(cfg, uv_python_mirror="https://example.invalid/python-mirror")
    m4 = app.MirrorConfig.from_config(cfg4)
    check("镜像：uv Python 镜像仅在填写时注入，并在官方回退时移除",
          m4.env(False).get("UV_PYTHON_INSTALL_MIRROR") == "https://example.invalid/python-mirror" and "UV_PYTHON_INSTALL_MIRROR" not in m4.env(True))
    check("镜像：默认官方/镜像地址集中在 MirrorConfig 前常量与类常量",
          app.MirrorConfig.UV_INSTALL_URL == "https://astral.sh/uv/install.sh" and app.HF_REPO_ID == "vanch007/mlx-Yue2-3B")
    check("镜像：存在配置/状态存储与原子写入入口",
          all(hasattr(app.ConfigStore, n) for n in ("load_config", "save_config", "load_state", "save_state", "ensure_config_dir"))
          and hasattr(app, "atomic_write_json"))
    check("镜像：存在连通性探测入口与错误分类（DNS/TLS/HTTP/超时）",
          all(callable(getattr(app, n, None)) for n in ("probe_mirror", "http_probe", "git_probe", "classify_exception")))
    token = cfg["bridge_token"]
    logs = []
    tmp_log = Path(tempfile.gettempdir()) / "yue2_smoke_logger_test_not_created.log"
    logger = app.AppLogger(tmp_log, sink=logs.append, secrets_=[token])
    logger.log("MLX_YUE_TOKEN=" + token + " x", "ENV")
    check("日志：Token 脱敏为 ***", token not in "".join(logs) and "***" in "".join(logs))
    check("模型辅助下载器：参数化 repo/patterns/endpoint，不写死单一官方源",
          "snapshot_download" in app.MODEL_DOWNLOAD_HELPER and "sys.argv[3]" in app.MODEL_DOWNLOAD_HELPER and "HF_ENDPOINT" in app.MODEL_DOWNLOAD_HELPER)
    check("安全：危险操作存在 DELETE 确认与受保护路径检查",
          "DELETE" in MAIN.read_text(encoding="utf-8") and hasattr(app.UninstallManager, "_is_protected_path") and hasattr(app.UninstallManager, "_delete_path"))


def check_docs_and_build(app):
    readme = READMEFILE.read_text(encoding="utf-8")
    remote = REMOTE.read_text(encoding="utf-8")
    build = BUILD.read_text(encoding="utf-8")
    reqdev = REQDEV.read_text(encoding="utf-8")
    guide = GUIDE.read_text(encoding="utf-8")

    check("桥接副本：与源脚本字节级 SHA-256 一致", hashlib.sha256(BRIDGE.read_bytes()).hexdigest() == EXPECTED_BRIDGE_SHA256)
    check("桥接指南：副本存在且非空", len(guide) > 1000 and "HTTP 桥接" in guide)

    build_checks = [
        ("Bash 严格模式", "set -euo pipefail" in build),
        ("仅 macOS arm64", 'uname -s' in build and '"Darwin"' in build and 'uname -m' in build and '"arm64"' in build and 'uname -s' in build and 'uname -m' in build),
        ("隔离构建 venv 与 PyInstaller", ".build-venv" in build and "requirements-dev.txt" in build and "--windowed" in build),
        ("桥接脚本作为应用数据打包", "--add-data" in build and "mlx_yue_http_server.py" in build),
        ("PyInstaller 生成带空格应用名", '--name "$APP_NAME"' in build and 'APP_NAME="YuE2 Mac Manager"' in build),
        ("hdiutil UDZO DMG 与 Applications 快捷方式", "hdiutil create" in build and "-format UDZO" in build and "ln -s /Applications" in build),
        ("构建期国内 pip 镜像及官方回退", "pypi.tuna.tsinghua.edu.cn/simple" in build and "pypi.org/simple" in build and "BUILD_FALLBACK_TO_OFFICIAL" in build),
    ]
    for name, cond in build_checks:
        check("构建脚本：" + name, cond)
    check("构建依赖：requirements-dev 含 PyInstaller", "pyinstaller" in reqdev.lower())
    bash = shutil.which("bash")
    if bash:
        cp = subprocess.run([bash, "-n", BUILD.name], cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        check("构建脚本：bash -n 语法检查通过", cp.returncode == 0, cp.stderr.strip())
        sh_bin = shutil.which("sh") or shutil.which("dash")
        if sh_bin:
            cp_sh = subprocess.run([sh_bin, "-n", BUILD.name], cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            check("构建脚本：sh -n 语法检查通过（POSIX shell 可解析）", cp_sh.returncode == 0, cp_sh.stderr.strip())
        else:
            print("  [SKIP] 构建脚本：当前 PATH 无 sh/dash，跳过 POSIX shell 解析检查")
    else:
        print("  [SKIP] 构建脚本：当前 PATH 无 bash，跳过 bash -n")
    # bash 3.2（macOS 自带 /bin/bash）兼容：不得使用 ${BASH_SOURCE[0]} 等新语法。
    code_only = "\n".join(line for line in build.splitlines() if not line.lstrip().startswith("#"))
    incompatible = {
        "${BASH_SOURCE[0]}": "BASH_SOURCE 数组下标",
        "mapfile": "mapfile",
        "readarray": "readarray",
        "declare -A": "关联数组",
        "local -n": "nameref",
    }
    used_bad = [name for token, name in incompatible.items() if token in code_only]
    check("构建脚本：不使用 bash 3.2 不支持的语法（${BASH_SOURCE[0]}、mapfile、关联数组等）",
          not used_bad, str(used_bad))
    check("构建脚本：脚本目录定位兼容 bash 3.2 与 sh/zsh 调用",
          'SCRIPT_SOURCE="$0"' in code_only and '${BASH_SOURCE+x}' in code_only
          and 'dirname "$SCRIPT_SOURCE"' in code_only
          and '${BASH_SOURCE[0]}' not in code_only)

    readme_topics = ["运行源码版", "国内镜像", "安装全部依赖", "HTTP 桥接", "生成测试", "输出目录", "卸载", "build_mac_app.sh",
                     ".dmg", "/Applications", "xattr -dr com.apple.quarantine", "为什么没有", "REMOTE_USAGE_FOR_AGENTS.md", "未签名"]
    missing = [t for t in readme_topics if t not in readme]
    check("README：运行/构建/安装/首次打开/镜像/使用/卸载/边界/未验证声明齐全", not missing, str(missing))
    check("README：速度预估标明不是保证且不把 M3 Max 数值当 M1 Pro 实测", "不是保证" in readme and "M3 Max" in readme and "M1 Pro" in readme)

    remote_topics = {
        "1 适用场景": "适用场景", "2 前置条件": "前置条件", "3 网络信息/健康检查": "健康检查", "4 端点说明": "端点说明",
        "5 提交格式": "提交格式", "6 PowerShell/Python/curl 示例": "PowerShell", "7 轮询策略": "轮询策略",
        "8 下载策略": "下载策略", "9 安全限制": "安全限制", "10 并发限制": "并发限制", "11 常见错误与排查": "常见错误与排查",
        "12 完成后行为": "完成后行为",
    }
    absent = [label for label, topic in remote_topics.items() if topic not in remote]
    check("远程说明书：12 类必需章节齐全", not absent, str(absent))
    remote_keywords = ["192.168.1.81", "8765", "/health", "/generate", "/status/", "/download/", "/jobs",
                       "X-API-Key", "Authorization: Bearer", "style", "lyrics", "seed", "queued", "running", "completed",
                       "failed", "log_tail", "Invoke-RestMethod", "Invoke-WebRequest", "urllib.request", "curl -fsS",
                       "MLX_TOKEN", ".flac", "409", "401", "404"]
    absent_kw = [k for k in remote_keywords if k not in remote]
    check("远程说明书：端点/字段/状态/下载/鉴权/PowerShell/Python/curl/错误码关键词齐全", not absent_kw, str(absent_kw))
    check("远程说明书：命令中 IP/端口/Token 均为变量或占位符示例",
          "MLX_MAC_IP" in remote and "MLX_PORT" in remote and "MLX_TOKEN" in remote and ("http://${MacIp}:${Port}" in remote))
    check("远程说明书：明确完成后 CLI 自动退出/模型内存释放/无需关闭模型、单任务并发与不暴露公网",
          "自动退出" in remote and "释放" in remote and "不需要关闭 mlx-Yue2" in remote and "同一时间只跑一个生成任务" in remote and "公网" in remote)
    upstream_errors = ["Memory budget must exceed", "System memory pressure is not normal",
                       "AC power is required", "Converted directory has missing or unexpected files",
                       "MEMORY_BUDGET_GIB"]
    absent_upstream = [e for e in upstream_errors if e not in remote]
    check("远程说明书：收录上游常见错误（内存预算/内存压力/需插电/模型目录校验）与处理步骤",
          not absent_upstream, str(absent_upstream))
    check("远程说明书：含提交前预检小节与 VAE 独立目录说明",
          "## 11.1 提交前预检" in remote and "mlx-yue doctor" in remote
          and "kern.memorystatus_vm_pressure_level" in remote
          and "models/mlx-Yue2-3B-vae" in remote
          and "models/mlx-Yue2-3B/vae/model.safetensors" not in remote)
    check("远程说明书：说明锁屏/休眠期间的可用性与限制",
          "## 12.1 锁屏与休眠期间的可用性" in remote
          and "caffeinate" in remote and "合盖" in remote
          and "只能阻止**空闲自动睡眠**" in remote)
    python_blocks = re.findall(FENCE + r"python\s*\n(.*?)" + FENCE, remote, flags=re.DOTALL)
    ok_blocks = True
    err_detail = ""
    if not python_blocks:
        ok_blocks = False
        err_detail = "未找到 python 示例代码块"
    else:
        for index, code in enumerate(python_blocks):
            try:
                compile(code, f"REMOTE_USAGE_FOR_AGENTS.md:python-block-{index + 1}", "exec")
            except SyntaxError as exc:
                ok_blocks = False
                err_detail = f"python 块 {index + 1} 第 {exc.lineno} 行：{exc.msg}"
                break
    check("远程说明书：Python 完整示例可在内存中编译", ok_blocks, err_detail)
    check("远程说明书：包含 PowerShell 与 curl 代码块", (FENCE + "powershell") in remote and (FENCE + "bash") in remote)
    check("远程说明书：明确 Token 不写入公开日志/脚本库/命令历史并说明 /health 无需鉴权但泄露路径",
          "脱敏" in remote and "泄露" in remote and "不需要 Token" in remote and "不要" in remote)
    check("边界：README/远程说明书均说明无模型常驻启停且只信任局域网", "为什么没有" in readme and "可信局域网" in remote)



def check_progress_log_clone(app, tree, source):
    """本轮修复：安装/卸载进度、日志滚动、仓库克隆多通道。"""
    dep_cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "DepManager"), None)
    un_cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "UninstallManager"), None)
    gui_cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "GuiApp"), None)
    dep_methods = {n.name for n in dep_cls.body if isinstance(n, ast.FunctionDef)} if dep_cls else set()
    un_methods = {n.name for n in un_cls.body if isinstance(n, ast.FunctionDef)} if un_cls else set()
    gui_methods = {n.name for n in gui_cls.body if isinstance(n, ast.FunctionDef)} if gui_cls else set()
    model_dep_ids = {"ar8bit", "nar_bf16", "vae"}
    missing_actions = [d.id for d in app.make_dependencies()
                       if ("_install_model" if d.id in model_dep_ids else "_install_" + d.id) not in dep_methods]
    check("依赖：每个安装动作都能分派到已实现方法（三个模型共用 _install_model）", not missing_actions, str(missing_actions))
    check("进度：依赖管理与卸载管理器均支持发射进度回调",
          "progress_callback" in source and all(m in dep_methods for m in ("_emit_progress", "install_all"))
          and all(m in un_methods for m in ("_emit_progress", "perform")))
    check("进度：GUI 有队列事件、全局头部进度条、依赖/卸载局部进度条与清理逻辑",
          all(m in gui_methods for m in ("_post_manager_progress", "_apply_manager_progress", "_clear_manager_progress"))
          and '"progress"' in source and 'header_progress_bar' in source
          and 'deps_progress_bar' in source and 'uninstall_progress_bar' in source
          and "_clear_manager_progress()" in source)
    check("进度：模型下载把 tqdm/Fetching 输出映射为当前步骤内的细分百分比",
          "_emit_subprogress" in source and "on_output=_model_output" in source
          and 'Fetching\\s+(\\d+)\\s+files?:.*?(\\d+)/(\\d+)' in source
          and '(\\d+)\\s*%' in source)
    check("按钮：一键安装点击后进入停止状态，停止中锁定，结束后恢复",
          all(token in source for token in ("_install_running", "_install_stopping", "_refresh_install_buttons", "on_stop_install", "task_kind=\"install_all\""))
          and 'text, style, enabled = "停止", "Danger.TButton", True' in source
          and 'text, style, enabled = "停止中…", "Danger.TButton", False' in source)
    check("生成：提交时可自动启动桥接并在成功后继续提交",
          all(token in source for token in ("_pending_generate_submit", "_do_generate_submit", "_on_auto_bridge_started_for_generate", "_on_auto_bridge_start_error"))
          and '桥接未运行，正在自动启动；启动成功后会立即提交生成任务。' in source
          and 'HTTP 桥接已自动启动，继续提交生成任务。' in source)
    check("按钮：停止安装会终止当前子进程并阻止后续步骤",
          all(token in source for token in ("stop_install_all", "_stop_all", "_active_processes", "stop_requested", "用户请求停止安装")))
    check("镜像页：GitHub 加速前缀为自动/预设/自定义下拉框，默认自动并可输入自定义",
          'gh_combo = ttk.Combobox' in source and 'values=["自动"] + list(GITHUB_PRESET_MIRRORS) + ["自定义"]' in source
          and 'self.var_gh_mode = tk.StringVar(value="自动")' in source and 'self.var_gh_custom = tk.StringVar()' in source
          and 'def _on_github_mode_change' in source and 'def _sync_github_prefix_from_form' in source
          and 'state="disabled"' in source and 'state="normal"' in source)
    check("模型目录：启动/生成/下载后会清理 .DS_Store、.cache 与已迁移旧 vae/",
          "def sanitize_model_dir_for_mlx_yue" in source
          and "sanitize_model_dir_for_mlx_yue(model, vae, self.logger)" in source
          and "sanitize_model_dir_for_mlx_yue(config_path(self.config, \"model_dir\")" in source
          and "name == \"vae\" and current == model_dir" in source)
    check("电源：生成电源要求开关可配置并透传到桥接 require-ac",
          '"require_ac": True' in source
          and "self.var_require_ac = tk.BooleanVar(value=True)" in source
          and 'env["MLX_YUE_REQUIRE_AC"] = "1" if cfg.get("require_ac", True) else "0"' in source
          and "要求接入电源（--require-ac，默认开启）" in source)
    bridge_src = BRIDGE.read_text(encoding="utf-8")
    check("内存：GUI 可设置内存预算并给出 8/16/32/64GB 推荐值",
          '"memory_budget_gib": None' in source
          and "self.var_memory_budget = tk.StringVar(value=\"\")" in source
          and "def _recommended_budget" in source and "def _budget_reference_table" in source
          and "def _refresh_memory_budget_hint" in source
          and "on_reset_memory_budget" in source
          and "内存预算参考（上游要求 > 5 GiB 且 ≤ 总内存 − 4 GiB" in source
          and "for total in (8, 16, 32, 64):" in source
          and "GB：内存不足" in source and "GB：推荐" in source)
    runner_src = RUNNER.read_text(encoding="utf-8")
    check("内存压力：可选择允许的等级（1/2/4）并只放宽该判定",
          '"max_pressure_level": 1' in source
          and "self.var_pressure_level = tk.StringVar(value=\"1\")" in source
          and 'values=["1", "2", "4"]' in source
          and 'env["MLX_YUE_MAX_PRESSURE_LEVEL"] = str(pressure_level)' in source
          and "def bundled_runner_path" in source
          and "runner_source.is_file()" in source
          and "MLX_YUE_MAX_PRESSURE_LEVEL" in runner_src
          and "measure.GPUExecution._check_sample = _check_sample" in runner_src
          and "relaxed[\"system_memory_pressure_level\"] = 1" in runner_src)
    check("API：max_duration 秒数兼容别名换算为 semantic_sampling.max_tokens",
          '"max_duration" in body' in bridge_src
          and "max_tokens = max(1, int(round(seconds * 25.0)))" in bridge_src
          and "semantic.setdefault(\"max_tokens\", max_tokens)" in bridge_src
          and "self.var_gen_max_duration" in source)
    check("API：扩展参数完整且与上游 SongRequest/Sampling 对齐，向后兼容",
          "def validate_generation_payload" in bridge_src
          and "def validate_sampling" in bridge_src
          and '"cot": cot' in bridge_src and 'request["instrumental"] = True' in bridge_src
          and '"abc_sampling"' in bridge_src and '"semantic_sampling"' in bridge_src
          and '"cfg_scale"' in bridge_src and '"id"' in bridge_src
          and 'request_payload = validate_generation_payload(request_data)' in bridge_src
          and 'request_payload = validate_generation_payload(body)' in bridge_src
          and "def submit(self, style: str, lyrics: str, seed: int, extra: Optional[Dict[str, Any]] = None)" in source
          and "def _collect_generate_extras" in source
          and "self.var_gen_cot" in source and "self.var_gen_max_tokens" in source
          and "self.gen_abc_text" in source)
    check("内存压力：启动前同步 runner 到项目目录，runner 命令不含 CLI 路径",
          "self.sync_runner" in source
          and "self.bridge.sync_runner = self.dep._sync_runner_to_project" in source
          and "def _sync_runner_to_project" in source
          and 'sys.executable, runner,\n            "generate",' in bridge_src
          and '找不到 %s，内存压力放宽未生效' in bridge_src)
    sc_src = SCUSTOM.read_text(encoding="utf-8")
    check("内存压力：sitecustomize 兜底通道可在 Python 启动时自动打补丁",
          "sitecustomize.py" in source and "def bundled_sitecustomize_path" in source
          and "bundled_sitecustomize_path(), \"sitecustomize.py\"" in source
          and 'env["PYTHONPATH"] = os.pathsep.join(parts)' in bridge_src
          and 'env["PYTHONPATH"]' in bridge_src
          and "measure.GPUExecution._check_sample = _check_sample" in sc_src
          and "relaxed[\"system_memory_pressure_level\"] = 1" in sc_src)
    check("内存压力：任务日志输出 runner/压力等级自诊断",
          'print("RUNNER_USED:", "yes" if use_runner else "no", flush=True)' in bridge_src
          and 'print("MAX_PRESSURE_LEVEL:", MAX_PRESSURE_LEVEL, flush=True)' in bridge_src
          and "内存压力放宽未生效" in bridge_src)
    check("内存压力：runner 只放宽压力判定，其余上游检查保持不变",
          "return original(self, relaxed)" in runner_src
          and "original(self, sample)" in runner_src
          and "def _install_patch(level: int)" in runner_src
          and "if level <= 1:" in runner_src)
    check("桥接启动：Popen 必须在日志文件 with 块内，避免 closed file",
          '                    self._start_caffeinate()\n                    proc = subprocess.Popen(' in source
          and 'stdout=log_handle, stderr=subprocess.STDOUT' in source
          and '                with open(self.store.bridge_log_path, "ab") as log_handle:' in source)
    check("防休眠：启动桥接时拉起 caffeinate，停止时一并关闭",
          "def _start_caffeinate" in source and "def _stop_caffeinate" in source
          and '"/usr/bin/caffeinate", flag' in source
          and "self._start_caffeinate()" in source and "self._stop_caffeinate()" in source
          and "锁屏也能继续生成" in source)
    check("内存：生成失败给出内存压力/预算/电源的中文处理建议",
          "def _friendly_generation_error" in source
          and "System memory pressure is not normal" in source
          and "Memory budget must exceed" in source
          and "AC power is required" in source
          and "----- 处理建议 -----" in source)
    check("桥接脚本：项目目录旧副本会在启动前自动同步为内置版本",
          "def refresh_bridge_script_if_outdated" in source
          and "def bridge_script_outdated" in source
          and "self.sync_bridge_script" in source
          and "self.bridge.sync_bridge_script = self.dep.refresh_bridge_script_if_outdated" in source
          and "磁盘上的桥接脚本是旧版本" in source)
    check("内存：桥接按实际内存推导 --memory-budget-gib（上游要求 >5 且 <= 总内存-4）",
          "def resolve_memory_budget_gib()" in bridge_src
          and "def _system_memory_gib()" in bridge_src
          and "def recommended_memory_budget_gib(total_gib)" in bridge_src
          and 'MLX_YUE_MEMORY_BUDGET_GIB' in bridge_src
          and "upper = total_gib - 4.0" in bridge_src
          and "budget = min(16.0, total_gib - MEMORY_HEADROOM_GIB)" in bridge_src
          and 'cmd.extend(["--memory-budget-gib"' in bridge_src
          and 'print("MEMORY_BUDGET_GIB:"' in bridge_src)
    check("电源：桥接脚本按 MLX_YUE_REQUIRE_AC 决定是否传 --require-ac",
          "REQUIRE_AC = os.environ.get(\"MLX_YUE_REQUIRE_AC\", \"1\")" in bridge_src
          and "if REQUIRE_AC:" in bridge_src and "cmd.append(\"--require-ac\")" in bridge_src
          and 'print("REQUIRE_AC:", "yes" if REQUIRE_AC else "no")' in bridge_src)
    check("配置：旧 VAE 路径会从模型目录内的 vae/ 自动迁移到独立目录",
          "old_vae = config_path(merged, \"model_dir\") / \"vae\"" in source
          and "new_vae = config_path(defaults, \"vae_dir\")" in source
          and "merged[\"vae_dir\"] = str(new_vae)" in source)
    check("进度：安装/卸载按步骤推进且完成/失败都有明确百分比",
          "_emit_progress(\"准备开始\", 0.0" in source
          and ("_emit_progress(\"一键安装结束\", 100.0" in source or "log_label = \"一键安装已停止\" if stop_requested else \"一键安装结束\"" in source)
          and "_emit_progress(\"开始卸载\", 0.0" in source
          and "_emit_progress(\"卸载结束\", 100.0" in source)
    check("日志：自动跟随检测只在底部时自动滚到底，避免向上滚动后被新日志打断",
          all(m in gui_methods for m in ("_on_log_scroll", "_scroll_log_to_bottom"))
          and 'self._log_follow = float(last) >= 0.995' in source
          and 'wrap="none"' in source and 'endline=0' in source and 'pady=10' in source)
    check("日志：深色终端滚动条与横向滚动条修正残影/半行遮挡",
          'Terminal.Vertical.TScrollbar' in source and 'Terminal.Horizontal.TScrollbar' in source and 'log_hscroll' in source
          and 'self.log_scroll.grid(row=0, column=1' in source and 'self.log_hscroll.grid(row=1, column=0' in source)
    check("克隆：增加多镜像候选、归档通道、探测与超时进程组终止",
          all(token in source for token in ("REPO_ARCHIVE_URL", "GITHUB_EXTRA_MIRRORS", "github_archive_candidates",
                                           "_probe_repo_url", "_extract_archive", "_download_file"))
          and 'timeout=600.0' in source and 'start_new_session=True' in source and 'killpg' in source)
    check("克隆：失败时给出明确诊断（DNS/镜像前缀/手动 clone 指引）",
          "所有 git 与归档通道都不可用" in source and "网络与镜像" in source and "git clone" in source)
    m = app.MirrorConfig.from_config(app.default_config(app.ConfigStore().home))
    archive = m.github_archive_candidates()
    check("克隆默认配置：至少包含官方 git 与官方归档兜底，且可回退",
          len(m.github_candidates()) >= 2 and len(archive) >= 2
          and archive[-1][1] == app.REPO_ARCHIVE_URL and archive[-1][2] is True)
    cfg_off = dict(app.default_config(app.ConfigStore().home), use_domestic_mirrors=False)
    m_off = app.MirrorConfig.from_config(cfg_off)
    check("克隆关闭国内源：git 与归档都只用官方通道", 
          len(m_off.github_candidates()) == 1 and len(m_off.github_archive_candidates()) == 1
          and m_off.github_archive_candidates()[0][1] == app.REPO_ARCHIVE_URL)
    cfg_nofb = dict(app.default_config(app.ConfigStore().home), fallback_to_official=False)
    m_nofb = app.MirrorConfig.from_config(cfg_nofb)
    check("克隆关闭自动回退：候选列表不含官方通道", 
          all(not item[2] for item in m_nofb.github_candidates())
          and all(not item[2] for item in m_nofb.github_archive_candidates()))

def main():
    print("=" * 72)
    print("YuE2 Mac Manager 静态/结构自检（不启动 Tk、不联网、不运行 Mac 命令）")
    print("=" * 72)
    print("[1] 文件、语法与文档示例")
    required = [MAIN, BRIDGE, GUIDE, BUILD, REQDEV, READMEFILE, REMOTE, ROOT / "PLAN.md", ROOT / "tests" / "smoke_check.py"]
    absent = [str(p.relative_to(ROOT)) for p in required if not p.is_file() or p.stat().st_size == 0]
    check("文件：全部交付物存在且非空", not absent, str(absent))
    sources = {}
    for path in (MAIN, BRIDGE, ROOT / "tests" / "smoke_check.py"):
        try:
            sources[path] = compile_path(path)
            check(f"语法：{path.name} 编译通过", True)
        except Exception as exc:
            check(f"语法：{path.name} 编译通过", False, repr(exc))
            sources[path] = ""
    print("[2] 导入主模块并检查依赖/镜像配置")
    try:
        app = load_main()
        check("导入：主模块可导入（不启动 Tk、不执行安装）", True)
    except Exception as exc:
        check("导入：主模块可导入（不启动 Tk、不执行安装）", False, repr(exc))
        return finish()
    tree = ast.parse(sources[MAIN])
    print("[3] AST：界面回调、未定义函数、自引用、主题设计")
    analyze_ast(app, tree, sources[MAIN])
    check_theme_design(app, tree, sources[MAIN])
    check_dynamic_constants(app)
    print("[4] AST：网络路径与硬编码源检查")
    check_url_literals(tree, sources[MAIN])
    print("[5] 进度、日志与克隆修复检查")
    check_progress_log_clone(app, tree, sources[MAIN])
    print("[6] 构建脚本、README、远程 agent 说明书")
    check_docs_and_build(app)
    return finish()


def finish():
    passed = sum(1 for _n, ok, _d in RESULTS if ok)
    failed = [(n, d) for n, ok, d in RESULTS if not ok]
    print("=" * 72)
    print(f"结果：{passed}/{len(RESULTS)} 项通过，{len(failed)} 项失败。")
    if failed:
        for name, detail in failed:
            print(f"  [FAIL] {name} — {detail}")
        print("静态自检未通过，请修复后重跑：python tests/smoke_check.py")
        return 1
    print("静态自检全部通过。注意：这不代表已在真实 Mac 上验证窗口、macOS 命令、真实安装/生成或 .app/.dmg 构建。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
