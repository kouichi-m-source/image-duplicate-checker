"""
画像重複チェッカー
指定フォルダ内の画像から「同じ／よく似た」画像をグループ化して表示し、
チェックした画像をゴミ箱に送る、または別フォルダへ移動できるツール。

必要ライブラリ: Pillow, imagehash, (任意)send2trash
    pip install Pillow imagehash send2trash
"""
import os
import sys
import shutil
import queue
import subprocess
import datetime
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from PIL import ImageTk

from image_compare import (
    SUPPORTED_EXTS, ScanWorker, RegroupWorker,
    load_oriented, make_thumbnail, on_checkerboard,
)
from ui_parts import (
    APP_BG, CARD_BG, BORDER, TEXT, MUTED_TEXT, PRIMARY, ACCENT_BLUE, DANGER, NEUTRAL,
    RoundedButton, RoundedSlider,
)

try:
    from send2trash import send2trash
    HAS_SEND2TRASH = True
except ImportError:
    HAS_SEND2TRASH = False

APP_TITLE = '画像重複チェッカー'
THUMB_SIZE_OPTIONS = {
    '小': 90,
    '中': 150,
    '大': 220,
}
GROUPS_PER_PAGE = 50
SCOPE_VISIBLE = '表示グループ内'
SCOPE_PAGE = 'このページのグループ'
SCOPE_ALL = 'すべてのページの全グループ'
# 白いボタン(薄い枠つき)。押せないときは文字を薄くする。
WHITE_BUTTON = {'bg': CARD_BG, 'fg': TEXT, 'border': '#c9cbd0',
                'disabled_bg': CARD_BG, 'disabled_fg': '#b5b8be'}


def get_script_dir():
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


def get_icon_path():
    """icon.ico を .pyw / exe と同じフォルダから探す。無ければ None。"""
    candidates = [get_script_dir() / 'icon.ico']
    meipass = getattr(sys, '_MEIPASS', None)  # PyInstaller(--onefile)の展開先
    if meipass:
        candidates.append(Path(meipass) / 'icon.ico')
    for p in candidates:
        if p.exists():
            return p
    return None


class App(tk.Tk):

    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry('900x750')
        self.minsize(900, 500)
        self._apply_window_icon()
        self.folder_var = tk.StringVar()
        self.recursive_var = tk.BooleanVar(value=True)
        self.threshold_var = tk.IntVar(value=0)
        self.thumb_size_var = tk.StringVar(value='中')
        self.action_msg_var = tk.StringVar(value='')
        self._busy = False
        self._spinner_chars = '⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'
        self._spinner_i = 0
        self._group_frames = []
        self._refill_pending = False
        self._scan_items = []
        self._all_groups = []
        self._current_page = 0
        self.thumb_cache = []
        self.card_widgets = []
        # 複数ページをまたいで選択状態を保持するための集合。
        # (以前は self.card_widgets だけで選択を管理していたため、
        #  ページ切替のたびに選択がリセットされていた)
        self._selected_paths = set()
        self.worker = None
        self.q = queue.Queue()
        self._build_style()
        self._build_ui()
        self.report_callback_exception = self._log_callback_exception
        if not HAS_SEND2TRASH:
            self.action_msg_var.set('※ send2trash が未導入のため、削除は完全削除になります(pip install send2trash)')
        self._tick_spinner()

    def _apply_window_icon(self):
        """ウィンドウ左上・タスクバーに表示されるアイコンを設定する。
        (exeファイル自体のアイコンとは別物で、tkinter側で明示的に
        指定しないと反映されない)
        icon.icoが無い/読み込みに失敗しても、通常起動を継続する。"""
        icon_path = get_icon_path()
        if icon_path is None:
            return
        try:
            self.iconbitmap(default=str(icon_path))
        except Exception:
            pass

    def _build_style(self):
        self.configure(bg=APP_BG)
        style = ttk.Style(self)
        try:
            style.theme_use('clam')
        except tk.TclError:
            pass

        style.configure('.', background=APP_BG, foreground=TEXT, font=('', 10))
        style.configure('TFrame', background=APP_BG)
        style.configure('TLabel', background=APP_BG, foreground=TEXT)
        style.configure('TCheckbutton', background=APP_BG, foreground=TEXT)
        style.map('TCheckbutton', background=[('active', APP_BG)])
        style.configure('TButton', background=CARD_BG, foreground=TEXT, bordercolor=BORDER,
                         lightcolor=CARD_BG, darkcolor=CARD_BG, relief='flat', padding=(10, 6))
        style.map('TButton', background=[('active', '#f0f1f3')])
        style.configure('TEntry', fieldbackground=CARD_BG, bordercolor=BORDER,
                         lightcolor=BORDER, darkcolor=BORDER, foreground=TEXT)
        style.configure('TLabelframe', background=APP_BG, bordercolor=BORDER,
                         lightcolor=BORDER, darkcolor=BORDER)
        style.configure('TLabelframe.Label', background=APP_BG, foreground=MUTED_TEXT, font=('', 10, 'bold'))
        style.configure('Horizontal.TProgressbar', troughcolor='#e9eaec', background=PRIMARY,
                         bordercolor='#e9eaec', lightcolor=PRIMARY, darkcolor=PRIMARY)
        style.configure('Horizontal.TScrollbar', background='#c9cbd0', troughcolor=APP_BG,
                         bordercolor=APP_BG, arrowcolor=TEXT)
        style.configure('Vertical.TScrollbar', background='#c9cbd0', troughcolor=APP_BG,
                         bordercolor=APP_BG, arrowcolor=TEXT)
        style.map('TCombobox', fieldbackground=[('readonly', CARD_BG)])
        style.configure('CardText.TLabel', background=CARD_BG, foreground=TEXT)
        style.configure('ThreshText.TLabel', background=CARD_BG, foreground=MUTED_TEXT)
        style.configure('CardText.TRadiobutton', background=CARD_BG, foreground=TEXT, focuscolor=CARD_BG)
        style.map('CardText.TRadiobutton', background=[('active', CARD_BG)])

    def _build_ui(self):
        top = ttk.Frame(self, padding=10)
        top.pack(fill='x')
        row1 = ttk.Frame(top)
        row1.pack(fill='x')
        ttk.Label(row1, text='対象フォルダ:').pack(side='left')
        RoundedButton(row1, text='使い方', command=self._show_help, bg='#eef0f2', fg=MUTED_TEXT,
                      font=('', 9), radius=12, padx=10, pady=6).pack(side='right')
        RoundedButton(row1, text='①参照', command=self._choose_folder, bg=PRIMARY, fg='white',
                      font=('', 10, 'bold'), radius=12, padx=14, pady=7).pack(side='right', padx=(0, 6))
        ttk.Checkbutton(row1, text='サブフォルダも含む', variable=self.recursive_var).pack(side='right', padx=(0, 10))
        entry = ttk.Entry(row1, textvariable=self.folder_var)
        entry.pack(side='left', fill='x', expand=True, padx=5)

        row2 = ttk.Frame(top)
        row2.pack(fill='x', pady=(8, 0))
        thresh_outer = tk.Frame(row2, bg=CARD_BG, highlightbackground=BORDER, highlightthickness=1, bd=0)
        thresh_outer.pack(side='right')
        thresh_inner = tk.Frame(thresh_outer, bg=CARD_BG, padx=10, pady=6)
        thresh_inner.pack(fill='both', expand=True)
        self.thresh_label = ttk.Label(thresh_inner, text='', style='ThreshText.TLabel', anchor='w')
        self.thresh_label.pack(fill='x', anchor='w')
        slider_row = tk.Frame(thresh_inner, bg=CARD_BG)
        slider_row.pack(anchor='e', pady=(4, 0))
        tk.Label(slider_row, text='②', bg=CARD_BG, fg=TEXT, font=('', 11, 'bold')).pack(side='left', padx=(0, 6))
        slider = RoundedSlider(slider_row, from_=0, to=20, variable=self.threshold_var,
                                command=self._on_threshold_change, length=200)
        slider.pack(side='left')
        self.regroup_btn = RoundedButton(slider_row, text='更新', command=self._start_regroup,
                                          font=('', 9), radius=8, padx=10, pady=3, **WHITE_BUTTON)
        self.regroup_btn.pack(side='left', padx=(8, 0))
        self.regroup_btn.configure(state='disabled')
        self._on_threshold_change(None)

        size_outer = tk.Frame(row2, bg=CARD_BG, highlightbackground=BORDER, highlightthickness=1, bd=0)
        size_outer.pack(side='right', padx=(0, 12))
        size_inner = tk.Frame(size_outer, bg=CARD_BG, padx=10, pady=6)
        size_inner.pack(fill='both', expand=True)
        ttk.Label(size_inner, text='サムネイルサイズ', style='ThreshText.TLabel', anchor='w').pack(fill='x', anchor='w')
        size_radio_row = tk.Frame(size_inner, bg=CARD_BG)
        size_radio_row.pack(anchor='w', pady=(4, 0))
        for label in ('小', '中', '大'):
            ttk.Radiobutton(size_radio_row, text=label, value=label, variable=self.thumb_size_var,
                             command=self._on_thumb_size_change, style='CardText.TRadiobutton',
                             takefocus=0).pack(side='left', padx=(0, 8))

        msg_outer = tk.Frame(row2, bg=CARD_BG, highlightbackground=BORDER, highlightthickness=1, bd=0)
        msg_outer.pack(side='left', fill='both', expand=True)
        self.progress_msg_var = tk.StringVar(value='')
        self.progress_msg_label = tk.Label(msg_outer, textvariable=self.progress_msg_var, bg=CARD_BG,
                                            fg=MUTED_TEXT, font=('', 9), justify='left', anchor='nw',
                                            padx=10, pady=6, height=3)
        self.progress_msg_label.pack(fill='both', expand=True)
        self._progress_lines = {
            'load': '読み込み: -',
            'compare': '比較: -',
            'render': 'サムネイル表示: -',
        }
        self._refresh_progress_msg()

        row3 = ttk.Frame(top)
        row3.pack(fill='x', pady=(8, 0))
        self.scan_btn = RoundedButton(row3, text='③スキャン開始', command=self._start_scan, bg=PRIMARY,
                                       fg='white', font=('', 11, 'bold'), radius=14, padx=16, pady=8)
        self.scan_btn.pack(side='right')
        self.stop_early_btn = RoundedButton(row3, text='打ち切って進む', command=self._stop_early_clicked,
                                             font=('', 9, 'bold'), radius=12, padx=10, pady=6,
                                             **WHITE_BUTTON)
        self.stop_early_btn.pack(side='right', padx=(0, 6))
        self.stop_early_btn.configure(state='disabled')
        self.cancel_btn = RoundedButton(row3, text='中止', command=self._cancel_scan, bg=NEUTRAL,
                                         fg='white', font=('', 10), radius=12, padx=12, pady=6)
        self.cancel_btn.pack(side='right', padx=(0, 6))
        self.cancel_btn.configure(state='disabled')
        self.progress = ttk.Progressbar(row3, mode='determinate')
        self.progress.pack(side='left', fill='x', expand=True, padx=(0, 8))

        pager_row = ttk.Frame(self, padding=(10, 0))
        pager_row.pack(fill='x')
        self.pager_prev_btn = RoundedButton(pager_row, text='◀ 前のページ', command=self._go_prev_page,
                                             bg='#eef0f2', fg=TEXT, font=('', 9), radius=10, padx=10, pady=5)
        self.pager_prev_btn.pack(side='left')
        self.pager_prev_btn.configure(state='disabled')
        self.pager_next_btn = RoundedButton(pager_row, text='次のページ ▶', command=self._go_next_page,
                                             bg='#eef0f2', fg=TEXT, font=('', 9), radius=10, padx=10, pady=5)
        self.pager_next_btn.pack(side='left', padx=(6, 0))
        self.pager_next_btn.configure(state='disabled')
        self.pager_var = tk.StringVar(value='')
        ttk.Label(pager_row, textvariable=self.pager_var, foreground=MUTED_TEXT).pack(side='left', padx=(12, 0))
        self.scope_var = tk.StringVar(value=SCOPE_PAGE)
        scope_box = ttk.Combobox(pager_row, textvariable=self.scope_var, state='readonly', width=24,
                                  values=(SCOPE_VISIBLE, SCOPE_PAGE, SCOPE_ALL), font=('', 9))
        scope_box.pack(side='right')
        # ホイールでの意図しない切り替え(と一覧の同時スクロール)を防ぐ。
        for seq in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
            scope_box.bind(seq, lambda _e: 'break')
        ttk.Label(pager_row, text='一括選択範囲：').pack(side='right')
        self.compact_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(pager_row, text='コンパクト表示', variable=self.compact_var,
                         command=self._on_compact_change).pack(side='right', padx=(0, 10))

        mid = ttk.Frame(self)
        mid.pack(fill='both', expand=True, padx=10)
        pin_width = self.scan_btn._bh
        self.pin_select_btn = RoundedButton(mid, text='\n'.join('最大ファイル以外を一括選択'),
                                             command=self._auto_select_scope, bg=ACCENT_BLUE,
                                             fg='white', font=('', 10, 'bold'), radius=8,
                                             fixed_width=pin_width, stretch_y=True)
        self.pin_select_btn.pack(side='right', fill='y', padx=(6, 0))
        self.canvas = tk.Canvas(mid, highlightthickness=0, bg=APP_BG)
        vscroll = ttk.Scrollbar(mid, orient='vertical', command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=vscroll.set)
        vscroll.pack(side='right', fill='y')
        self.canvas.pack(side='left', fill='both', expand=True)
        self.result_frame = ttk.Frame(self.canvas)
        self.result_window = self.canvas.create_window((0, 0), window=self.result_frame, anchor='nw')
        self.result_frame.bind('<Configure>', lambda e: self.canvas.configure(scrollregion=self.canvas.bbox('all')))
        self.canvas.bind('<Configure>', lambda e: self.canvas.itemconfig(self.result_window, width=e.width))
        self.canvas.bind_all('<MouseWheel>', self._on_mousewheel)
        vscroll.configure(command=self._on_scrollbar_move)

        bottom = ttk.Frame(self, padding=10)
        bottom.pack(fill='x')
        ttk.Label(bottom, textvariable=self.action_msg_var, foreground=MUTED_TEXT).pack(side='left')
        self.spinner_label = ttk.Label(bottom, text='', foreground=MUTED_TEXT, anchor='w')
        self.spinner_label.pack(side='left', padx=(16, 0))

        trash_label = '選択した画像をゴミ箱へ' if HAS_SEND2TRASH else '選択した画像を削除'
        RoundedButton(bottom, text='選択解除', command=self._clear_selection, bg=NEUTRAL, fg='white',
                      font=('', 11), radius=14).pack(side='right')
        RoundedButton(bottom, text='選択した画像を移動...', command=self._move_selected,
                      font=('', 11, 'bold'), radius=14, **WHITE_BUTTON).pack(side='right', padx=6)
        RoundedButton(bottom, text=trash_label, command=self._delete_selected, bg=DANGER, fg='white',
                      font=('', 11, 'bold'), radius=14).pack(side='right', padx=6)

    def _reset_current_page_placeholders(self):
        """実体化済みのグループを一旦プレースホルダーに戻し、見えている範囲だけ
        読み込み直す(サムネイルサイズ/コンパクト表示の切り替えで共通して使う)。"""
        if not self._group_frames:
            return
        self.thumb_cache.clear()
        self.card_widgets.clear()
        for gf in self._group_frames:
            if not gf.winfo_exists():
                continue
            for child in gf.winfo_children():
                child.destroy()
            gf.configure(height=self._placeholder_height(gf._group_data))
            gf.pack_propagate(False)
            ph_label = tk.Label(gf, text=f'グループ {gf._group_index} ({len(gf._group_data)}枚) - スクロールすると読み込みます',
                                 bg=APP_BG, fg=MUTED_TEXT)
            ph_label.pack(expand=True)
            gf._placeholder_label = ph_label
            gf._populated = False
        self.after(30, self._check_visible_groups)
        self.after(250, self._poll_visible_groups)

    def _on_thumb_size_change(self):
        self._reset_current_page_placeholders()

    def _on_compact_change(self):
        self._reset_current_page_placeholders()

    def _on_threshold_change(self, _val):
        v = self.threshold_var.get()
        if v <= 3:
            desc = '厳しい(ほぼ同一の画像のみ拾う)'
        elif v <= 8:
            desc = '普通'
        else:
            desc = '緩い(遠目に似ている程度も拾う)'
        self.thresh_label.config(text=f'類似度のしきい値: {v} ({desc})')

    def _refresh_progress_msg(self):
        self.progress_msg_var.set('\n'.join([
            self._progress_lines['load'],
            self._progress_lines['compare'],
            self._progress_lines['render'],
        ]))

    def _set_progress_line(self, key, text):
        self._progress_lines[key] = text
        self._refresh_progress_msg()

    def _reset_progress_lines(self):
        self._progress_lines = {
            'load': '読み込み: -',
            'compare': '比較: -',
            'render': 'サムネイル表示: -',
        }
        self._refresh_progress_msg()

    def _on_mousewheel(self, event):
        self.canvas.yview_scroll(int(-1 * (event.delta / 120)), 'units')
        self._check_visible_groups()

    def _on_scrollbar_move(self, *args):
        self.canvas.yview(*args)
        self._check_visible_groups()

    def _set_busy(self, busy):
        self._busy = busy
        if not busy:
            self.spinner_label.config(text='')

    def _tick_spinner(self):
        if self._busy:
            ch = self._spinner_chars[self._spinner_i % len(self._spinner_chars)]
            self.spinner_label.config(text=f'{ch}  処理中...  {ch}')
            self._spinner_i += 1
        self.after(120, self._tick_spinner)

    def _log_callback_exception(self, exc_type, exc_value, tb):
        import traceback
        log_path = get_script_dir() / 'error_log.txt'
        try:
            with open(log_path, 'a', encoding='utf-8') as f:
                f.write('========================================\n')
                f.write(datetime.datetime.now().isoformat() + '\n')
                traceback.print_exception(exc_type, exc_value, tb, file=f)
        except Exception:
            pass

    def _choose_folder(self):
        d = filedialog.askdirectory(title='対象フォルダを選択')
        if d:
            self.folder_var.set(d)

    def _show_help(self):
        exts = ', '.join(sorted(SUPPORTED_EXTS))
        messagebox.showinfo(APP_TITLE,
            f'【対応している拡張子】\n{exts}\n\n'
            '【使い方】\n'
            '1. 「①参照」で対象フォルダを選ぶ(サブフォルダも含めるかはチェックで切り替え)\n'
            '2. 「②」の類似度のしきい値で、どれくらい似ていたら同じグループとみなすかを調整する\n'
            '   (値が小さいほど厳密に「そっくり」なものだけを拾う)\n'
            '3. 「③スキャン開始」でフォルダを読み込み、類似・重複画像をグループ化する\n'
            '4. しきい値だけ変えて見直したい場合は、しきい値の横の「更新」を押すと\n'
            '   フォルダの再読み込みをせずにグループだけ組み直せる\n'
            '5. 各画像はクリックで選択(赤枠)。右端の「最大ファイル以外を一括選択」で、\n'
            '   「一括選択範囲」のグループをまとめて選択できる\n'
            '6. 選択した画像は「ゴミ箱へ」または「移動...」で整理する\n'
            '   (複数ページにまたがって選択しても、まとめて削除・移動できます)\n\n'
            'グループ数が多い場合は複数ページに分けて表示されます。')

    def _start_scan(self):
        folder = self.folder_var.get().strip()
        if not folder or not Path(folder).is_dir():
            messagebox.showwarning(APP_TITLE, '有効なフォルダを選択してください。')
            return
        self._clear_results()
        self._selected_paths.clear()
        self.action_msg_var.set('')
        self._reset_progress_lines()
        self._all_groups = []
        self._current_page = 0
        self._scan_items = []
        self.regroup_btn.config(state='disabled')
        self.pager_var.set('')
        self.pager_prev_btn.config(state='disabled')
        self.pager_next_btn.config(state='disabled')
        self.scan_btn.config(state='disabled')
        self.cancel_btn.config(state='normal')
        self.stop_early_btn.config(state='normal')
        self.progress.config(value=0, maximum=100)
        self._set_busy(True)
        self.worker = ScanWorker(Path(folder), self.recursive_var.get(), self.threshold_var.get(), self.q)
        self.worker.start()
        self.after(100, self._poll_queue)

    def _start_regroup(self):
        if not self._scan_items:
            return
        self._clear_results()
        self._selected_paths.clear()
        self.action_msg_var.set('')
        self._reset_progress_lines()
        self._all_groups = []
        self._current_page = 0
        self.pager_var.set('')
        self.pager_prev_btn.config(state='disabled')
        self.pager_next_btn.config(state='disabled')
        self.scan_btn.config(state='disabled')
        self.regroup_btn.config(state='disabled')
        self.cancel_btn.config(state='normal')
        self.progress.config(value=0, maximum=100)
        self._set_busy(True)
        self.worker = RegroupWorker(self._scan_items, self.threshold_var.get(), self.q)
        self.worker.start()
        self.after(100, self._poll_queue)

    def _cancel_scan(self):
        if self.worker:
            self.worker.cancel()
        self._set_progress_line('load', '読み込み: 中止しています...')
        self.cancel_btn.config(state='disabled')
        self.stop_early_btn.config(state='disabled')

    def _stop_scan_early(self):
        if self.worker:
            self.worker.stop_early()
        self._set_progress_line('load', '読み込み: ここまでの結果で打ち切っています...')
        self.cancel_btn.config(state='disabled')
        self.stop_early_btn.config(state='disabled')

    def _stop_early_clicked(self):
        if self.worker and self.worker.is_alive():
            self._stop_scan_early()

    # 1回の確認で処理する通知の上限。通知が続いても画面の操作を受け付けられるようにする。
    MAX_MESSAGES_PER_POLL = 500

    def _poll_queue(self):
        """ワーカーから届いた通知を、たまっている分まとめて処理する。
        (1回に1件ずつだと、枚数が多いほど画面がワーカーより大きく遅れる)"""
        for _ in range(self.MAX_MESSAGES_PER_POLL):
            try:
                kind, payload = self.q.get_nowait()
            except queue.Empty:
                break
            if kind == 'status':
                self._set_progress_line('load', payload)
            elif kind == 'progress':
                i, total = payload
                self.progress.config(maximum=max(total, 1), value=i)
                self._set_progress_line('load', f'読み込み: {i}/{total}枚')
            elif kind == 'compare_progress':
                done, total = payload
                self.progress.config(maximum=max(total, 1), value=done)
                self._set_progress_line('compare', f'比較: {done}/{total}')
            elif kind == 'done':
                self._on_scan_done(payload)
                return
            elif kind == 'cancelled':
                self._set_progress_line('load', '読み込み: 中止しました')
                self._scan_finished_ui()
                self._set_busy(False)
                return
            elif kind == 'error':
                messagebox.showerror(APP_TITLE, f'エラーが発生しました:\n{payload}')
                self._scan_finished_ui()
                self._set_busy(False)
                return
        self.after(100, self._poll_queue)

    def _scan_finished_ui(self):
        self.scan_btn.config(state='normal')
        self.cancel_btn.config(state='disabled')
        self.stop_early_btn.config(state='disabled')
        self.regroup_btn.config(state='normal' if self._scan_items else 'disabled')

    def _on_scan_done(self, payload):
        groups, items = payload
        self._scan_items = items
        self.cancel_btn.config(state='disabled')
        self.stop_early_btn.config(state='disabled')
        self.scan_btn.config(state='normal')
        self.regroup_btn.config(state='normal' if self._scan_items else 'disabled')
        if not groups:
            self._set_progress_line('render', 'サムネイル表示: 対象なし(類似・重複する画像は見つかりませんでした)')
            self._set_busy(False)
            return
        self._all_groups = groups
        self._current_page = 0
        self._render_page()

    def _clear_results(self):
        for child in self.result_frame.winfo_children():
            child.destroy()
        self.thumb_cache.clear()
        self.card_widgets.clear()
        self._group_frames = []

    def _live_groups(self):
        """残っているグループを (グループ番号, 中身) で返す。
        番号はスキャン時のまま変えない(削除・移動で空になった番号は欠番)。"""
        return [(i, g) for i, g in enumerate(self._all_groups, 1) if g]

    def _total_pages(self):
        return max(1, (self._count_groups() + GROUPS_PER_PAGE - 1) // GROUPS_PER_PAGE)

    def _page_groups(self):
        start = self._current_page * GROUPS_PER_PAGE
        return self._live_groups()[start:start + GROUPS_PER_PAGE]

    def _render_page(self):
        self._current_page = max(0, min(self._current_page, self._total_pages() - 1))
        self._clear_results()
        for gi, group in self._page_groups():
            self._create_group_placeholder(gi, group)
        self.progress.config(maximum=1, value=1)
        self._set_busy(False)
        self._update_page_status()
        self.canvas.yview_moveto(0)
        self.after(30, self._check_visible_groups)
        self.after(250, self._poll_visible_groups)

    def _refill_page(self):
        """削除・移動で現在のページに空きができたら、後ろのグループを詰めて表示する。
        読み込み済みのグループは作り直さないので、表示位置はほぼ保たれる。"""
        self._refill_pending = False
        if not self._all_groups:
            return
        if self._current_page >= self._total_pages():
            self._render_page()
            return
        target = self._page_groups()
        wanted = {gi for gi, _g in target}
        # 前のページのグループが減ると、先頭のグループは前のページへ移る。
        for gf in [gf for gf in self._group_frames if gf._group_index not in wanted]:
            self.card_widgets[:] = [e for e in self.card_widgets if e['group_frame'] is not gf]
            gf.destroy()
            self._group_frames.remove(gf)
        shown = {gf._group_index for gf in self._group_frames}
        added = [(gi, g) for gi, g in target if gi not in shown]
        for gi, group in added:
            self._create_group_placeholder(gi, group)
        self._update_page_status()
        if added:
            self.after(30, self._check_visible_groups)
            self.after(250, self._poll_visible_groups)

    def _count_groups(self):
        return sum(1 for g in self._all_groups if g)

    def _update_page_status(self):
        page = self._page_groups()
        if page:
            images = sum(len(g) for _gi, g in page)
            text = (f'サムネイル表示: グループ{page[0][0]}〜{page[-1][0]} / 全{self._count_groups()}({images}枚)')
        else:
            text = 'サムネイル表示: 残っているグループはありません'
        self._set_progress_line('render', text)
        self._update_pager_label()
        self.pager_prev_btn.config(state='normal' if self._current_page > 0 else 'disabled')
        self.pager_next_btn.config(
            state='normal' if self._current_page < self._total_pages() - 1 else 'disabled')

    def _update_pager_label(self):
        if not self._all_groups:
            return
        self.pager_var.set(f'ページ {self._current_page + 1} / {self._total_pages()}(全{self._count_groups()}グループ)')

    def _go_prev_page(self):
        if self._current_page > 0:
            self._current_page -= 1
            self._render_page()

    def _go_next_page(self):
        if self._current_page < self._total_pages() - 1:
            self._current_page += 1
            self._render_page()

    def _poll_visible_groups(self):
        if not getattr(self, 'canvas', None) or not self.canvas.winfo_exists():
            return
        self._check_visible_groups()
        if any((not gf._populated) for gf in self._group_frames if gf.winfo_exists()):
            self.after(250, self._poll_visible_groups)

    # グループ枠のうちサムネイル以外(見出し・余白・通常表示のファイル名など)のおおよその高さ。
    # キーはコンパクト表示かどうか。
    PLACEHOLDER_EXTRA = {True: 42, False: 88}

    def _placeholder_height(self, group):
        """読み込み前の仮枠の高さを、読み込み後の高さに近い値で見積もる。
        読み込み後とずれると、スクロール中に表示位置が動くため。"""
        disp = THUMB_SIZE_OPTIONS.get(self.thumb_size_var.get(), 150)
        heights = []
        for item in group:
            thumb = item[5]
            if thumb is None:
                heights.append(disp)
            else:
                tw, th = thumb.size
                heights.append(round(th * min(1.0, disp / max(tw, th))))
        return max(heights, default=disp) + self.PLACEHOLDER_EXTRA[bool(self.compact_var.get())]

    def _create_group_placeholder(self, gi, group):
        gframe = tk.Frame(self.result_frame, bg=APP_BG, highlightbackground=BORDER,
                           highlightthickness=1, bd=0, height=self._placeholder_height(group))
        gframe.pack(fill='x', padx=4, pady=6)
        gframe.pack_propagate(False)
        ph_label = tk.Label(gframe, text=f'グループ {gi} ({len(group)}枚) - スクロールすると読み込みます',
                             bg=APP_BG, fg=MUTED_TEXT)
        ph_label.pack(expand=True)
        gframe._group_index = gi
        gframe._group_data = group
        gframe._populated = False
        gframe._placeholder_label = ph_label
        self._group_frames.append(gframe)

    def _check_visible_groups(self):
        if not getattr(self, 'canvas', None) or not self.canvas.winfo_exists():
            return
        if not self._group_frames:
            return
        top_y = self.canvas.canvasy(0)
        bottom_y = top_y + self.canvas.winfo_height()
        margin = 600
        MAX_PER_CHECK = 4
        done_count = 0
        for gf in self._group_frames:
            if done_count >= MAX_PER_CHECK:
                break
            if not gf.winfo_exists() or gf._populated:
                continue
            gy = gf.winfo_y()
            gh = gf.winfo_height()
            if gy + gh > top_y - margin and gy < bottom_y + margin:
                self._populate_group(gf)
                done_count += 1

    def _populate_group(self, gframe):
        if gframe._populated:
            return
        self._prune_missing(gframe)
        if not gframe.winfo_exists():
            return
        gframe._populated = True
        gi = gframe._group_index
        group = gframe._group_data
        for child in gframe.winfo_children():
            child.destroy()
        gframe.pack_propagate(True)
        gframe.configure(height=1)
        header = ttk.Label(gframe, text=f'グループ {gi} ({len(group)}枚)', font=('', 10, 'bold'))
        header.pack(anchor='w', padx=4, pady=(4, 0))
        gframe._header = header
        _canvas, row_frame = self._create_hscroll_row(gframe)
        compact = self.compact_var.get()
        for item in group:
            path, _phash, size_bytes, w, h, thumb = item
            self._add_card(row_frame, gframe, path, size_bytes, w, h, thumb=thumb, compact=compact)
        # 画面外のグループは <Configure> がすぐに届かないので、ここで高さを合わせる。
        row_frame.update_idletasks()
        _canvas.configure(height=row_frame.winfo_reqheight())

    def _create_hscroll_row(self, parent):
        """グループ内のサムネイル行を横スクロール可能にするキャンバスを作る。
        横スクロールバーと、マウスドラッグ(左ボタンで掴んで横に送る)の両方に対応する。"""
        outer = ttk.Frame(parent)
        outer.pack(fill='x', expand=True)
        # 高さを指定しないと Tk の初期値(約270px)になり、サムネイルの下に大きな隙間ができる。
        canvas = tk.Canvas(outer, highlightthickness=0, bg=APP_BG, height=1)
        hbar = ttk.Scrollbar(outer, orient='horizontal', command=canvas.xview)
        canvas.configure(xscrollcommand=hbar.set)
        canvas.pack(side='top', fill='x', expand=True)
        inner = ttk.Frame(canvas)
        canvas.create_window((0, 0), window=inner, anchor='nw')

        def update_hscrollbar(c=canvas, bar=hbar, row=inner):
            # 横に収まらないグループだけ横スクロールバーを出す。
            if c.winfo_width() > 1 and row.winfo_reqwidth() > c.winfo_width():
                if not bar.winfo_manager():
                    bar.pack(side='top', fill='x')
            else:
                bar.pack_forget()
                c.xview_moveto(0)

        def on_inner_configure(_e, c=canvas, row=inner):
            c.configure(scrollregion=c.bbox('all'), height=row.winfo_reqheight())
            update_hscrollbar()

        inner.bind('<Configure>', on_inner_configure)
        canvas.bind('<Configure>', lambda _e: update_hscrollbar())
        self._bind_drag_scroll(canvas, canvas)
        self._bind_drag_scroll(inner, canvas)
        canvas.bind('<Shift-MouseWheel>', lambda e, c=canvas: c.xview_scroll(int(-1 * (e.delta / 120)), 'units'))
        return (canvas, inner)

    def _bind_drag_scroll(self, widget, canvas):
        widget.bind('<ButtonPress-1>', lambda e, c=canvas: c.scan_mark(e.x_root, e.y_root), add='+')
        widget.bind('<B1-Motion>', lambda e, c=canvas: c.scan_dragto(e.x_root, e.y_root, gain=1), add='+')

    SELECTED_BORDER = DANGER
    SELECTED_THICKNESS = 4

    def _add_card(self, row_frame, group_frame, path, size_bytes, w, h, thumb=None, compact=False):
        card = tk.Frame(row_frame, bg=CARD_BG, highlightbackground=BORDER, highlightthickness=1, bd=0)
        pad = 3 if compact else 8
        inner = tk.Frame(card, bg=CARD_BG, padx=pad, pady=pad)
        inner.pack()
        card.pack(side='left', padx=3 if compact else 6, pady=2 if compact else 4)
        self._bind_drag_scroll(card, self._find_ancestor_canvas(row_frame))
        self._bind_drag_scroll(inner, self._find_ancestor_canvas(row_frame))

        disp_size = THUMB_SIZE_OPTIONS.get(self.thumb_size_var.get(), 150)
        photo = None
        if thumb is not None:
            try:
                disp = thumb.copy()
                disp.thumbnail((disp_size, disp_size))
                photo = ImageTk.PhotoImage(on_checkerboard(disp))
            except Exception:
                photo = None

        if photo is None:
            try:
                im = make_thumbnail(load_oriented(path), (disp_size, disp_size))
                photo = ImageTk.PhotoImage(on_checkerboard(im))
            except Exception:
                photo = None

        if photo:
            self.thumb_cache.append(photo)
            lbl_img = tk.Label(inner, image=photo, cursor='hand2', bg=CARD_BG)
        else:
            lbl_img = tk.Label(inner, text='(表示不可)', width=18, height=8, bg=CARD_BG, fg=MUTED_TEXT)
        lbl_img.pack()
        lbl_img.bind('<Double-Button-1>', lambda e, p=path: self._open_image(p))

        # 選択状態はページをまたいで self._selected_paths に永続化する。
        # var はこのカード(ウィジェット)がある間だけ有効な「表示用」の状態で、
        # 実際の選択の正本は self._selected_paths 側。
        var = tk.BooleanVar(value=(path in self._selected_paths))

        def _update_border(*_args, _card=card, _path=path, _var=var):
            if _var.get():
                _card.configure(highlightbackground=self.SELECTED_BORDER, highlightthickness=self.SELECTED_THICKNESS)
                self._selected_paths.add(_path)
            else:
                _card.configure(highlightbackground=BORDER, highlightthickness=1)
                self._selected_paths.discard(_path)

        var.trace_add('write', _update_border)
        _update_border()  # 復元されたページで選択済みの枠線をすぐに反映する

        def _toggle_select(_e=None, v=var):
            v.set(not v.get())

        lbl_img.bind('<Button-1>', _toggle_select, add='+')

        size_kb = size_bytes / 1024
        info_lbl = None
        if not compact:
            info_text = f'{path.name}\n{w}x{h} / {size_kb:.0f}KB'
            info_lbl = ttk.Label(inner, text=info_text, wraplength=150, justify='center',
                                  font=('', 8), style='CardText.TLabel')
            info_lbl.pack()

        entry = {
            'path': path,
            'var': var,
            'card': card,
            'group_frame': group_frame,
            'row_frame': row_frame,
        }
        self.card_widgets.append(entry)

        menu = tk.Menu(card, tearoff=0)
        menu.add_command(label='この画像を開く', command=lambda p=path: self._open_image(p))
        menu.add_separator()
        trash_txt = 'この画像をゴミ箱へ' if HAS_SEND2TRASH else 'この画像を削除'
        menu.add_command(label=trash_txt, command=lambda e=entry: self._delete_entries([e]))
        menu.add_command(label='この画像を移動...', command=lambda e=entry: self._move_entries([e]))

        def show_menu(event, m=menu):
            m.tk_popup(event.x_root, event.y_root)

        for w_ in (card, lbl_img, info_lbl):
            if w_ is not None:
                w_.bind('<Button-3>', show_menu)

        return entry

    def _find_ancestor_canvas(self, widget):
        w = widget
        while w is not None:
            if isinstance(w, tk.Canvas):
                return w
            w = w.master
        return self.canvas

    def _open_image(self, path):
        try:
            if os.name == 'nt':
                os.startfile(str(path))
            elif sys.platform == 'darwin':
                subprocess.run(['open', str(path)])
            else:
                subprocess.run(['xdg-open', str(path)])
        except Exception as e:
            messagebox.showerror(APP_TITLE, f'画像を開けませんでした:\n{e}')

    def _clear_selection(self):
        self._selected_paths.clear()
        for e in self.card_widgets:
            e['var'].set(False)

    def _auto_select_group(self, group_frame):
        """このグループの中で先頭(=一番サイズが大きい)以外を選択する。"""
        self._prune_missing(group_frame)
        entries = [e for e in self.card_widgets if e['group_frame'] is group_frame]
        for i, e in enumerate(entries):
            e['var'].set(i != 0)

    def _auto_select_scope(self):
        """「一括選択範囲」のグループで、最大ファイル以外を選択する。"""
        scope = self.scope_var.get()
        if scope == SCOPE_VISIBLE:
            self._auto_select_current_group()
        elif scope == SCOPE_ALL:
            self._auto_select_all()
        else:
            self._auto_select_page()

    def _auto_select_page(self):
        self._select_in_groups(lambda: [g for _gi, g in self._page_groups()])

    def _auto_select_all(self):
        self._select_in_groups(lambda: [g for _gi, g in self._live_groups()])

    def _select_in_groups(self, get_groups):
        """画像を画面に読み込まず、スキャン結果から選択する(全ページでも軽い)。
        各グループはファイルの大きい順に並んでいるので、先頭以外を選ぶ。"""
        if not get_groups():
            messagebox.showinfo(APP_TITLE, '対象のグループがありません。')
            return
        self.configure(cursor='watch')
        self.update_idletasks()
        try:
            # 無くなったファイルを先に除く(残すと、それが「最大」の扱いになる)
            self._forget_paths({item[0] for g in get_groups() for item in g if not item[0].exists()})
            self._refill_page()
            groups = get_groups()
            for group in groups:
                self._selected_paths.discard(group[0][0])
                self._selected_paths.update(item[0] for item in group[1:])
            for e in self.card_widgets:
                e['var'].set(e['path'] in self._selected_paths)
        finally:
            self.configure(cursor='')
        self.action_msg_var.set(
            f'{len(groups)}グループから最大ファイル以外を選択しました(選択中: {len(self._selected_paths)}枚)')

    def _visible_group_frames(self):
        if not self._group_frames:
            return []
        top_y = self.canvas.canvasy(0)
        bottom_y = top_y + self.canvas.winfo_height()
        visible = []
        for gf in self._group_frames:
            if not gf.winfo_exists():
                continue
            gy = gf.winfo_y()
            gh = gf.winfo_height()
            if gy + gh > top_y and gy < bottom_y:
                visible.append(gf)
        return visible

    def _auto_select_current_group(self):
        frames = self._visible_group_frames()
        if not frames:
            messagebox.showinfo(APP_TITLE, '対象のグループがありません。')
            return
        for gf in frames:
            if not gf.winfo_exists():
                continue
            if not gf._populated:
                self._populate_group(gf)
            if gf.winfo_exists():
                self._auto_select_group(gf)

    def _get_selected_entries(self):
        """現在のページで選択されているものだけでなく、
        他のページで選択されたまま残っているものも含めて、
        選択中の全画像を返す。"""
        live = [e for e in self.card_widgets if e['var'].get()]
        live_paths = {e['path'] for e in live}
        others = [
            {'path': p, 'var': None, 'card': None, 'group_frame': None, 'row_frame': None}
            for p in self._selected_paths if p not in live_paths
        ]
        return live + others

    def _remove_entries_from_ui(self, entries):
        self._forget_paths({e['path'] for e in entries})

    def _prune_missing(self, group_frame):
        if not group_frame.winfo_exists():
            return
        missing = {item[0] for item in group_frame._group_data if not item[0].exists()}
        if missing:
            self._forget_paths(missing)

    def _forget_paths(self, paths):
        """削除・移動した(または無くなった)画像を、選択状態・スキャン結果・
        グループ・画面のすべてから取り除く。どれかに残ると、再描画で復活して
        「最大以外を選択」の基準になり、残すべき画像まで選ばれてしまう。
        残り1枚になったグループは、重複ではなくなるので一覧から外す。"""
        if not paths:
            return
        paths = set(paths)
        self._scan_items = [item for item in self._scan_items if item[0] not in paths]

        # グループは表示側と同じリストを共有しているので、中身だけを書き換える。
        for group in self._all_groups:
            if not any(item[0] in paths for item in group):
                continue
            group[:] = [item for item in group if item[0] not in paths]
            if len(group) < 2:
                paths.update(item[0] for item in group)
                group.clear()

        self._selected_paths.difference_update(paths)
        for e in [e for e in self.card_widgets if e['path'] in paths]:
            e['card'].destroy()
            self.card_widgets.remove(e)

        for gf in list(self._group_frames):
            if not gf._group_data:
                gf.destroy()
                self._group_frames.remove(gf)
            elif gf.winfo_exists() and not gf._populated:
                gf._placeholder_label.config(
                    text=f'グループ {gf._group_index} ({len(gf._group_data)}枚) - スクロールすると読み込みます')
        for e in self.card_widgets:
            gf = e['group_frame']
            gf._header.config(text=f'グループ {gf._group_index} ({len(gf._group_data)}枚)')

        self.regroup_btn.config(
            state='normal' if self._scan_items and str(self.scan_btn.cget('state')) == 'normal' else 'disabled')
        self._update_pager_label()
        # 読み込み処理の途中で呼ばれることがあるので、詰め直しは後で行う。
        if not self._refill_pending:
            self._refill_pending = True
            self.after_idle(self._refill_page)

    def _delete_selected(self):
        entries = self._get_selected_entries()
        if not entries:
            messagebox.showinfo(APP_TITLE, '画像が選択されていません。')
            return
        self._delete_entries(entries)

    def _delete_entries(self, entries):
        names = '\n'.join(str(e['path'].name) for e in entries[:10])
        more = '' if len(entries) <= 10 else f'\n...他{len(entries) - 10}枚'
        dest = 'ゴミ箱' if HAS_SEND2TRASH else '完全削除(元に戻せません)'
        paths = {e['path'] for e in entries}
        group_count = sum(1 for g in self._all_groups if any(item[0] in paths for item in g))
        on_page = {item[0] for _gi, g in self._page_groups() for item in g}
        summary = f'対象: {group_count}グループ / うち現在のページ以外: {len(paths - on_page)}枚'
        if not messagebox.askyesno(APP_TITLE,
                                    f'{len(entries)}枚の画像を{dest}に送ります。\n{summary}'
                                    f'\n\n{names}{more}\n\nよろしいですか?'):
            return
        errors = []
        done = []
        for e in entries:
            p = e['path']
            try:
                if HAS_SEND2TRASH:
                    send2trash(str(p))
                else:
                    p.unlink()
                done.append(e)
            except Exception as ex:
                errors.append(f'{p.name}: {ex}')
        self._remove_entries_from_ui(done)
        if errors:
            messagebox.showerror(APP_TITLE, '一部の画像を削除できませんでした:\n' + '\n'.join(errors))
        self.action_msg_var.set(f'{len(done)}枚を削除しました。')

    def _move_selected(self):
        entries = self._get_selected_entries()
        if not entries:
            messagebox.showinfo(APP_TITLE, '画像が選択されていません。')
            return
        self._move_entries(entries)

    def _move_entries(self, entries):
        dest_dir = filedialog.askdirectory(title='移動先フォルダを選択')
        if not dest_dir:
            return
        dest_dir = Path(dest_dir)
        errors = []
        done = []
        for e in entries:
            p = e['path']
            try:
                target = dest_dir / p.name
                if target.exists():
                    stem, suffix = p.stem, p.suffix
                    i = 1
                    while target.exists():
                        target = dest_dir / f'{stem}_{i}{suffix}'
                        i += 1
                shutil.move(str(p), str(target))
                done.append(e)
            except Exception as ex:
                errors.append(f'{p.name}: {ex}')
        self._remove_entries_from_ui(done)
        if errors:
            messagebox.showerror(APP_TITLE, '一部の画像を移動できませんでした:\n' + '\n'.join(errors))
        self.action_msg_var.set(f'{len(done)}枚を移動しました。')


def main():
    app = App()
    app.mainloop()


if __name__ == '__main__':
    main()
