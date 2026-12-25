from pathlib import Path
p = Path('yue2_mac_manager.py')
t = p.read_text(encoding='utf-8')
NL = chr(10)
old = '''
    def on_generate_submit(self) -> None:
        if self._generation_active or self._submit_inflight or self._pending_generate_submit is not None:
            messagebox.showinfo("已有活动任务", "同一时间只允许一个排队/运行中的生成任务，避免 16GB Mac 内存打满。\n请等待当前任务完成或失败后再提交。", parent=self.root)
            return
        style = self.var_gen_style.get().strip()
        lyrics = self.gen_lyrics_text.get("1.0", "end-1c").strip()
        raw_seed = self.var_gen_seed.get().strip()
        if not style:
            messagebox.showwarning("缺少 Style", "Style 不能为空。", parent=self.root)
            return
        if not lyrics:
            messagebox.showwarning("缺少 Lyrics", "Lyrics 不能为空。支持 [Verse] / [Chorus] 等分段标签。", parent=self.root)
            return
        try:
            seed = int(raw_seed)
        except Exception:
            messagebox.showwarning("Seed 无效", "Seed 必须是整数，例如 42。", parent=self.root)
            return
        if self.bridge.is_running():
            self._do_generate_submit(style, lyrics, seed)
            return
        if not self._save_bridge_fields():
            return
        self._pending_generate_submit = (style, lyrics, seed)
'''.replace(chr(10), NL)
new = '''
    def _collect_generate_extras(self) -> Optional[Dict[str, Any]]:
        """收集并校验生成页的高级参数；返回 None 表示校验失败。"""
        cot = self.var_gen_cot.get().strip()
        instrumental = bool(self.var_gen_instrumental.get())
        style = self.var_gen_style.get().strip()
        lyrics = self.gen_lyrics_text.get("1.0", "end-1c").strip()
        if not style and not instrumental:
            messagebox.showwarning("缺少 Style", "Style 不能为空。", parent=self.root)
            return None
        if not lyrics and not instrumental:
            messagebox.showwarning("缺少 Lyrics", "Lyrics 不能为空；纯音乐可勾选 instrumental。", parent=self.root)
            return None
        extras: Dict[str, Any] = {"cot": cot, "instrumental": instrumental}
        abc = self.gen_abc_text.get("1.0", "end-1c").strip() if hasattr(self, "gen_abc_text") else ""
        if abc:
            if cot == "off":
                messagebox.showwarning("ABC 与模式冲突", "外部 ABC 谱要求 cot 为 full 或 melody。", parent=self.root)
                return None
            extras["abc"] = abc
        raw_max = self.var_gen_max_tokens.get().strip()
        if raw_max:
            try:
                max_tokens = int(raw_max)
            except ValueError:
                messagebox.showwarning("max_tokens 无效", "max_tokens 必须是正整数。", parent=self.root)
                return None
            if max_tokens < 1:
                messagebox.showwarning("max_tokens 无效", "max_tokens 必须 ≥ 1。", parent=self.root)
                return None
            extras["semantic_sampling"] = {"max_tokens": max_tokens}
        raw_cfg = self.var_gen_cfg_scale.get().strip()
        if raw_cfg:
            try:
                cfg = float(raw_cfg)
            except ValueError:
                messagebox.showwarning("cfg_scale 无效", "cfg_scale 必须是 0–20 之间的数字。", parent=self.root)
                return None
            if not (0 <= cfg <= 20):
                messagebox.showwarning("cfg_scale 无效", "cfg_scale 必须在 0–20 之间。", parent=self.root)
                return None
            extras["cfg_scale"] = cfg
        return extras

    def on_generate_submit(self) -> None:
        if self._generation_active or self._submit_inflight or self._pending_generate_submit is not None:
            messagebox.showinfo("已有活动任务", "同一时间只允许一个排队/运行中的生成任务，避免 16GB Mac 内存打满。\n请等待当前任务完成或失败后再提交。", parent=self.root)
            return
        style = self.var_gen_style.get().strip()
        lyrics = self.gen_lyrics_text.get("1.0", "end-1c").strip()
        raw_seed = self.var_gen_seed.get().strip()
        extras = self._collect_generate_extras()
        if extras is None:
            return
        if not style:
            style = "Instrumental music"
        try:
            seed = int(raw_seed)
        except Exception:
            messagebox.showwarning("Seed 无效", "Seed 必须是整数，例如 42。", parent=self.root)
            return
        if self.bridge.is_running():
            self._do_generate_submit(style, lyrics, seed, extras)
            return
        if not self._save_bridge_fields():
            return
        self._pending_generate_submit = (style, lyrics, seed, extras)
'''.replace(chr(10), NL)
assert old in t, 'on_generate_submit block missing'
t = t.replace(old, new, 1)

old2 = '    def _do_generate_submit(self, style: str, lyrics: str, seed: int) -> None:' + NL
new2 = '    def _do_generate_submit(self, style: str, lyrics: str, seed: int, extras: Optional[Dict[str, Any]] = None) -> None:' + NL
assert old2 in t
t = t.replace(old2, new2, 1)

old3 = '        self.runner.submit(self.client.submit, style, lyrics, seed, on_done=self._on_generate_submitted,' + NL
new3 = '        self.runner.submit(self.client.submit, style, lyrics, seed, extras, on_done=self._on_generate_submitted,' + NL
assert old3 in t
t = t.replace(old3, new3, 1)

old4 = '        style, lyrics, seed = pending' + NL + '        self._do_generate_submit(style, lyrics, seed)' + NL
new4 = '        style, lyrics, seed, extras = pending' + NL + '        self._do_generate_submit(style, lyrics, seed, extras)' + NL
assert old4 in t
t = t.replace(old4, new4, 1)

t = t.replace('self._pending_generate_submit: Optional[Tuple[str, str, int]] = None',
              'self._pending_generate_submit: Optional[Tuple[str, str, int, Dict[str, Any]]] = None', 1)
p.write_text(t, encoding='utf-8')
print('generate submit flow updated')
