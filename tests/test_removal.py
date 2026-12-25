"""削除・移動した画像が、再描画やグループ更新で復活しないことを確認する。

実行: python -m unittest discover -s tests
画面(Tk)を使うため、ディスプレイのある環境で実行してください。
使うのは一時フォルダに作る仮の画像だけです。
"""
import gc
import importlib.machinery
import importlib.util
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

_SRC = Path(__file__).resolve().parent.parent / '画像重複チェッカー.pyw'
_loader = importlib.machinery.SourceFileLoader('checker', str(_SRC))
checker = importlib.util.module_from_spec(importlib.util.spec_from_loader('checker', _loader))
_loader.exec_module(checker)


def close(test):
    """画面を閉じて、この場(メインスレッド)で後片付けまで済ませる。
    残しておくと、次のテストの読み込みスレッドが古い画面の部品を回収して
    異常終了することがある。"""
    test.app.destroy()
    del test.app
    gc.collect()


class RemovalTest(unittest.TestCase):

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        base = Image.effect_mandelbrot((200, 200), (-2, -1.5, 1, 1.5), 100).convert('RGB')
        base.save(self.dir / 'a.bmp')   # 一番大きい
        base.save(self.dir / 'b.png')
        base.save(self.dir / 'c.jpg', quality=80)
        # send2trash の代わりに普通の削除を使う(実際のゴミ箱を汚さないため)
        for name, value in (('send2trash', os.remove), ('HAS_SEND2TRASH', True)):
            p = mock.patch.object(checker, name, value, create=True)
            p.start()
            self.addCleanup(p.stop)
        for name in ('askyesno', 'showinfo', 'showerror'):
            p = mock.patch.object(checker.messagebox, name, return_value=True)
            p.start()
            self.addCleanup(p.stop)

        self.app = checker.App()
        self.addCleanup(close, self)
        self.app.threshold_var.set(5)
        self.app.folder_var.set(str(self.dir))
        self.app._start_scan()
        self.wait()

    def wait(self):
        end = time.time() + 60
        while time.time() < end:
            self.app.update()
            if (not self.app._busy and self.app.scan_btn.cget('state') == 'normal'
                    and all(g._populated for g in self.app._group_frames)):
                return
            time.sleep(0.01)
        self.fail('画面の処理が終わりませんでした')

    def shown(self):
        return [e['path'].name for e in self.app.card_widgets]

    def redraw(self):
        self.app.compact_var.set(not self.app.compact_var.get())
        self.app._on_compact_change()
        self.wait()

    def select_all_but_largest(self):
        self.app._auto_select_page()
        self.wait()
        return sorted(e['path'].name for e in self.app._get_selected_entries())

    def entry(self, name):
        return next(e for e in self.app.card_widgets if e['path'].name == name)

    def test_deleted_largest_does_not_come_back(self):
        self.app._delete_entries([self.entry('a.bmp')])
        self.redraw()
        self.assertEqual(self.shown(), ['b.png', 'c.jpg'])
        self.assertEqual(self.select_all_but_largest(), ['c.jpg'])

        self.app._delete_entries(self.app._get_selected_entries())
        self.assertEqual(os.listdir(self.dir), ['b.png'])
        self.assertEqual(self.shown(), [])
        self.assertEqual(self.app._count_groups(), 0)

    def test_regroup_and_page_redraw_do_not_restore(self):
        self.app._delete_entries([self.entry('a.bmp')])
        self.app._render_page()
        self.wait()
        self.assertEqual(self.shown(), ['b.png', 'c.jpg'])
        self.app._start_regroup()
        self.wait()
        self.assertEqual(self.shown(), ['b.png', 'c.jpg'])

    def test_moved_image_does_not_come_back(self):
        dest = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, dest, True)
        with mock.patch.object(checker.filedialog, 'askdirectory', return_value=str(dest)):
            self.app._move_entries([self.entry('a.bmp')])
        self.redraw()
        self.assertEqual(self.shown(), ['b.png', 'c.jpg'])

    def test_removed_outside_the_app(self):
        os.remove(self.dir / 'a.bmp')
        self.assertEqual(self.select_all_but_largest(), ['c.jpg'])

    def test_failed_delete_stays(self):
        with mock.patch.object(checker, 'send2trash', side_effect=OSError('失敗')):
            self.app._delete_entries([self.entry('a.bmp')])
        self.redraw()
        self.assertEqual(self.shown(), ['a.bmp', 'b.png', 'c.jpg'])


if __name__ == '__main__':
    unittest.main()
