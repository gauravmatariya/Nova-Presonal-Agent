"""Local settings for Nova's existing file and image finder."""
import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

settings = Path(os.environ["LOCALAPPDATA"]) / "Nova" / "search-folders.txt"
window = tk.Tk()
window.title("Nova · Search folders")
tk.Label(window, text="Folders Nova can search on this computer").pack(padx=16, pady=8)
folders = tk.Listbox(window, width=72, height=8)
folders.pack(padx=16)
if settings.exists():
    for line in settings.read_text(encoding="utf-8-sig").splitlines():
        if line.strip():
            folders.insert(tk.END, line.strip())


def add():
    selected = filedialog.askdirectory(parent=window, mustexist=True)
    if selected:
        path = Path(selected).resolve()
        if path == path.parent or str(path).startswith("\\\\"):
            messagebox.showinfo("Nova", "Choose a local folder inside a drive.")
        elif str(path) not in folders.get(0, tk.END):
            folders.insert(tk.END, str(path))


def save():
    import tempfile
    settings.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=settings.parent, delete=False) as pending:
        pending.write("\n".join(folders.get(0, tk.END)))
    os.replace(pending.name, settings)
    window.destroy()


buttons = tk.Frame(window)
buttons.pack(pady=10)
tk.Button(buttons, text="Add folder", command=add).pack(side=tk.LEFT)
tk.Button(buttons, text="Remove selected", command=lambda: [folders.delete(i) for i in reversed(folders.curselection())]).pack(side=tk.LEFT)
tk.Button(buttons, text="Save", command=save).pack(side=tk.LEFT)
window.mainloop()
