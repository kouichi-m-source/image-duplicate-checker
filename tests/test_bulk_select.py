"""一括選択の範囲、ページの詰め直し、削除前の確認を確認する。

実行: python -m unittest discover -s tests
画面(Tk)を使うため、ディスプレイのある環境で実行してください。
ファイルは一時フォルダの仮のものだけを使います。
"""
import gc
import importlib.machinery
import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

_SRC = Path(__file__).resolve().parent.parent / '画像重複チェッカー.pyw'
_loader = importlib.machinery.SourceFileLoader('checker_bulk', str(_SRC))
checker = importlib.util.module_from_spec(importlib.util.spec_from_loader('checker_bulk', _loader))
_loader.exec_module(checker)


class BulkSelectTest(unittest.TestCase):

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        p = mock.patch.object(checker, 'GROUPS_PER_PAGE', 3)
        p.start()
        self.addCleanup(p.stop)
        self.app = checker.App()
        self.addCleanup(self._close)
        thumb = Image.new('RGB', (220, 165), 'gray')
        self.groups = []
        for g in range(1, 9):
            group = []
            for i, size in enumerate((200, 100)):
                path = self.dir / f'g{g}_{i}.jpg'
                path.write_bytes(b'x')
                group.append((path, 0, size, 80, 60, thumb))
            self.groups.append(group)
        self.app._all_groups = self.groups
        self.app._render_page()
        self.app.update()

    def _close(self):
        self.app.destroy()
        del self.app
        gc.collect()

    def numbers(self):
        return [gf._group_index for gf in self.app._group_frames]

    def selected(self):
        return sorted(p.name for p in self.app._selected_paths)

    def test_default_scope_is_page(self):
        self.assertEqual(self.app.scope_var.get(), checker.SCOPE_PAGE)
        self.app._auto_select_scope()
        self.assertEqual(self.selected(), ['g1_1.jpg', 'g2_1.jpg', 'g3_1.jpg'])

    def test_all_pages_without_loading(self):
        self.app.scope_var.set(checker.SCOPE_ALL)
        with mock.patch.object(self.app, '_populate_group') as populate:
            self.app._auto_select_scope()
        populate.assert_not_called()
        self.assertEqual(self.selected(), [f'g{g}_1.jpg' for g in range(1, 9)])

    def test_page_is_refilled_and_numbers_kept(self):
        self.app._forget_paths({item[0] for item in self.groups[1]})
        self.app.update()
        self.assertEqual(self.numbers(), [1, 3, 4])

    def test_removing_earlier_page_shifts_current_page(self):
        self.app._go_next_page()
        self.assertEqual(self.numbers(), [4, 5, 6])
        self.app._forget_paths({item[0] for item in self.groups[0]})
        self.app.update()
        self.assertEqual(self.numbers(), [5, 6, 7])

    def test_last_page_emptied(self):
        self.app._current_page = 2
        self.app._render_page()
        self.app._forget_paths({item[0] for g in self.groups[6:] for item in g})
        self.app.update()
        self.assertEqual(self.app._current_page, 1)
        self.assertEqual(self.numbers(), [4, 5, 6])

    def test_confirm_shows_groups_and_other_pages(self):
        self.app._auto_select_all()
        with mock.patch.object(checker.messagebox, 'askyesno', return_value=False) as ask:
            self.app._delete_selected()
        self.assertIn('対象: 8グループ / うち現在のページ以外: 5枚', ask.call_args[0][1])


if __name__ == '__main__':
    unittest.main()
