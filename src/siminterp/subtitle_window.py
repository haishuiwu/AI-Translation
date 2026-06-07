from __future__ import annotations

import tkinter as tk

from .subtitles import SubtitleBuffer


class SubtitleWindow:
    """A small always-on-top subtitle window synchronized with the main GUI."""

    def __init__(
        self,
        root: tk.Tk,
        buffer: SubtitleBuffer,
        *,
        font_size: int = 20,
        always_on_top: bool = True,
        show_source: bool = False,
        show_stability: bool = True,
    ) -> None:
        self.root = root
        self.buffer = buffer
        self.font_size = font_size
        self.always_on_top = always_on_top
        self.show_source = show_source
        self.show_stability = show_stability
        self.window: tk.Toplevel | None = None
        self.text: tk.Text | None = None

    def is_open(self) -> bool:
        return self.window is not None and self.window.winfo_exists()

    def open(self) -> None:
        if self.is_open():
            assert self.window is not None
            self.window.deiconify()
            self.window.lift()
            self.update()
            return

        window = tk.Toplevel(self.root)
        window.title("中文字幕")
        window.geometry("760x220+120+120")
        window.configure(bg="#111111")
        window.attributes("-topmost", bool(self.always_on_top))
        window.protocol("WM_DELETE_WINDOW", self.close)

        text = tk.Text(
            window,
            bg="#111111",
            fg="#ffffff",
            insertbackground="#ffffff",
            relief="flat",
            wrap="word",
            font=("", self.font_size),
            padx=18,
            pady=14,
        )
        text.pack(fill="both", expand=True)
        text.tag_configure("source", foreground="#9ca3af")
        text.tag_configure("partial", foreground="#bfdbfe")
        text.tag_configure("unstable", foreground="#bfdbfe")
        text.tag_configure("final", foreground="#ffffff")
        text.tag_configure("translated", foreground="#ffffff")
        text.tag_configure("stable", foreground="#dcfce7")
        text.tag_configure("revised", foreground="#fde68a", background="#78350f")
        text.tag_configure("locked", foreground="#fef3c7", background="#713f12")
        text.configure(state=tk.DISABLED)

        self.window = window
        self.text = text
        self.update()

    def close(self) -> None:
        if self.window is not None and self.window.winfo_exists():
            self.window.destroy()
        self.window = None
        self.text = None

    def set_always_on_top(self, enabled: bool) -> None:
        self.always_on_top = enabled
        if self.is_open():
            assert self.window is not None
            self.window.attributes("-topmost", bool(enabled))

    def set_show_source(self, enabled: bool) -> None:
        self.show_source = enabled
        self.update()

    def set_show_stability(self, enabled: bool) -> None:
        self.show_stability = enabled
        self.update()

    def set_font_size(self, font_size: int) -> None:
        self.font_size = font_size
        if self.text is not None:
            self.text.configure(font=("", self.font_size))
        self.update()

    def update(self) -> None:
        if self.text is None:
            return
        lines = self.buffer.render_recent_lines(
            show_source=self.show_source,
            show_stability=self.show_stability,
        )
        self.text.configure(state=tk.NORMAL)
        self.text.delete("1.0", tk.END)
        for index, line in enumerate(lines):
            if index:
                self.text.insert(tk.END, "\n")
            if line.text:
                self.text.insert(tk.END, line.text, line.role)
        self.text.configure(state=tk.DISABLED)
