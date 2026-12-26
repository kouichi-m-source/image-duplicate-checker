"""EXIFの向きの反映と、透明サムネイルの市松模様を確認する。"""
import queue
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import image_compare as ic


class OrientationTest(unittest.TestCase):

    def test_exif_rotated_photo_matches_upright_copy(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        upright = Image.new('RGB', (200, 120), 'white')
        ImageDraw.Draw(upright).polygon([(10, 10), (120, 20), (30, 100)], fill='black')
        upright.save(d / 'upright.png')
        exif = Image.Exif()
        exif[0x0112] = 6  # 表示するときに右へ90度回す
        upright.transpose(Image.Transpose.ROTATE_90).save(d / 'rotated.jpg', exif=exif, quality=95)

        q = queue.Queue()
        ic.ScanWorker(d, False, 4, q).run()
        while True:
            kind, payload = q.get_nowait()
            if kind in ('done', 'error'):
                break
        self.assertEqual(kind, 'done', payload)
        groups, items = payload
        self.assertEqual(len(groups), 1)
        self.assertEqual({(t[3], t[4]) for t in items}, {(200, 120)})


class CheckerboardTest(unittest.TestCase):

    def test_transparent_area_gets_checkerboard(self):
        im = Image.new('RGBA', (32, 32), (0, 0, 0, 0))
        out = ic.on_checkerboard(ic.make_thumbnail(im, (32, 32)))
        self.assertEqual(out.getpixel((0, 0)), (0xE8, 0xE8, 0xE8))
        self.assertEqual(out.getpixel((8, 0)), (0xC4, 0xC4, 0xC4))

    def test_opaque_image_is_unchanged(self):
        im = Image.new('RGB', (32, 32), 'red')
        out = ic.on_checkerboard(ic.make_thumbnail(im, (32, 32)))
        self.assertEqual(out.getpixel((0, 0)), (255, 0, 0))


if __name__ == '__main__':
    unittest.main()
