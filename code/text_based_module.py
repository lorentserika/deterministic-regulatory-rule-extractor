import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import log_to_language_model as log
import simplify_analysis_promt as simp_analysis
import requests
import run_manifest as run_m
import api_conversation
import run_passB
import run_merge_passB
import make_passB_batch_input
import merge_passB_outputs
import subprocess, sys
from pathlib import Path

class App(tk.Tk):
    def __init__(self):
        super().__init__()

        self.title("Ontology-Based Query System with Pyke")
        self.state("zoomed")

        self._build_menu()
        self._build_ribbon()
        self._build_main_area()
        self._build_statusbar()

        self.doc_counter = 0
        self.new_document()

    # =========================
    # UI BUILDERS
    # =========================
    def _build_menu(self):
        menubar = tk.Menu(self)

        file_menu = tk.Menu(menubar, tearoff=False)
        file_menu.add_command(label="Login", command=lambda: self.login_window())
        file_menu.add_command(label="New", accelerator="Ctrl+N", command=self.new_document)
        file_menu.add_command(label="Open...", accelerator="Ctrl+O", command=self.open_file)
        file_menu.add_command(label="Save", accelerator="Ctrl+S", command=self.save_file)
        file_menu.add_command(label="Save As...", command=self.save_file_as)
        file_menu.add_separator()
        file_menu.add_command(label="Close Tab", accelerator="Ctrl+W", command=self.close_active_tab)
        file_menu.add_separator()
        file_menu.add_command(label="Open in New Window", command=self.open_in_new_window)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.quit)

        edit_menu = tk.Menu(menubar, tearoff=False)
        edit_menu.add_command(label="Simplify text for analysis", command=lambda: self.simplify_analisys())
        edit_menu.add_command(label="Semantic analysis", command=lambda: self.semantic_analysis())
        edit_menu.add_command(label="Cut", accelerator="Ctrl+X",
                              command=lambda: self._event_to_active_text("<<Cut>>"))
        edit_menu.add_command(label="Copy", accelerator="Ctrl+C",
                              command=lambda: self._event_to_active_text("<<Copy>>"))
        edit_menu.add_command(label="Paste", accelerator="Ctrl+V",
                              command=lambda: self._event_to_active_text("<<Paste>>"))

        tools_menu = tk.Menu(menubar, tearoff=False)
        tools_menu.add_command(label="Run Query (F5)", command=self.run_query)
        tools_menu.add_command(label="Validate Ontology", command=self.validate_ontology)
        tools_menu.add_command(label="Export Results", command=self.export_results)

        help_menu = tk.Menu(menubar, tearoff=False)
        help_menu.add_command(label="About", command=self.about)

        menubar.add_cascade(label="File", menu=file_menu)
        menubar.add_cascade(label="Edit", menu=edit_menu)
        menubar.add_cascade(label="Tools", menu=tools_menu)
        menubar.add_cascade(label="Help", menu=help_menu)

        self.config(menu=menubar)

        # Kiirklahvid
        self.bind_all("<Control-n>", lambda e: self.new_document())
        self.bind_all("<Control-o>", lambda e: self.open_file())
        self.bind_all("<Control-s>", lambda e: self.save_file())
        self.bind_all("<Control-w>", lambda e: self.close_active_tab())
        self.bind_all("<F5>", lambda e: self.run_query())

    def _build_ribbon(self):
        self.ribbon = ttk.Frame(self, padding=(8, 6))
        self.ribbon.pack(side="top", fill="x")

        file_group = ttk.Labelframe(self.ribbon, text="File", padding=6)
        file_group.pack(side="left", padx=(0, 8))

        ttk.Button(file_group, text="New", command=self.new_document).grid(row=0, column=0, padx=3, pady=3)
        ttk.Button(file_group, text="Open", command=self.open_file).grid(row=0, column=1, padx=3, pady=3)
        ttk.Button(file_group, text="Save", command=self.save_file).grid(row=0, column=2, padx=3, pady=3)
        ttk.Button(file_group, text="Close Tab", command=self.close_active_tab).grid(row=0, column=3, padx=3, pady=3)

        tools_group = ttk.Labelframe(self.ribbon, text="Ontology Tools", padding=6)
        tools_group.pack(side="left", padx=(0, 8))

        ttk.Button(tools_group, text="Run Query (F5)", command=self.run_query).grid(row=0, column=0, padx=3, pady=3)
        ttk.Button(tools_group, text="Validate", command=self.validate_ontology).grid(row=0, column=1, padx=3, pady=3)
        ttk.Button(tools_group, text="Export", command=self.export_results).grid(row=0, column=2, padx=3, pady=3)

        view_group = ttk.Labelframe(self.ribbon, text="Window", padding=6)
        view_group.pack(side="left")

        ttk.Button(view_group, text="New Tab", command=self.new_document).grid(row=0, column=0, padx=3, pady=3)
        ttk.Button(view_group, text="Open in New Window", command=self.open_in_new_window).grid(row=0, column=1, padx=3, pady=3)

    def _build_main_area(self):
        main = ttk.Frame(self)
        main.pack(side="top", fill="both", expand=True)

        self.paned = ttk.Panedwindow(main, orient="horizontal")
        self.paned.pack(fill="both", expand=True)

        self.left_panel = ttk.Frame(self.paned, padding=8)
        self._build_left_panel(self.left_panel)

        self.right_panel = ttk.Frame(self.paned, padding=0)
        self.notebook = ttk.Notebook(self.right_panel)
        self.notebook.pack(fill="both", expand=True)

        self.paned.add(self.left_panel, weight=1)
        self.paned.add(self.right_panel, weight=6)

        self._setup_notebook_close_button()

    def _build_left_panel(self, parent):
        ttk.Label(parent, text="Actions", font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(0, 6))

        ttk.Button(parent, text="Run Query", command=self.run_query).pack(fill="x", pady=3)
        ttk.Button(parent, text="Validate Ontology", command=self.validate_ontology).pack(fill="x", pady=3)
        ttk.Button(parent, text="Export Results", command=self.export_results).pack(fill="x", pady=3)

        ttk.Separator(parent).pack(fill="x", pady=10)

        ttk.Label(parent, text="Documents", font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(0, 6))
        ttk.Button(parent, text="New Document", command=self.new_document).pack(fill="x", pady=3)
        ttk.Button(parent, text="Close Active Tab", command=self.close_active_tab).pack(fill="x", pady=3)

    def _build_statusbar(self):
        self.status = tk.StringVar(value="Ready.")
        bar = ttk.Frame(self, padding=(8, 4))
        bar.pack(side="bottom", fill="x")
        ttk.Label(bar, textvariable=self.status).pack(side="left")

    def login_window(self):
        creds = log.ask_login()

        if creds is None:
            print("Login cancelled")
            return

        print('olen siin')



    def simplify_analisys(self):
        tab=(self.get_active_tab())
        print(tab.filepath)
        print("Use AI Tool")
        subprocess.run(
            [sys.executable, "run_pipeline.py", "--input", tab.filepath, "--doc-id", "DOC2026_01"],
            check=True
        )
        #run_m.run_make_manifest(tab.filepath)
        #api_conversation.run_batch_passA()
        #make_passB_batch_input.run_make_passB_batch_input()
        #run_passB.run_make_passB_batch_input()
        #run_merge_passB.run_merge_passB_outputs()


        print("simplifying analisys is finished")
        if not self.notebook.tabs():
            return


    def semantic_analysis(self):
        ROOT = Path(__file__).resolve().parent
        OUT = ROOT / "out"
        PY = sys.executable
        batchB=OUT / "master_rules_table_verified.xlsx"
        if not batchB.exists():
            subprocess.run(
                [
                    PY, "verify_fix_reverify_batches.py",
                   # "--passA-output", str(passA_output),
                   # "--out", str(batchB),
                   # "--doc-id", args.doc_id,
                ],
                check=True,
            )
        print("semantic analysis is finished")
        return



    # =========================
    # NOTEBOOK: CLOSE (×) BUTTON
    # =========================
    def _setup_notebook_close_button(self):
        style = ttk.Style(self)

        # ✅ defineeri CustomNotebook (muidu saad "Layout ... not found")
        style.layout("CustomNotebook", style.layout("TNotebook"))

        # Väike X-ikoon (PhotoImage base64) — hoia viited self.* küljes!
        self._img_close = tk.PhotoImage(data="""
            R0lGODlhCQAJAIAAAP///wAAACH5BAEAAAAALAAAAAAJAAkAAAIRhI8Wy6zd
            2n2JzWm1zC0FADs=
        """)
        self._img_close_active = tk.PhotoImage(data="""
            R0lGODlhCQAJAIAAAP8AAP///yH5BAEAAAAALAAAAAAJAAkAAAIRhI8Wy6zd
            2n2JzWm1zC0FADs=
        """)

        style.element_create(
            "close", "image", self._img_close,
            ("active", self._img_close_active),
            border=8, sticky=""
        )

        style.layout("CustomNotebook.Tab", [
            ("Notebook.tab", {
                "sticky": "nswe",
                "children": [
                    ("Notebook.padding", {
                        "side": "top",
                        "sticky": "nswe",
                        "children": [
                            ("Notebook.focus", {
                                "side": "top",
                                "sticky": "nswe",
                                "children": [
                                    ("Notebook.label", {"side": "left", "sticky": ""}),
                                    ("close", {"side": "left", "sticky": ""}),
                                ]
                            })
                        ]
                    })
                ]
            })
        ])

        self.notebook.configure(style="CustomNotebook")
        self.notebook.bind("<Button-1>", self._on_notebook_click, True)

    def _on_notebook_click(self, event):
        if not self.notebook.tabs():
            return

        element = self.notebook.identify(event.x, event.y)
        try:
            index = self.notebook.index(f"@{event.x},{event.y}")
        except tk.TclError:
            return

        if element == "close":
            self.close_tab_by_index(index)
            return "break"

    # =========================
    # DOCUMENT / TAB MANAGEMENT
    # =========================
    def new_document(self):
        self.doc_counter += 1
        title = f"Document {self.doc_counter}"

        tab = ttk.Frame(self.notebook)

        text_frame = ttk.Frame(tab)
        text_frame.pack(fill="both", expand=True)

        yscroll = ttk.Scrollbar(text_frame, orient="vertical")
        yscroll.pack(side="right", fill="y")

        text = tk.Text(text_frame, wrap="word", undo=True, yscrollcommand=yscroll.set)
        text.pack(side="left", fill="both", expand=True)
        yscroll.config(command=text.yview)

        tab.filepath = None
        tab.text_widget = text
        tab.dirty = False  # ✅ oma dirty flag

        # Modified tracking
        text.edit_modified(False)
        text.bind("<<Modified>>", lambda e, t=text, tb=tab: self._on_text_modified(t, tb))

        self.notebook.add(tab, text=title)
        self.notebook.select(tab)
        self._set_status(f"Created {title}")

    def _on_text_modified(self, text_widget: tk.Text, tab):
        # Kas muutus juhtus?
        if text_widget.edit_modified():
            if not tab.dirty:
                tab.dirty = True
                title = self.notebook.tab(tab, "text")
                if title and not title.endswith(" *"):
                    self.notebook.tab(tab, text=title + " *")

        # väga oluline: reset trigger (muidu jääb event korduma)
        text_widget.edit_modified(False)

    def get_active_tab(self):
        tab_id = self.notebook.select()
        return self.nametowidget(tab_id) if tab_id else None

    def get_active_text(self):
        tab = self.get_active_tab()
        return getattr(tab, "text_widget", None) if tab else None

    def close_tab_by_index(self, index: int):
        tab_id = self.notebook.tabs()[index]
        tab = self.nametowidget(tab_id)
        self._close_tab_with_prompt(tab)

    def close_active_tab(self):
        tab = self.get_active_tab()
        if tab:
            self._close_tab_with_prompt(tab)

    def _close_tab_with_prompt(self, tab):
        text = getattr(tab, "text_widget", None)
        if not text:
            self.notebook.forget(tab)
            return

        tab_title = self.notebook.tab(tab, "text") or "Untitled"

        modified = bool(getattr(tab, "dirty", False))

        if modified:
            answer = messagebox.askyesnocancel(
                "Save changes?",
                f"Do you want to save changes to '{tab_title.rstrip(' *')}'?"
            )
            if answer is None:
                return  # Cancel

            if answer is True:
                ok = self._save_tab(tab)
                if not ok:
                    return  # Save as cancelled => don't close

        self.notebook.forget(tab)
        self._set_status(f"Closed: {tab_title}")

    # =========================
    # FILE OPS
    # =========================
    def open_file(self):
        path = filedialog.askopenfilename(
            title="Open file",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")]
        )
        if not path:
            return

        self.new_document()
        tab = self.get_active_tab()
        text = self.get_active_text()

        try:
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()

            text.delete("1.0", "end")
            text.insert("1.0", content)

            tab.filepath = path
            tab.dirty = False
            text.edit_modified(False)

            filename = path.split("/")[-1].split("\\")[-1]
            self.notebook.tab(tab, text=filename)
            self._set_status(f"Opened: {path}")
        except Exception as e:
            messagebox.showerror("Open error", str(e))

    def save_file(self):
        tab = self.get_active_tab()
        if tab:
            self._save_tab(tab)

    def save_file_as(self):
        tab = self.get_active_tab()
        if not tab:
            return

        # Sunni Save As
        tab.filepath = None
        self._save_tab(tab)

    def _save_tab(self, tab) -> bool:
        text = getattr(tab, "text_widget", None)
        if not text:
            return True

        path = getattr(tab, "filepath", None)

        if not path:
            path = filedialog.asksaveasfilename(
                title="Save as",
                defaultextension=".txt",
                filetypes=[("Text files", "*.txt"), ("All files", "*.*")]
            )
            if not path:
                return False

            tab.filepath = path
            filename = path.split("/")[-1].split("\\")[-1]
            self.notebook.tab(tab, text=filename)

        try:
            content = text.get("1.0", "end-1c")
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)

            # reset dirty + remove star
            tab.dirty = False
            text.edit_modified(False)

            title = self.notebook.tab(tab, "text")
            if title.endswith(" *"):
                self.notebook.tab(tab, text=title[:-2])

            self._set_status(f"Saved: {path}")
            return True
        except Exception as e:
            messagebox.showerror("Save error", str(e))
            return False

    def open_in_new_window(self):
        tab = self.get_active_tab()
        text = self.get_active_text()
        if not tab or not text:
            return

        win = tk.Toplevel(self)
        win.title(self.notebook.tab(tab, "text"))
        win.geometry("900x600")

        yscroll = ttk.Scrollbar(win, orient="vertical")
        yscroll.pack(side="right", fill="y")

        t = tk.Text(win, wrap="word", undo=True, yscrollcommand=yscroll.set)
        t.pack(side="left", fill="both", expand=True)
        yscroll.config(command=t.yview)

        t.insert("1.0", text.get("1.0", "end-1c"))
        self._set_status("Opened active document in a new window.")

    # =========================
    # ACTIONS / METHOD STUBS
    # =========================
    def run_query(self):
        text = self.get_active_text()
        query_text = text.get("1.0", "end-1c") if text else ""
        self._set_status("Run Query invoked. (Stub)")
        messagebox.showinfo("Run Query", "Siin kutsutakse välja sinu päringu meetod.\n\n(Hetkel stub)")

    def validate_ontology(self):
        self._set_status("Validate Ontology invoked. (Stub)")
        messagebox.showinfo("Validate", "Siin käib ontoloogia valideerimine.\n\n(Hetkel stub)")

    def export_results(self):
        self._set_status("Export Results invoked. (Stub)")
        messagebox.showinfo("Export", "Siin käib ekspordi loogika.\n\n(Hetkel stub)")

    def about(self):
        messagebox.showinfo(
            "About",
            "Ontology-Based Query System UI skeleton\n"
            "Menu + Ribbon + Tabs + close (×) + save prompt\n"
        )

    # =========================
    # HELPERS
    # =========================
    def _set_status(self, msg: str):
        self.status.set(msg)

    def _event_to_active_text(self, virtual_event: str):
        text = self.get_active_text()
        if text:
            text.event_generate(virtual_event)


if __name__ == "__main__":
    app = App()
    app.mainloop()
