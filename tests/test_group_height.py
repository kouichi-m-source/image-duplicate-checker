"""グループ枠の高さがサムネイルに合うことと、横スクロールバーの出し分けを確認する。

実行: python -m unittest discover -s tests
画面(Tk)を使うため、ディスプレイのある環境で実行してください。
"""
import gc
import importlib.machinery
import importlib.util
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

_SRC = Path(__file__).resolve().parent.parent / '画像重複チェッカー.pyw'
_loader = importlib.machinery.SourceFileLoader('checker_height', str(_SRC))
checker = importlib.util.module_from_spec(importlib.util.spec_from_loader('checker_height', _loader))
_loader.exec_module(checker)


class GroupHeightTest(unittest.TestCase):

    def setUp(self):
        self.app = checker.App()
        self.addCleanup(self._close)
        self.app.geometry('800x750')
        # 仮のデータを表示するので、ファイルの存在確認は止める
        p = mock.patch.object(checker.App, '_prune_missing', lambda *a: None)
        p.start()
        self.addCleanup(p.stop)

    def _close(self):
        self.app.destroy()
        del self.app
        gc.collect()

    def show(self, count, size, compact):
        thumb = Image.new('RGB', (220, 165), 'gray')
        self.app.thumb_size_var.set(size)
        self.app.compact_var.set(compact)
        self.app._all_groups = [[(Path(f'{i}.jpg'), 0, 1000, 800, 600, thumb) for i in range(count)]]
        self.app._render_page()
        gframe = self.app._group_frames[0]
        estimate = self.app._placeholder_height(gframe._group_data)
        self.app._populate_group(gframe)
        for _ in range(3):
            self.app.update()
        outer = gframe.winfo_children()[1]
        canvas = outer.winfo_children()[0]
        hbar = outer.winfo_children()[1]
        row = next(w for w in canvas.winfo_children())
        return gframe, estimate, canvas, hbar, row

    def test_height_follows_thumbnails(self):
        for size in ('小', '中', '大'):
            for compact in (True, False):
                with self.subTest(size=size, compact=compact):
                    gframe, estimate, canvas, hbar, row = self.show(2, size, compact)
                    self.assertEqual(canvas.winfo_height(), row.winfo_reqheight())
                    self.assertLess(abs(gframe.winfo_height() - estimate), 25)
                    self.assertFalse(hbar.winfo_ismapped())

    def test_scrollbar_only_when_row_overflows(self):
        _gframe, _estimate, _canvas, hbar, _row = self.show(20, '中', True)
        self.assertTrue(hbar.winfo_ismapped())


if __name__ == '__main__':
    unittest.main()
