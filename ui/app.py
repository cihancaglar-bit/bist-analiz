"""
ui/app.py
tkinter tabanlı ana arayüz.
Sekmeler: Screener | Hisse Detay | Veri Güncelle
"""
import json
import logging
import threading
import tkinter as tk
from tkinter import ttk, messagebox

from config.loader import get_all_tickers, get_sector
from data.repository import AnalysisRepository, FinancialRepository
from fetcher.data_fetcher import fetch_all
from engine.runner import run_all

logger = logging.getLogger(__name__)

SECTOR_LIST = ["Tümü", "Bankacılık", "Sigorta", "GYO", "Holding",
               "GirIsim", "Teknoloji", "Yazılım", "Telekomünikasyon",
               "Enerji", "Perakende", "Otomotiv", "Sanayi",
               "Kimya", "Gıda", "TuketiciElektronik", "Cimento",
               "Insaat", "Turizm", "Havayolu", "Ulasim",
               "SaglikEgitim", "Madencilik", "Savunma", "Spor"]


# ─── Ana Pencere ──────────────────────────────────────────────────────────────

class BISTApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("BIST Finansal Analiz Motoru")
        self.geometry("1280x800")
        self.configure(bg="#1a1a2e")
        self._build_ui()

    def _build_ui(self):
        header = tk.Frame(self, bg="#16213e", pady=10)
        header.pack(fill="x")
        tk.Label(
            header, text="BIST Finansal Analiz Motoru",
            font=("Helvetica", 18, "bold"),
            fg="#e94560", bg="#16213e"
        ).pack()

        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TNotebook", background="#1a1a2e", borderwidth=0)
        style.configure("TNotebook.Tab", background="#16213e", foreground="#aaa",
                        padding=[12, 6], font=("Helvetica", 10))
        style.map("TNotebook.Tab", background=[("selected", "#e94560")],
                  foreground=[("selected", "white")])

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=10, pady=10)

        self.screener_frame = ScreenerTab(self.notebook, self)
        self.detail_frame   = DetailTab(self.notebook, self)
        self.update_frame   = UpdateTab(self.notebook, self)

        self.notebook.add(self.screener_frame, text="  Screener  ")
        self.notebook.add(self.detail_frame,   text="  Hisse Detay  ")
        self.notebook.add(self.update_frame,   text="  Veri Guncelle  ")

    def open_detail(self, ticker: str):
        self.detail_frame.load(ticker)
        self.notebook.select(self.detail_frame)


# ─── Screener Sekmesi ─────────────────────────────────────────────────────────

class ScreenerTab(tk.Frame):
    COLS = ("ticker", "sector", "market_price", "fair_value", "pe_ratio",
            "discount_pct", "risk_score", "risk_label", "data_quality",
            "last_update")
    COL_LABELS = ("Ticker", "Sektor", "Piyasa Fiyati", "Adil Fiyat", "F/K",
                  "Iskonto %", "Risk Skoru", "Risk", "Veri Kalitesi",
                  "Son Guncelleme")

    def __init__(self, parent, app: BISTApp):
        super().__init__(parent, bg="#1a1a2e")
        self.app = app
        self._sort_state: dict[str, int] = {}
        self._build()
        self.refresh()

    def _build(self):
        filter_bar = tk.Frame(self, bg="#16213e", pady=6, padx=10)
        filter_bar.pack(fill="x")

        tk.Label(filter_bar, text="Sektor:", fg="#aaa", bg="#16213e").pack(side="left")
        self.sector_var = tk.StringVar(value="Tümü")
        sector_cb = ttk.Combobox(filter_bar, textvariable=self.sector_var,
                                  values=SECTOR_LIST, width=18, state="readonly")
        sector_cb.pack(side="left", padx=6)
        sector_cb.bind("<<ComboboxSelected>>", lambda _: self.refresh())

        tk.Label(filter_bar, text="  Max Risk:", fg="#aaa", bg="#16213e").pack(side="left")
        self.risk_var = tk.DoubleVar(value=1.0)
        risk_scale = ttk.Scale(filter_bar, from_=0.0, to=1.0,
                                variable=self.risk_var, orient="horizontal", length=120)
        risk_scale.pack(side="left", padx=6)
        self.risk_label_var = tk.StringVar(value="1.00")
        tk.Label(filter_bar, textvariable=self.risk_label_var,
                 fg="#e94560", bg="#16213e", width=4).pack(side="left")
        risk_scale.bind("<Motion>", self._on_risk_slide)
        risk_scale.bind("<ButtonRelease-1>", lambda _: self.refresh())

        tk.Label(filter_bar, text="  Min Iskonto %:", fg="#aaa", bg="#16213e").pack(side="left")
        self.disc_var = tk.DoubleVar(value=0.0)
        ttk.Entry(filter_bar, textvariable=self.disc_var, width=7).pack(side="left", padx=4)

        ttk.Button(filter_bar, text="Filtrele", command=self.refresh).pack(side="left", padx=8)
        ttk.Button(filter_bar, text="Yenile",   command=self.refresh).pack(side="left")
        ttk.Button(filter_bar, text="Excel", command=self.export_excel,
                   style="Excel.TButton").pack(side="left", padx=(8,0))

        tree_frame = tk.Frame(self, bg="#1a1a2e")
        tree_frame.pack(fill="both", expand=True, padx=10, pady=6)

        vsb = ttk.Scrollbar(tree_frame, orient="vertical")
        hsb = ttk.Scrollbar(tree_frame, orient="horizontal")

        style = ttk.Style()
        style.configure("Dark.Treeview",
                         background="#0f3460", foreground="white",
                         rowheight=26, fieldbackground="#0f3460",
                         font=("Helvetica", 10))
        style.configure("Dark.Treeview.Heading",
                         background="#16213e", foreground="#e94560",
                         font=("Helvetica", 10, "bold"))
        style.map("Dark.Treeview", background=[("selected", "#e94560")])

        self.tree = ttk.Treeview(
            tree_frame, columns=self.COLS, show="headings",
            style="Dark.Treeview", yscrollcommand=vsb.set, xscrollcommand=hsb.set
        )
        vsb.config(command=self.tree.yview)
        hsb.config(command=self.tree.xview)

        for col, label in zip(self.COLS, self.COL_LABELS):
            self.tree.heading(col, text=label,
                               command=lambda c=col: self._sort(c))
            self.tree.column(col, width=120, anchor="center")

        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", self._on_double_click)

        self.status_var = tk.StringVar(value="")
        tk.Label(self, textvariable=self.status_var,
                 fg="#aaa", bg="#1a1a2e").pack(pady=4)

    def _on_risk_slide(self, event):
        self.risk_label_var.set(f"{self.risk_var.get():.2f}")

    def export_excel(self):
        """Treeview'daki mevcut satirlari Excel'e aktar."""
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
        from openpyxl.utils import get_column_letter
        import tkinter.filedialog as fd
        import datetime

        rows = []
        for iid in self.tree.get_children():
            rows.append(self.tree.item(iid)["values"])

        if not rows:
            import tkinter.messagebox as mb
            mb.showwarning("Uyari", "Listede veri yok.")
            return

        default_name = f"bist_screener_{datetime.datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
        path = fd.asksaveasfilename(
            defaultextension=".xlsx",
            filetypes=[("Excel Dosyasi", "*.xlsx")],
            initialfile=default_name,
            title="Excel Olarak Kaydet"
        )
        if not path:
            return

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "BIST Screener"

        # Stiller
        header_fill = PatternFill("solid", fgColor="16213E")
        header_font = Font(bold=True, color="E94560", size=11)
        green_font  = Font(color="27AE60", bold=True)
        red_font    = Font(color="E74C3C", bold=True)
        center_aln  = Alignment(horizontal="center", vertical="center")
        thin = Border(
            left=Side(style="thin", color="444444"),
            right=Side(style="thin", color="444444"),
            top=Side(style="thin", color="444444"),
            bottom=Side(style="thin", color="444444"),
        )

        # Baslik satiri
        headers = list(self.COLS)
        for col_i, h in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col_i, value=h)
            cell.font      = header_font
            cell.fill      = header_fill
            cell.alignment = center_aln
            cell.border    = thin

        # Veri satirlari
        for row_i, row in enumerate(rows, 2):
            for col_i, val in enumerate(row, 1):
                cell = ws.cell(row=row_i, column=col_i, value=val)
                cell.alignment = center_aln
                cell.border    = thin
                # Iskonto sutununa gore renk (F/K eklendi: artik 1-indexli 6. kolon)
                if col_i == 6 and isinstance(val, str) and "%" in val:
                    try:
                        pct = float(val.replace("%", "").strip())
                        if pct >= 50:
                            cell.font = Font(color="00E676", bold=True)
                        elif pct >= 20:
                            cell.font = green_font
                        elif pct >= 0:
                            cell.font = Font(color="A8D5A2")
                        elif pct >= -30:
                            cell.font = Font(color="F1C40F")
                        else:
                            cell.font = red_font
                    except ValueError:
                        pass

        # Sutun genislikleri
        col_widths = [12, 18, 14, 14, 10, 12, 12, 10, 12, 17]
        for i, w in enumerate(col_widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w

        # Satir yuksekligi
        ws.row_dimensions[1].height = 22
        for r in range(2, len(rows) + 2):
            ws.row_dimensions[r].height = 18

        # Freeze header
        ws.freeze_panes = "A2"

        # Bilgi satiri
        ws.sheet_properties.tabColor = "217346"

        wb.save(path)

        # Kaydedilen dosyanin klasorune kabuk 'degisti' bildirimi gonder ki
        # masaustu/Explorer otomatik yenilensin (elle F5 gerekmesin).
        try:
            import os as _os, ctypes as _ct
            _folder = _os.path.dirname(_os.path.abspath(path))
            # SHCNE_UPDATEDIR = 0x00001000, SHCNF_PATHW = 0x0005
            _ct.windll.shell32.SHChangeNotify(0x00001000, 0x0005,
                                              _ct.c_wchar_p(_folder), None)
        except Exception:
            pass

        import tkinter.messagebox as mb
        mb.showinfo("Tamam", f"{len(rows)} satir aktarildi.\n{path}")

    def refresh(self):
        sector   = self.sector_var.get()
        max_risk = self.risk_var.get()
        min_disc = self.disc_var.get()

        results = AnalysisRepository.get_screener(sector, max_risk, min_disc)
        # F/K ve son veri tarihi FinancialData tablosunda; ticker -> kayit haritasi (tek sorgu)
        fd_map = {fd.ticker: fd for fd in FinancialRepository.get_all_latest()}
        self.tree.delete(*self.tree.get_children())
        self._sort_state.clear()

        for r in results:
            fdr = fd_map.get(r.ticker)
            pe  = fdr.pe_ratio if fdr else None
            upd = fdr.fetched_at.strftime("%Y-%m-%d %H:%M") if (fdr and fdr.fetched_at) else "-"
            vals = (
                r.ticker,
                r.sector or "-",
                f"{r.market_price:.2f}" if r.market_price else "-",
                f"{r.fair_value:.2f}"   if r.fair_value   else "-",
                f"{pe:.2f}"             if pe is not None  else "-",
                f"{r.discount_pct:.1f}%" if r.discount_pct is not None else "-",
                f"{r.risk_score:.3f}"   if r.risk_score is not None else "-",
                r.risk_label or "-",
                r.data_quality or "-",
                upd,
            )
            tag = self._get_row_tag(r.risk_label, r.discount_pct)
            self.tree.insert("", "end", values=vals, tags=(tag,))

        # Renk: tamamen iskonto oranina gore
        # > %50  : parlak yesil  (derin iskonto)
        # %20-50 : yesil
        # 0-20   : acik yesil
        # 0 ile -30 : sari/turuncu
        # -30 ile -60: turuncu/kirmizi
        # < -60  : koyu kirmizi (cok pahali)
        # None   : gri
        self.tree.tag_configure("isk_derin",   foreground="#00e676")  # parlak yesil  >%50
        self.tree.tag_configure("isk_yesil",   foreground="#27ae60")  # yesil         %20-50
        self.tree.tag_configure("isk_acik",    foreground="#a8d5a2")  # acik yesil    0-20
        self.tree.tag_configure("isk_ntr",     foreground="#f1c40f")  # sari          0 ile -30
        self.tree.tag_configure("isk_neg",     foreground="#e67e22")  # turuncu       -30 ile -60
        self.tree.tag_configure("isk_pahali",  foreground="#e74c3c")  # kirmizi       -60 ile -100
        self.tree.tag_configure("isk_cok",     foreground="#c0392b")  # koyu kirmizi  < -100
        self.tree.tag_configure("isk_none",    foreground="#7f8c8d")  # gri           None

        self.status_var.set(f"{len(results)} hisse listelendi.")

    def _get_row_tag(self, risk_label: str, discount_pct) -> str:
        if discount_pct is None:
            return "isk_none"
        if discount_pct > 50:
            return "isk_derin"
        elif discount_pct > 20:
            return "isk_yesil"
        elif discount_pct >= 0:
            return "isk_acik"
        elif discount_pct >= -30:
            return "isk_ntr"
        elif discount_pct >= -60:
            return "isk_neg"
        elif discount_pct >= -100:
            return "isk_pahali"
        else:
            return "isk_cok"

    def _on_double_click(self, event):
        sel = self.tree.selection()
        if sel:
            ticker = self.tree.item(sel[0])["values"][0]
            self.app.open_detail(ticker)

    def _sort(self, col: str):
        state = self._sort_state.get(col, -1)
        if state == -1:
            self._sort_state.clear()
            next_state = 0
        else:
            next_state = (state + 1) % 3
        self._sort_state[col] = next_state

        if next_state == 2:
            rows_all = [(self.tree.set(k, "ticker"), k) for k in self.tree.get_children("")]
            rows_all.sort(key=lambda t: t[0])
            for idx, (_, k) in enumerate(rows_all):
                self.tree.move(k, "", idx)
            self._update_heading(col, "")
            return

        rows = [(self.tree.set(k, col), k) for k in self.tree.get_children("")]
        reverse = (next_state == 0)
        try:
            rows_num = []
            for val_str, k in rows:
                clean = val_str.replace("%", "").strip()
                try:
                    rows_num.append((float(clean), k))
                except ValueError:
                    rows_num.append((float("-inf") if reverse else float("inf"), k))
            rows_num.sort(key=lambda t: t[0], reverse=reverse)
            for idx, (_, k) in enumerate(rows_num):
                self.tree.move(k, "", idx)
        except Exception:
            rows.sort(key=lambda t: t[0], reverse=reverse)
            for idx, (_, k) in enumerate(rows):
                self.tree.move(k, "", idx)

        arrow = "v" if next_state == 0 else "^"
        self._update_heading(col, arrow)

    def _update_heading(self, active_col: str, arrow: str):
        for col, label in zip(self.COLS, self.COL_LABELS):
            if col == active_col and arrow:
                self.tree.heading(col, text=f"{label} {arrow}")
            else:
                self.tree.heading(col, text=label)


# ─── Hisse Detay Sekmesi ─────────────────────────────────────────────────────

class DetailTab(tk.Frame):
    def __init__(self, parent, app: BISTApp):
        super().__init__(parent, bg="#1a1a2e")
        self.app = app
        self._build()

    def _build(self):
        search_bar = tk.Frame(self, bg="#16213e", pady=8, padx=10)
        search_bar.pack(fill="x")

        tk.Label(search_bar, text="Ticker:", fg="#aaa", bg="#16213e").pack(side="left")
        self.ticker_var = tk.StringVar()
        ttk.Entry(search_bar, textvariable=self.ticker_var, width=12).pack(side="left", padx=6)
        ttk.Button(search_bar, text="Ara", command=self._search).pack(side="left")

        paned = tk.PanedWindow(self, orient="horizontal", bg="#1a1a2e")
        paned.pack(fill="both", expand=True, padx=10, pady=8)

        left = tk.Frame(paned, bg="#16213e", bd=0)
        paned.add(left, minsize=380)
        tk.Label(left, text="Finansal Ozet", font=("Helvetica", 12, "bold"),
                 fg="#e94560", bg="#16213e").pack(pady=8)
        self.fin_text = tk.Text(left, bg="#0f3460", fg="white",
                                 font=("Courier", 10), state="disabled",
                                 wrap="word", relief="flat")
        self.fin_text.pack(fill="both", expand=True, padx=8, pady=4)

        right = tk.Frame(paned, bg="#16213e", bd=0)
        paned.add(right, minsize=380)
        tk.Label(right, text="Analiz Sonucu", font=("Helvetica", 12, "bold"),
                 fg="#e94560", bg="#16213e").pack(pady=8)
        self.ana_text = tk.Text(right, bg="#0f3460", fg="white",
                                 font=("Courier", 10), state="disabled",
                                 wrap="word", relief="flat")
        self.ana_text.pack(fill="both", expand=True, padx=8, pady=4)

    def _search(self):
        ticker = self.ticker_var.get().strip().upper()
        if not ticker:
            return
        if not ticker.endswith(".IS"):
            ticker += ".IS"
        self.load(ticker)

    def load(self, ticker: str):
        self.ticker_var.set(ticker)
        fd  = FinancialRepository.get_latest(ticker)
        res = AnalysisRepository.get_by_ticker(ticker)

        fin_lines = []
        if fd:
            fin_lines += [
                f"Ticker         : {fd.ticker}",
                f"Piyasa Fiyati  : {fd.market_price or 'N/A'}",
                f"Piyasa Degeri  : {self._fmt(fd.market_cap)}",
                "-" * 38,
                "BILANCO",
                f"  Toplam Varlik : {self._fmt(fd.total_assets)}",
                f"  Ozkaynak      : {self._fmt(fd.equity)}",
                f"  Toplam Borc   : {self._fmt(fd.total_debt)}",
                f"  Nakit         : {self._fmt(fd.cash)}",
                "-" * 38,
                "GELIR TABLOSU",
                f"  Gelir              : {self._fmt(fd.revenue)}",
                f"  Faaliyet Kari      : {self._fmt(fd.operating_income)}",
                f"  Esas Faal. Kari    : {self._fmt(getattr(fd,'core_operating_income',None))}",
                f"  FAVOK              : {self._fmt(fd.ebitda)}",
                f"  Net Kar (Toplam)   : {self._fmt(fd.net_income)}",
                f"  Net Kar (Ana Ort.) : {self._fmt(getattr(fd,'net_income_parent',None))}",
                f"  Net Kar (Azinlik)  : {self._fmt(getattr(fd,'net_income_minority',None))}",
                f"  Ertelenmis Vergi   : {self._fmt(getattr(fd,'deferred_tax',None))}",
                f"  Yatirim Gelirleri  : {self._fmt(getattr(fd,'investment_income',None))}",
                "-" * 42,
                "KARLILIK",
                f"  ROA (Sirket Kari)  : {f"{getattr(fd,'roa',None):.1%}" if getattr(fd,'roa',None) else 'N/A'}",
                f"  ROE (Ortak Kari)   : {f"{getattr(fd,'roe_calc',None):.1%}" if getattr(fd,'roe_calc',None) else ('N/A')}",
                f"  ROIC               : {f"{getattr(fd,'roic',None):.1%}" if getattr(fd,'roic',None) else 'N/A'}",
                "-" * 42,
                "ORANLAR",
                f"  F/K           : {fd.pe_ratio or 'N/A'}",
                f"  F/DD          : {fd.pb_ratio or 'N/A'}",
                f"  ROE (yfinance): {f'{fd.roe:.1%}' if fd.roe else 'N/A'}",
                f"  Beta          : {fd.beta or 'N/A'}",
                f"  NAV/Hisse     : {f'{fd.nav:.4f}' if fd.nav else 'N/A'}",
                "-" * 38,
                f"Son Guncelleme : {fd.fetched_at.strftime('%Y-%m-%d %H:%M') if fd.fetched_at else 'N/A'}",
            ]
        else:
            fin_lines = ["Veri bulunamadi. Once veri guncelleyin."]
        self._set_text(self.fin_text, "\n".join(fin_lines))

        ana_lines = []
        if res:
            disc_str = f"{res.discount_pct:+.1f}%" if res.discount_pct is not None else "N/A"
            risk_icon = {"Dusuk": "[OK]", "Orta": "[!]", "Yuksek": "[!!]",
                         "Düşük": "[OK]", "Orta": "[!]", "Yüksek": "[!!]"}.get(res.risk_label, "")

            ana_lines += [
                f"Degerleme : {res.valuation_method}",
                f"Adil Fiyat: {res.fair_value:.4f} TL" if res.fair_value else "Adil Fiyat: N/A",
                f"Piyasa    : {res.market_price:.4f} TL" if res.market_price else "Piyasa    : N/A",
                f"Iskonto   : {disc_str}",
                "-" * 38,
                f"Risk Skoru   : {res.risk_score:.3f}",
                f"Risk Etiketi : {risk_icon} {res.risk_label}",
                f"Veri Kalitesi: {res.data_quality}",
                "-" * 38,
                "RISK BILESENLERI",
            ]

            if res.score_breakdown:
                try:
                    bd = json.loads(res.score_breakdown)
                    for k, v in bd.items():
                        ana_lines.append(f"  {k:<22}: {v}")
                except Exception:
                    ana_lines.append("  (parse hatasi)")

            ana_lines += ["-" * 38, "YORUM"]
            if res.discount_pct is not None:
                if res.discount_pct > 30:
                    ana_lines.append("  [+] Derin iskonto (>%30).")
                elif res.discount_pct > 0:
                    ana_lines.append("  [+] Adil degerin altinda.")
                elif res.discount_pct > -50:
                    ana_lines.append("  [-] Primli islem goruyor.")
                else:
                    ana_lines.append("  [!!] Ciddi sekilde pahali (>%50 prim).")

            if res.risk_score is not None:
                if res.risk_score < 0.33:
                    ana_lines.append("  [OK] Dusuk risk profili.")
                elif res.risk_score < 0.66:
                    ana_lines.append("  [!]  Orta risk.")
                else:
                    ana_lines.append("  [!!] Yuksek risk!")

            ana_lines.append(
                f"\nAnaliz: {res.calculated_at.strftime('%Y-%m-%d %H:%M') if res.calculated_at else 'N/A'}"
            )
        else:
            ana_lines = ["Analiz sonucu bulunamadi.",
                         "Veri Guncelle sekmesinden guncelleme yapin."]
        self._set_text(self.ana_text, "\n".join(ana_lines))

    def _fmt(self, val) -> str:
        if val is None:
            return "N/A"
        if abs(val) >= 1e9:
            return f"{val/1e9:.2f} Milyar TL"
        if abs(val) >= 1e6:
            return f"{val/1e6:.2f} Milyon TL"
        return f"{val:.2f} TL"

    def _set_text(self, widget: tk.Text, content: str):
        widget.config(state="normal")
        widget.delete("1.0", "end")
        widget.insert("end", content)
        widget.config(state="disabled")


# ─── Veri Güncelle Sekmesi ────────────────────────────────────────────────────

class UpdateTab(tk.Frame):
    def __init__(self, parent, app: BISTApp):
        super().__init__(parent, bg="#1a1a2e")
        self.app = app
        self._build()

    def _build(self):
        btn_frame = tk.Frame(self, bg="#1a1a2e", pady=20)
        btn_frame.pack()

        style = ttk.Style()
        style.configure("Excel.TButton", foreground="white", background="#217346")
        style.configure("Red.TButton", foreground="white", background="#e94560",
                         font=("Helvetica", 13, "bold"), padding=14)

        ttk.Button(
            btn_frame,
            text="Hisseleri Guncelle",
            command=self._guncelle,
            style="Red.TButton"
        ).pack()

        self.progress_var = tk.DoubleVar()
        self.progress = ttk.Progressbar(self, variable=self.progress_var,
                                         maximum=100, length=700)
        self.progress.pack(pady=14)

        self.status_var = tk.StringVar(value="Hazir.")
        tk.Label(self, textvariable=self.status_var,
                 fg="#aaa", bg="#1a1a2e", font=("Helvetica", 10)).pack()

        self.log = tk.Text(self, bg="#0f3460", fg="#aaa",
                            font=("Courier", 9), height=24, state="disabled")
        self.log.pack(fill="both", expand=True, padx=10, pady=8)

    def _log(self, msg: str):
        self.log.config(state="normal")
        self.log.insert("end", msg + "\n")
        self.log.see("end")
        self.log.config(state="disabled")

    def _progress_cb(self, ticker, done, total):
        pct = done / total * 100
        self.progress_var.set(pct)
        self.status_var.set(f"{done}/{total} - {ticker}")
        self._log(f"  [{done}/{total}] {ticker}")

    def _guncelle(self):
        def _run():
            self._log("=== Veri cekimi basladi ===")
            self.status_var.set("Veriler cekiliyor...")
            fetch_all(force=True, progress_callback=self._progress_cb)
            self._log("--- Analiz basladi ---")
            self.status_var.set("Analiz yurutuluyor...")
            ana_results = run_all(progress_callback=self._progress_cb)
            self.progress_var.set(100)
            skipped = [r for r in ana_results if r["status"] == "no_analyzer"]
            no_data = [r for r in ana_results if r["status"] == "no_data"]
            errs    = [r for r in ana_results if r["status"] == "error"]
            msg = "Hisseleri guncelleme tamamlandi!"
            if skipped:
                secs = {}
                for r in skipped:
                    secs[r.get("sector", "?")] = secs.get(r.get("sector", "?"), 0) + 1
                detay = ", ".join(f"{s} ({n})" for s, n in sorted(secs.items()))
                self._log(f"[UYARI] {len(skipped)} hisse analiz edilemedi (analizorsuz sektor): {detay}")
                msg += f"\n\nUYARI: {len(skipped)} hisse analiz edilemedi.\nAnalizoru olmayan sektorler: {detay}"
            if no_data:
                self._log(f"[UYARI] {len(no_data)} hisse icin DB'de finansal veri yok.")
                msg += f"\n{len(no_data)} hisse icin finansal veri yok."
            if errs:
                self._log(f"[UYARI] {len(errs)} hissede analiz hatasi.")
                msg += f"\n{len(errs)} hissede analiz hatasi olustu."
            self.status_var.set("Tamamlandi.")
            self._log("=== Guncelleme tamamlandi ===")
            self.app.screener_frame.refresh()
            messagebox.showinfo("Bitti", msg)
        threading.Thread(target=_run, daemon=True).start()
