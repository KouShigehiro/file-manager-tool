# -*- coding: utf-8 -*-
"""
文件管理工具
功能1：重复文件检测（哈希比对）+ 缩略图显示 + 批量删除
功能2：批量重命名（0000-1000 数字前缀，保留扩展名）
"""

import os
import hashlib
import threading
import tempfile
import shutil
from pathlib import Path

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from PIL import Image, ImageTk, UnidentifiedImageError


IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tiff", ".ico"}


def file_md5(path, chunk_size=1 << 20):
    """计算文件 MD5。"""
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(chunk_size), b""):
            h.update(chunk)
    return h.hexdigest()


def is_image(path):
    return Path(path).suffix.lower() in IMAGE_EXTS


class DuplicateScannerTab(ttk.Frame):
    """功能1：重复文件检测。"""

    THUMB_SIZE = (96, 96)

    def __init__(self, master):
        super().__init__(master)
        self.directory = tk.StringVar()
        self.dup_groups = []          # [(hash, [paths...]), ...]
        self.thumb_cache = {}         # path -> PhotoImage
        self.check_vars = {}          # path -> BooleanVar
        self._stop = False

        self._build_ui()

    def _build_ui(self):
        # 顶部工具栏
        top = ttk.Frame(self, padding=8)
        top.pack(fill=tk.X)

        ttk.Button(top, text="选择文件夹", command=self.choose_dir).pack(side=tk.LEFT)
        ttk.Entry(top, textvariable=self.directory).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=8
        )
        self.scan_btn = ttk.Button(top, text="开始扫描", command=self.start_scan)
        self.scan_btn.pack(side=tk.LEFT)
        self.stop_btn = ttk.Button(top, text="停止", command=self.stop_scan, state=tk.DISABLED)
        self.stop_btn.pack(side=tk.LEFT, padx=(4, 0))

        self.progress = ttk.Progressbar(self, mode="determinate")
        self.progress.pack(fill=tk.X, padx=8)

        self.status = ttk.Label(self, text="请选择文件夹后开始扫描", anchor=tk.W)
        self.status.pack(fill=tk.X, padx=8, pady=4)

        # 主体：左列表 + 右缩略图
        body = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        body.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))

        left = ttk.Frame(body)
        body.add(left, weight=3)

        # 列表带滚动条
        list_outer = ttk.Frame(left)
        list_outer.pack(fill=tk.BOTH, expand=True)
        self.tree = ttk.Treeview(
            list_outer,
            columns=("size", "path"),
            show="tree headings",
            selectmode="extended",
        )
        self.tree.heading("#0", text="重复组 / 文件")
        self.tree.heading("size", text="大小")
        self.tree.heading("path", text="路径")
        self.tree.column("#0", width=320)
        self.tree.column("size", width=80, anchor=tk.E)
        self.tree.column("path", width=400)
        vsb = ttk.Scrollbar(list_outer, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(list_outer, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        list_outer.rowconfigure(0, weight=1)
        list_outer.columnconfigure(0, weight=1)
        self.tree.bind("<<TreeviewSelect>>", self.on_select)

        # 右侧：缩略图区
        right = ttk.Frame(body, width=260)
        body.add(right, weight=1)

        ttk.Label(right, text="缩略图预览", font=("Segoe UI", 10, "bold")).pack(anchor=tk.W, pady=(0, 4))
        self.thumb_canvas = tk.Canvas(right, bg="#f0f0f0", highlightthickness=0)
        self.thumb_canvas.pack(fill=tk.BOTH, expand=True)
        self.thumb_label = ttk.Label(right, text="", wraplength=240, justify=tk.LEFT)
        self.thumb_label.pack(fill=tk.X, pady=(4, 0))

        # 底部操作
        bottom = ttk.Frame(self, padding=(8, 0, 8, 8))
        bottom.pack(fill=tk.X)

        ttk.Button(bottom, text="全选当前组", command=self.select_current_group).pack(side=tk.LEFT)
        ttk.Button(bottom, text="反选当前组", command=self.invert_current_group).pack(side=tk.LEFT, padx=4)
        ttk.Button(
            bottom, text="删除选中文件",
            style="Accent.TButton",
            command=self.delete_selected,
        ).pack(side=tk.RIGHT)

    # ---- 文件夹 ----
    def choose_dir(self):
        d = filedialog.askdirectory(initialdir=self.directory.get() or os.getcwd())
        if d:
            self.directory.set(d)

    # ---- 扫描 ----
    def start_scan(self):
        d = self.directory.get().strip()
        if not d or not os.path.isdir(d):
            messagebox.showerror("错误", "请选择有效的文件夹")
            return

        # 清空
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.dup_groups.clear()
        self.thumb_cache.clear()
        self.check_vars.clear()
        self.thumb_canvas.delete("all")
        self.thumb_label.config(text="")

        self._stop = False
        self.scan_btn.config(state=tk.DISABLED)
        self.stop_btn.config(state=tk.NORMAL)
        threading.Thread(target=self._scan_worker, args=(d,), daemon=True).start()

    def stop_scan(self):
        self._stop = True

    def _scan_worker(self, directory):
        try:
            # 1. 收集所有文件，按大小分组
            size_map = {}
            all_files = 0
            for root, _dirs, files in os.walk(directory):
                for name in files:
                    if self._stop:
                        return
                    p = os.path.join(root, name)
                    try:
                        sz = os.path.getsize(p)
                    except OSError:
                        continue
                    size_map.setdefault(sz, []).append(p)
                    all_files += 1

            # 2. 对大小相同的文件计算 MD5
            candidates = [paths for paths in size_map.values() if len(paths) > 1]
            hash_map = {}
            done = 0
            for paths in candidates:
                for p in paths:
                    if self._stop:
                        return
                    try:
                        h = file_md5(p)
                    except OSError:
                        continue
                    hash_map.setdefault((h, os.path.getsize(p)), []).append(p)
                    done += 1
                    if done % 5 == 0:
                        self.after(0, self._update_progress, done, len(candidates) and sum(len(p) for p in candidates))

            # 3. 过滤出真正的重复组
            self.dup_groups = [
                (key, sorted(paths)) for key, paths in hash_map.items() if len(paths) > 1
            ]
            self.after(0, self._scan_done)
        except Exception as e:
            self.after(0, lambda: messagebox.showerror("扫描出错", str(e)))
            self.after(0, self._scan_finalize)

    def _update_progress(self, done, total):
        if total > 0:
            self.progress["value"] = done / total * 100
            self.status.config(text=f"正在计算哈希：{done}/{total}")

    def _scan_done(self):
        self.progress["value"] = 100
        # 渲染分组
        for i, (key, paths) in enumerate(self.dup_groups, start=1):
            sz = key[1]
            size_str = self._human_size(sz)
            group_id = self.tree.insert(
                "", "end",
                text=f"组 {i}  ({len(paths)} 个重复, {size_str})",
                values=("", ""),
                open=False,
            )
            for p in paths:
                self.tree.insert(
                    group_id, "end",
                    text=os.path.basename(p),
                    values=(size_str, p),
                )
        self.status.config(text=f"扫描完成：共 {len(self.dup_groups)} 组重复")
        self._scan_finalize()

    def _scan_finalize(self):
        self.scan_btn.config(state=tk.NORMAL)
        self.stop_btn.config(state=tk.DISABLED)
        self.progress["value"] = 0

    @staticmethod
    def _human_size(n):
        for unit in ("B", "KB", "MB", "GB"):
            if n < 1024:
                return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
            n /= 1024
        return f"{n:.1f} TB"

    # ---- 选择与缩略图 ----
    def on_select(self, _evt=None):
        sel = self.tree.selection()
        if not sel:
            return
        item = sel[-1]
        path = self.tree.set(item).get("path")
        self._show_thumb(path)

    def _show_thumb(self, path):
        self.thumb_canvas.delete("all")
        if not path or not os.path.isfile(path):
            self.thumb_label.config(text="")
            return

        info = f"文件：{os.path.basename(path)}\n路径：{path}"
        if is_image(path):
            try:
                img = Image.open(path)
                img.thumbnail(self.THUMB_SIZE)
                # 白底（处理透明 png）
                bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
                bg.paste(img, mask=img.split()[-1] if img.mode in ("RGBA", "LA") else None)
                photo = ImageTk.PhotoImage(bg.convert("RGB"))
                self.thumb_cache[path] = photo
                cw = self.thumb_canvas.winfo_width() or 240
                ch = self.thumb_canvas.winfo_height() or 200
                x = max(photo.width(), cw) // 2
                y = max(photo.height(), ch) // 2
                self.thumb_canvas.create_image(x, y, image=photo, anchor=tk.CENTER)
            except (UnidentifiedImageError, OSError) as e:
                self.thumb_label.config(text=info + f"\n[无法读取图像: {e}]")
                return
        self.thumb_label.config(text=info)

    # ---- 选中相关 ----
    def _get_selected_files(self):
        sel = self.tree.selection()
        files = []
        for it in sel:
            path = self.tree.set(it).get("path")
            if path:
                files.append(path)
        return files

    def _current_group_children(self):
        sel = self.tree.selection()
        if not sel:
            return []
        item = sel[0]
        parent = self.tree.parent(item)
        target = parent if parent else item
        return self.tree.get_children(target)

    def select_current_group(self):
        children = self._current_group_children()
        if children:
            self.tree.selection_set(children)

    def invert_current_group(self):
        children = self._current_group_children()
        cur = set(self.tree.selection())
        new = [c for c in children if c not in cur]
        # 同时取消当前已选
        self.tree.selection_set(new)

    def delete_selected(self):
        files = self._get_selected_files()
        if not files:
            messagebox.showinfo("提示", "请先在列表中选择要删除的文件")
            return
        if not messagebox.askyesno(
            "确认删除",
            f"将永久删除 {len(files)} 个文件，确定继续吗？",
        ):
            return

        ok = 0
        failed = []
        for f in files:
            try:
                os.remove(f)
                ok += 1
            except OSError as e:
                failed.append((f, str(e)))

        # 从树中移除已删除的项
        remaining = set(self.tree.selection())
        for it in list(remaining):
            path = self.tree.set(it).get("path")
            if path and not os.path.exists(path):
                parent = self.tree.parent(it)
                self.tree.delete(it)
                # 若组为空，移除组
                if parent and not self.tree.get_children(parent):
                    self.tree.delete(parent)

        self.thumb_canvas.delete("all")
        self.thumb_label.config(text="")

        msg = f"已删除 {ok} 个文件。"
        if failed:
            msg += f"\n失败 {len(failed)} 个：\n" + "\n".join(f"{p}: {e}" for p, e in failed[:5])
        messagebox.showinfo("删除结果", msg)


class RenameTab(ttk.Frame):
    """功能2：批量重命名。"""

    def __init__(self, master):
        super().__init__(master)
        self.directory = tk.StringVar()
        self.start_num = tk.IntVar(value=0)
        self.end_num = tk.IntVar(value=1000)
        self.padding = tk.IntVar(value=4)
        self.preview_data = []  # [(old, new), ...]

        self._build_ui()

    def _build_ui(self):
        top = ttk.Frame(self, padding=8)
        top.pack(fill=tk.X)

        ttk.Button(top, text="选择文件夹", command=self.choose_dir).pack(side=tk.LEFT)
        ttk.Entry(top, textvariable=self.directory).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=8
        )

        opts = ttk.Frame(self, padding=(8, 0))
        opts.pack(fill=tk.X)

        ttk.Label(opts, text="起始编号：").grid(row=0, column=0, sticky=tk.W)
        ttk.Spinbox(opts, from_=0, to=99999, textvariable=self.start_num, width=8).grid(row=0, column=1, sticky=tk.W, padx=(0, 12))

        ttk.Label(opts, text="结束编号：").grid(row=0, column=2, sticky=tk.W)
        ttk.Spinbox(opts, from_=0, to=99999, textvariable=self.end_num, width=8).grid(row=0, column=3, sticky=tk.W, padx=(0, 12))

        ttk.Label(opts, text="数字位数：").grid(row=0, column=4, sticky=tk.W)
        ttk.Spinbox(opts, from_=1, to=8, textvariable=self.padding, width=6).grid(row=0, column=5, sticky=tk.W, padx=(0, 12))

        ttk.Label(opts, text="（数字位数=4 → 0000, 0001...）", foreground="gray").grid(row=0, column=6, sticky=tk.W)

        btns = ttk.Frame(self, padding=(8, 8))
        btns.pack(fill=tk.X)
        ttk.Button(btns, text="预览", command=self.preview).pack(side=tk.LEFT)
        ttk.Button(btns, text="执行重命名", style="Accent.TButton", command=self.do_rename).pack(side=tk.LEFT, padx=8)

        self.status = ttk.Label(self, text="选择文件夹并预览后将显示重命名计划", anchor=tk.W)
        self.status.pack(fill=tk.X, padx=8)

        # 预览列表
        list_outer = ttk.Frame(self, padding=8)
        list_outer.pack(fill=tk.BOTH, expand=True)

        cols = ("old", "new")
        self.tree = ttk.Treeview(list_outer, columns=cols, show="headings")
        self.tree.heading("old", text="原文件名")
        self.tree.heading("new", text="新文件名")
        self.tree.column("old", width=400, anchor=tk.W)
        self.tree.column("new", width=400, anchor=tk.W)
        vsb = ttk.Scrollbar(list_outer, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(list_outer, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        list_outer.rowconfigure(0, weight=1)
        list_outer.columnconfigure(0, weight=1)

    def choose_dir(self):
        d = filedialog.askdirectory(initialdir=self.directory.get() or os.getcwd())
        if d:
            self.directory.set(d)

    def _collect_files(self):
        d = self.directory.get().strip()
        if not d or not os.path.isdir(d):
            return None, "请选择有效的文件夹"
        files = []
        for name in sorted(os.listdir(d)):
            p = os.path.join(d, name)
            if os.path.isfile(p):
                files.append(name)
        return d, files

    def preview(self):
        d, files = self._collect_files()
        if d is None:
            messagebox.showerror("错误", files)
            return

        start = self.start_num.get()
        end = self.end_num.get()
        pad = self.padding.get()
        if end < start:
            messagebox.showerror("错误", "结束编号不能小于起始编号")
            return

        # 截取需要的数量
        needed = end - start + 1
        files_to_rename = files[:needed]

        for item in self.tree.get_children():
            self.tree.delete(item)

        self.preview_data = []
        for i, name in enumerate(files_to_rename):
            new_name = f"{start + i:0{pad}d}{Path(name).suffix}"
            # 跳过已符合的（避免无意义操作）
            self.tree.insert("", "end", values=(name, new_name))
            self.preview_data.append((name, new_name))

        skipped = len(files) - len(files_to_rename)
        msg = f"共 {len(files)} 个文件，将重命名 {len(self.preview_data)} 个"
        if skipped > 0:
            msg += f"，后 {skipped} 个超出范围未处理"
        self.status.config(text=msg)

    def do_rename(self):
        if not self.preview_data:
            messagebox.showinfo("提示", "请先点击“预览”查看重命名计划")
            return
        if not messagebox.askyesno("确认", f"将重命名 {len(self.preview_data)} 个文件，确定继续吗？"):
            return

        d = self.directory.get().strip()
        # 两阶段重命名：先全部改为临时名，避免冲突
        tmp_dir = tempfile.mkdtemp(dir=d)
        try:
            # 阶段1：原文件 -> 临时目录中的唯一名
            stage1 = []
            for old, new in self.preview_data:
                src = os.path.join(d, old)
                tmp = os.path.join(tmp_dir, f"__tmp_{os.getpid()}_{id(old)}__{old}")
                try:
                    shutil.move(src, tmp)
                    stage1.append((tmp, new))
                except OSError as e:
                    messagebox.showerror("重命名失败", f"移动文件失败：{old}\n{e}")
                    return

            # 阶段2：临时目录 -> 目标名
            ok = 0
            failed = []
            for tmp, new in stage1:
                dst = os.path.join(d, new)
                try:
                    shutil.move(tmp, dst)
                    ok += 1
                except OSError as e:
                    failed.append((new, str(e)))

            if failed:
                messagebox.showwarning(
                    "部分失败",
                    f"成功 {ok}，失败 {len(failed)}：\n" + "\n".join(f"{n}: {e}" for n, e in failed[:5]),
                )
            else:
                messagebox.showinfo("完成", f"成功重命名 {ok} 个文件")

            self.preview_data.clear()
            for item in self.tree.get_children():
                self.tree.delete(item)
            self.status.config(text=f"完成，已重命名 {ok} 个文件")
        finally:
            try:
                if not os.listdir(tmp_dir):
                    os.rmdir(tmp_dir)
            except OSError:
                pass


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("文件管理工具 - 重复检测 & 批量重命名")
        self.geometry("1000x680")
        self.minsize(800, 540)

        # 启用 Windows 主题的 Accent 按钮
        try:
            style = ttk.Style(self)
            style.theme_use("vista")
            style.configure("Accent.TButton", font=("Segoe UI", 9, "bold"))
        except tk.TclError:
            pass

        nb = ttk.Notebook(self)
        nb.pack(fill=tk.BOTH, expand=True)

        self.tab_dup = DuplicateScannerTab(nb)
        self.tab_rename = RenameTab(nb)
        nb.add(self.tab_dup, text="  重复文件检测  ")
        nb.add(self.tab_rename, text="  批量重命名  ")


if __name__ == "__main__":
    App().mainloop()
