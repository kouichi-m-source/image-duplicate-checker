"""たまった進捗の通知が、まとめて処理されることを確認する。

実行: python -m unittest discover -s tests
画面(Tk)を使うため、ディスプレイのある環境で実行してください。
"""
import gc
import importlib.machinery
import importlib.util
import unittest
from pathlib import Path
from unittest import mock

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


class ProgressQueueTest(unittest.TestCase):

    def setUp(self):
        self.app = checker.App()
        self.addCleanup(close, self)

    def test_backlog_is_handled_in_one_poll(self):
        for i in range(1, 201):
            self.app.q.put(('progress', (i, 200)))
        self.app.q.put(('done', ([], [])))
        with mock.patch.object(self.app, 'after') as after:
            self.app._poll_queue()
        self.assertTrue(self.app.q.empty())
        self.assertIn('200/200', self.app.progress_msg_var.get())
        after.assert_not_called()  # 完了したので、次の確認は予約しない

    def test_empty_queue_keeps_polling(self):
        with mock.patch.object(self.app, 'after') as after:
            self.app._poll_queue()
        after.assert_called_once_with(100, self.app._poll_queue)


if __name__ == '__main__':
    unittest.main()
