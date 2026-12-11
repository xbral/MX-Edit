"""tone3000panel.py - TONE3000-Browser als rechte Spalte der NAM- und IR-Seite.

Sucht im oeffentlichen Katalog (tone3000.py, format "nam" oder "ir"), zeigt Bild, Name,
Ersteller und die Anzahl der Modelle. "Listen" oeffnet den offiziellen Preview-Player im
Browser (TONE3000 liefert keinen Audiodatei-Preview). "Download" laedt das erste Modell in
den System-Temp und ruft page.upload_paths(...) auf; die Seite legt es auf das Geraet und
raeumt die Temp-Datei danach ab.

page muss haben: ed, _tmp_files, upload_paths(paths, cleanup=, names=, on_done=); fuer
IRs ausserdem folder (die links gewaehlte IR-Pasta).
"""
import io, os, threading, webbrowser, tkinter as tk
from tkinter import ttk

import live as L
import tone3000 as T3K
import ui as U
from ui import PANEL, CARD, CARD_LO, ACCENT, TEXT, MUTED, DIM, DANGER, px
from ui import FONT_BOLD, FONT_HEAD, FONT_SMALL


class Tone3000Panel(tk.Frame):
    """Rechte Spalte: TONE3000-Katalog durchsuchen, anhoeren und herunterladen."""

    PAGE = T3K.PAGE_SIZE
    BAD = '<>:"/\\|?*'   # wie live._BAD_CHARS: Dateiname muss auch auf Windows taugen

    def __init__(self, parent, page, kind="nam"):
        super().__init__(parent, bg=PANEL)
        self.kind = "ir" if kind == "ir" else "nam"
        self.page, self.ed = page, page.ed
        self.closed = False
        self.rows = []
        self.query = ""
        self.page_no = 1
        self.total = 0
        self.gen = 0
        self.busy = False
        self._photos = {}
        self._after = None
        self._build()
        self.after(120, self.search)

    # ---------------- Aufbau ----------------
    def _build(self):
        nam = self.kind == "nam"
        top = tk.Frame(self, bg=PANEL)
        top.pack(fill="x", padx=px(8), pady=(px(10), px(2)))
        tk.Label(top, text="TONE3000", bg=PANEL, fg=TEXT, font=FONT_HEAD, anchor="w").pack(side="left")
        U.Btn(top, "Open site", command=self.open_site, kind="ghost", padx=6, pady=3,
              font=FONT_SMALL).pack(side="right")
        tk.Label(self, text=("NAM captures from tone3000.com · Download adds them to the device" if nam else
                             "Impulse responses from tone3000.com · Download adds them to the selected folder"),
                 bg=PANEL, fg=MUTED, font=FONT_SMALL, anchor="w", justify="left",
                 wraplength=px(330)).pack(fill="x", padx=px(8))
        tk.Label(self, text="Listen opens TONE3000's preview player in your browser.", bg=PANEL, fg=DIM,
                 font=FONT_SMALL, anchor="w", justify="left",
                 wraplength=px(330)).pack(fill="x", padx=px(8), pady=(px(2), 0))
        row = tk.Frame(self, bg=PANEL)
        row.pack(fill="x", padx=px(8), pady=(px(8), px(4)))
        self.var = tk.StringVar()
        self.entry = U.Entry(row, textvariable=self.var,
                             placeholder="Search captures …" if nam else "Search impulse responses …")
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind_entry("<Return>", lambda e: self.search())
        self.var.trace_add("write", lambda *_: self._queue())
        U.Btn(row, "Go", command=self.search, kind="default", padx=8, pady=4,
              font=FONT_SMALL).pack(side="left", padx=(px(6), 0))
        self.lbl = tk.Label(self, text="Loading TONE3000 …", bg=PANEL, fg=MUTED, font=FONT_SMALL,
                            anchor="w", justify="left", wraplength=px(330))
        self.lbl.pack(fill="x", padx=px(8), pady=(0, px(6)))
        cf = tk.Frame(self, bg=PANEL)
        cf.pack(fill="both", expand=True, padx=(px(8), 0), pady=(0, px(4)))
        self.canvas = tk.Canvas(cf, bg=PANEL, highlightthickness=0)
        sb = ttk.Scrollbar(cf, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.inner = tk.Frame(self.canvas, bg=PANEL)
        self.win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.win, width=e.width))
        U.bind_wheel(self.canvas, self._wheel)
        U.bind_wheel(self.inner, self._wheel)
        self.more = U.Btn(self, "Load more", command=self.more_rows, kind="ghost", font=FONT_SMALL)
        self.more.pack(fill="x", padx=px(8), pady=(0, px(8)))
        self.more.pack_forget()

    def _wheel(self, e):
        self.canvas.yview_scroll(U.wheel_step(e), "units")

    def _wheel_tree(self, w):
        U.bind_wheel(w, self._wheel)
        for c in w.winfo_children():
            self._wheel_tree(c)

    def _status(self, text, colour=MUTED):
        if not self.closed:
            self.lbl.configure(text=text, fg=colour)

    # ---------------- Suche ----------------
    def _queue(self):
        if self._after:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass
        self._after = self.after(600, self.search)

    def search(self, more=False):
        if self.closed:
            return
        if self._after:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        query = self.var.get().strip()
        if more and query != self.query:
            more = False
        page = self.page_no + 1 if more else 1
        self.gen += 1
        gen = self.gen
        if not more:
            self.rows = []
            self.total = 0
            self.page_no = 1
            self._render()
            self._status("Searching TONE3000 …")
        self.query = query
        self.more.pack_forget()

        def job():
            try:
                rows = T3K.search(query, page, self.PAGE, format=self.kind)
            except Exception as e:
                self.ed._inbox.put(lambda e=e: self._failed(gen, e))
            else:
                self.ed._inbox.put(lambda: self._found(gen, rows, page, more))
        threading.Thread(target=job, daemon=True).start()

    def more_rows(self):
        self.search(more=True)

    def _failed(self, gen, e):
        if self.closed or gen != self.gen:
            return
        self._status("Could not search TONE3000: %s" % e, DANGER)

    def _found(self, gen, rows, page, more):
        if self.closed or gen != self.gen:
            return
        self.page_no = page
        if rows:
            self.total = T3K.total(rows)
        elif not more:
            self.total = 0
        self.rows = self.rows + rows if more else rows
        self._render()
        n = len(self.rows)
        what = "NAM captures" if self.kind == "nam" else "impulse responses"
        if not n:
            self._status("No %s found." % what)
        else:
            self._status("%d of %d %s" % (n, self.total, what) if self.total else "%d %s" % (n, what))
        if n < self.total:
            self.more.pack(fill="x", padx=px(8), pady=(0, px(8)))
        else:
            self.more.pack_forget()

    # ---------------- Karten ----------------
    def _render(self):
        for w in self.inner.winfo_children():
            w.destroy()
        for tone in self.rows:
            self._card(tone)
        self.inner.update_idletasks()
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _card(self, tone):
        title = tone.get("title") or "(untitled)"
        card = tk.Frame(self.inner, bg=CARD)
        card.pack(fill="x", pady=(0, px(6)))
        row = tk.Frame(card, bg=CARD)
        row.pack(fill="x", padx=px(8), pady=px(8))
        picf = tk.Frame(row, bg=CARD_LO, width=px(64), height=px(64))
        picf.pack(side="left", padx=(0, px(8)))
        picf.pack_propagate(False)
        pic = tk.Label(picf, bg=CARD_LO, fg=DIM, text="♪", font=(U.SANS, 18))
        pic.pack(fill="both", expand=True)
        txt = tk.Frame(row, bg=CARD)
        txt.pack(side="left", fill="both", expand=True)
        tk.Label(txt, text=title, bg=CARD, fg=TEXT, font=FONT_BOLD, anchor="w", justify="left",
                 wraplength=px(225)).pack(fill="x")
        sub = []
        if tone.get("username"):
            sub.append("@" + str(tone["username"]))
        if tone.get("gear"):
            sub.append(str(tone["gear"]).replace("-", " "))
        makes = tone.get("makes") or []
        if makes:
            sub.append(", ".join(str(m) for m in makes[:2]))
        n = int(tone.get("models_count") or 0)
        if n:
            sub.append("%d model%s" % (n, "" if n == 1 else "s"))
        if sub:
            tk.Label(txt, text=" · ".join(sub), bg=CARD, fg=MUTED, font=FONT_SMALL, anchor="w",
                     justify="left", wraplength=px(225)).pack(fill="x", pady=(px(2), 0))
        btns = tk.Frame(card, bg=CARD)
        btns.pack(fill="x", padx=px(8), pady=(0, px(8)))
        U.Btn(btns, "Listen", command=lambda t=tone: self.listen(t), kind="ghost", padx=8, pady=3,
              font=FONT_SMALL, icon="play").pack(side="left")
        U.Btn(btns, "Download", command=lambda t=tone: self.download(t), kind="primary", padx=10,
              pady=3, font=FONT_SMALL).pack(side="left", padx=(px(6), 0))
        self._wheel_tree(card)
        url = T3K.image_url(tone)
        if url:
            self._load_image(url, pic)

    def _load_image(self, url, label):
        ph = self._photos.get(url)
        if ph is not None:
            label.configure(image=ph, text="")
            label.image = ph
            return
        gen = self.gen

        def job():
            try:
                data = T3K.fetch_image(url)
            except Exception:
                return
            self.ed._inbox.put(lambda: self._photo(gen, url, data, label))
        threading.Thread(target=job, daemon=True).start()

    def _photo(self, gen, url, data, label):
        if self.closed or gen != self.gen or U.Image is None or not label.winfo_exists():
            return
        try:
            im = U.Image.open(io.BytesIO(data)).convert("RGB")
            im.thumbnail((px(60), px(60)), U.Image.LANCZOS)
            ph = U.ImageTk.PhotoImage(im)
        except Exception:
            return
        self._photos[url] = ph
        label.configure(image=ph, text="")
        label.image = ph

    # ---------------- Aktionen ----------------
    def open_site(self):
        try:
            webbrowser.open("%s/search?format=%s" % (T3K.SITE, self.kind))
            self._status("Opening TONE3000 in your browser …")
        except Exception:
            self._status("Could not open a browser. Go to %s" % T3K.SITE, DANGER)

    def listen(self, tone):
        url = T3K.tone_url(tone.get("id", 0))
        try:
            opened = webbrowser.open(url)
        except Exception:
            opened = False
        if opened:
            self._status("Opening the TONE3000 preview player in your browser …")
        else:
            self._status("Could not open a browser. Open %s" % url, DANGER)

    def _model_name(self, model, tone):
        raw = str(model.get("name") or tone.get("title") or ("T3K %s" % tone.get("id", ""))).strip()
        name = os.path.splitext(raw)[0].strip()
        name = "".join("_" if c in self.BAD or ord(c) < 32 else c for c in name).strip(" .")
        if not name:
            name = "T3K %s" % (model.get("id") or tone.get("id") or "model")
        if L.check_ir_name(name):
            name = "T3K %s" % (model.get("id") or tone.get("id") or "model")
        return name

    def download(self, tone):
        if self.closed or self.busy:
            return
        if self.kind == "ir":
            folder = getattr(self.page, "folder", None)
            if not folder or folder == L.IR_ROOT:
                self._status("Choose a folder on the left first (or create one).", DANGER)
                return
        self.busy = True
        self._status("Downloading “%s” …" % (tone.get("title") or "capture"))

        def job():
            try:
                models = T3K.models(tone.get("id"))
                if not models:
                    raise T3K.T3KError("This tone has no downloadable model.")
                model = models[0]
                name = self._model_name(model, tone)
                ext = "wav" if self.kind == "ir" else "nam"
                path = T3K.download(model, filename="t3k-%d.%s" % (int(model["id"]), ext))
            except Exception as e:
                self.ed._inbox.put(lambda e=e: self._download_failed(tone, e))
            else:
                self.ed._inbox.put(lambda: self._downloaded(tone, model, name, path))
        threading.Thread(target=job, daemon=True).start()

    def _download_failed(self, tone, e):
        self.busy = False
        if not self.closed:
            self._status("Could not download “%s”: %s" % (tone.get("title") or "capture", e), DANGER)

    def _downloaded(self, tone, model, name, path):
        if self.closed:
            T3K.drop_temp(path)
            return
        self.page._tmp_files.append(path)
        self._status("Uploading “%s” …" % name, ACCENT)
        try:
            self.page.upload_paths([path], cleanup=(path,), names={path: name},
                                   on_done=lambda ok, err: self._upload_done(name, ok, err))
        except Exception as e:
            self.busy = False
            T3K.drop_temp(path)
            self._status("Upload failed: %s" % e, DANGER)

    def _upload_done(self, name, ok, err):
        self.busy = False
        if self.closed:
            return
        if ok:
            self._status("“%s” added. Close this page to restart the app and load it." % name, ACCENT)
        elif err:
            self._status("Upload failed: %s" % err, DANGER)
        else:
            self._status("Upload cancelled.")

    def close(self):
        self.closed = True
        self.gen += 1
        if self._after:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
