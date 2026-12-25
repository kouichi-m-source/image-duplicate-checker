"""透明な画像が、形の違いを無視して「同じ」と判定されないことを確認する。

実行: python -m unittest discover -s tests
"""
import importlib.machinery
import importlib.util
import queue
import shutil
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

_SRC = Path(__file__).resolve().parent.parent / '画像重複チェッカー.pyw'
_loader = importlib.machinery.SourceFileLoader('checker', str(_SRC))
checker = importlib.util.module_from_spec(importlib.util.spec_from_loader('checker', _loader))
_loader.exec_module(checker)


def shape(kind, color):
    im = Image.new('RGBA', (100, 100), (0, 0, 0, 0))
    getattr(ImageDraw.Draw(im), kind)([20, 20, 80, 80], fill=color)
    return im


class TransparencyTest(unittest.TestCase):

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)

    def groups(self, images, threshold=0):
        for name, im in images.items():
            im.save(self.dir / name)
        q = queue.Queue()
        checker.ScanWorker(self.dir, False, threshold, q).run()
        while True:
            kind, payload = q.get_nowait()
            if kind == 'error':
                self.fail(payload)
            if kind == 'done':
                groups, items = payload
                self.assertEqual(len(items), len(images))
                return sorted(sorted(t[0].name for t in g) for g in groups)

    def test_different_shapes_are_not_grouped(self):
        for color in ((0, 0, 0, 255), (255, 255, 255, 255)):
            with self.subTest(color=color):
                self.assertEqual(self.groups({'circle.png': shape('ellipse', color),
                                              'square.png': shape('rectangle', color)}), [])

    def test_same_transparent_image_is_grouped(self):
        im = shape('ellipse', (0, 0, 0, 255))
        self.assertEqual(self.groups({'a.png': im, 'b.png': im}), [['a.png', 'b.png']])

    def test_palette_transparency(self):
        images = {}
        for kind in ('ellipse', 'rectangle'):
            im = Image.new('P', (100, 100), 0)
            im.putpalette([0, 0, 0, 0, 0, 0])
            getattr(ImageDraw.Draw(im), kind)([20, 20, 80, 80], fill=1)
            im.info['transparency'] = 0
            images[f'{kind}.png'] = im
        self.assertEqual(self.groups(images), [])

    def test_opaque_images_still_grouped(self):
        base = Image.effect_mandelbrot((200, 200), (-2, -1.5, 1, 1.5), 100).convert('RGB')
        self.assertEqual(self.groups({'a.bmp': base, 'b.png': base, 'c.png': base.convert('RGBA')}),
                         [['a.bmp', 'b.png', 'c.png']])


if __name__ == '__main__':
    unittest.main()
