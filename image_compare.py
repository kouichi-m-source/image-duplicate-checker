"""画像の読み込みと比較(ハッシュ計算・類似グループ化)。画面の部品は持たない。"""
import os
import threading
import concurrent.futures
from pathlib import Path
from PIL import Image, ImageDraw, ImageOps
import imagehash
import numpy as np  # imagehash が必要とするので、必ず一緒に入る

SUPPORTED_EXTS = {
    '.bmp', '.gif', '.jpg', '.png', '.tif', '.jpeg', '.tiff', '.webp'
}
THUMB_SIZE = (220, 220)
# 透明部分の下に敷く市松模様の色(呼び名「ミスト」)
CHECKER_COLORS = ('#E8E8E8', '#C4C4C4')
CHECKER_SQUARE = 8


def _has_transparency(im):
    """透明(半透明を含む)の画素がある画像かどうか。"""
    if im.mode in ('RGBA', 'LA', 'PA', 'RGBa', 'La'):
        return True
    return im.mode in ('RGB', 'L', 'P', '1') and 'transparency' in im.info


def load_oriented(path):
    """画像を開き、撮影情報(EXIF)の向きを反映して返す。ファイルは書き換えない。"""
    im = Image.open(path)
    try:
        ImageOps.exif_transpose(im, in_place=True)
    except Exception:
        pass  # EXIFが壊れていても、向きを直さずに画像は扱う
    return im


def make_thumbnail(im, size):
    """縮小画像を作る。透明のある画像は、市松模様を後で敷けるようRGBAのまま残す。"""
    thumb = im.convert('RGBA' if _has_transparency(im) else 'RGB')
    thumb.thumbnail(size)
    return thumb


def on_checkerboard(im):
    """RGBA画像を市松模様の上に重ねる。それ以外はそのまま返す。"""
    if im.mode != 'RGBA':
        return im
    board = Image.new('RGBA', im.size, CHECKER_COLORS[0])
    draw = ImageDraw.Draw(board)
    s = CHECKER_SQUARE
    for y in range(0, im.height, s):
        for x in range(((y // s + 1) % 2) * s, im.width, s * 2):
            draw.rectangle([x, y, x + s - 1, y + s - 1], fill=CHECKER_COLORS[1])
    board.alpha_composite(im)
    return board.convert('RGB')


def _perceptual_hash(im):
    """白背景で作ったpHashと黒背景で作ったpHashを2段に重ねて返す。

    透明部分をそのままRGBに変換すると黒くなることが多く、透明背景に黒い図形を
    描いた画像が、形に関係なく「真っ黒」で一致してしまう。どちらか一方の背景
    だけでは同じ色の図形が消えるので、白と黒の両方で比べる。
    透明の無い画像は、2段とも同じ値になる(判定はこれまでと変わらない)。"""
    if _has_transparency(im):
        rgba = im.convert('RGBA')
        if rgba.getchannel('A').getextrema()[0] < 255:
            hashes = [
                imagehash.phash(Image.alpha_composite(
                    Image.new('RGBA', rgba.size, color), rgba).convert('RGB'))
                for color in ((255, 255, 255, 255), (0, 0, 0, 255))
            ]
            return imagehash.ImageHash(np.stack([h.hash for h in hashes]))
    h = imagehash.phash(im.convert('RGB'))
    return imagehash.ImageHash(np.stack([h.hash, h.hash]))


class _GroupingMixin:
    """ハッシュ計算済みのitems一覧から、しきい値に基づいて類似画像のグループを
    作る処理。ファイルの読み込み(スキャン)そのものとは独立しているので、
    ScanWorker(初回スキャン)とRegroupWorker(しきい値だけ変えた再グループ化)の
    両方から共通で使う。self.threshold / self.q / self._cancel を持つクラスで
    利用することを前提にしている。"""

    def _group_by_similarity(self, items):
        """類似画像をグループ化する。画像が1枚しかないグループ(=似た画像が
        見つからなかった単独の画像)は結果から除外する。"""
        n = len(items)
        parent = list(range(n))

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a, b):
            ra = find(a)
            rb = find(b)
            if ra != rb:
                parent[ra] = rb

        self._compare_with_numpy(items, union)

        if self._cancel:
            return []

        groups_map = {}
        for idx in range(n):
            root = find(idx)
            groups_map.setdefault(root, []).append(items[idx])

        groups = [g for g in groups_map.values() if len(g) > 1]
        for g in groups:
            g.sort(key=lambda t: t[2], reverse=True)
        groups.sort(key=len, reverse=True)
        return groups

    def _compare_with_numpy(self, items, union):
        """総当たり比較は件数が多いと件数の2乗で時間がかかり、データ数が非常に
        多いフォルダでは実質的に終わらなくなってしまう。ここでは同じ総当たり判定を
        numpyの行列演算(BLAS)にまとめて計算することで、同じ正確さのまま
        大幅に高速化している(近似ではなく厳密な総当たり判定のまま)。"""
        n = len(items)
        if n == 0:
            return
        # 白背景と黒背景のハッシュ。両方ともしきい値以内の組だけを同じとみなす。
        backgrounds = []
        for k in (0, 1):
            A = np.array([it[1].hash[k].flatten() for it in items]).astype(np.float32)
            backgrounds.append((A, A.sum(axis=1), A.T.copy()))
        target_cells = 20000000
        block = max(1, min(2048, target_cells // max(n, 1)))
        done = 0
        for start in range(0, n, block):
            if self._cancel:
                return
            end = min(start + block, n)
            dist = np.maximum(*(
                rowsum[start:end, None] + rowsum[None, :] - 2 * (A[start:end] @ AT)
                for A, rowsum, AT in backgrounds))
            for local_i in range(end - start):
                gi = start + local_i
                if gi + 1 >= n:
                    continue
                row = dist[local_i, gi + 1:]
                matches = np.nonzero(row <= self.threshold)[0]
                for off in matches:
                    union(gi, gi + 1 + int(off))
            done = end
            self.q.put(('compare_progress', (done, n)))


class ScanWorker(_GroupingMixin, threading.Thread):

    def __init__(self, folder, recursive, threshold, out_queue):
        super().__init__(daemon=True)
        self.folder = folder
        self.recursive = recursive
        self.threshold = threshold
        self.q = out_queue
        self._cancel = False
        self._stop_early = False

    def cancel(self):
        self._cancel = True

    def stop_early(self):
        self._stop_early = True

    def run(self):
        try:
            files = self._collect_files()
            total = len(files)
            self.q.put(('status', f'{total}枚の画像を読み込み中...'))
            items = []
            completed = 0
            lock = threading.Lock()
            max_workers = min(8, max(2, (os.cpu_count() or 4)))
            with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:
                futures = {ex.submit(self._process_one, p): p for p in files}
                for fut in concurrent.futures.as_completed(futures):
                    if self._cancel:
                        ex.shutdown(wait=False, cancel_futures=True)
                        self.q.put(('cancelled', None))
                        return
                    result = fut.result()
                    if result is not None:
                        items.append(result)
                    with lock:
                        completed += 1
                        c = completed
                    if c % 5 == 0 or c == total:
                        self.q.put(('progress', (c, total)))
                    if self._stop_early:
                        ex.shutdown(wait=False, cancel_futures=True)
                        self.q.put(('status', f'{c}枚まで読み込んだところで打ち切りました。グループ化しています...'))
                        break

            if self._cancel:
                self.q.put(('cancelled', None))
                return
            self.q.put(('status', f'{len(items)}枚で類似画像をグループ化中...'))
            groups = self._group_by_similarity(items)
            if self._cancel:
                self.q.put(('cancelled', None))
                return
            self.q.put(('done', (groups, items)))
        except Exception as e:
            self.q.put(('error', str(e)))

    def _process_one(self, p):
        """1枚の画像を読み込み、pHash・サイズ・表示用サムネイル(縮小済みPIL Image)を
        まとめて作っておく。ここで縮小画像も作成しておくことで、後で結果一覧に
        表示する際に画像を再度デコードし直す必要がなくなり、体感速度が大きく改善する。"""
        try:
            im = load_oriented(p)
            h = _perceptual_hash(im)
            w, ht = im.size
            thumb = make_thumbnail(im, THUMB_SIZE)
            size_bytes = p.stat().st_size
            return (p, h, size_bytes, w, ht, thumb)
        except Exception:
            return None

    def _collect_files(self):
        files = []
        if self.recursive:
            for root, _dirs, names in os.walk(self.folder):
                for n in names:
                    if Path(n).suffix.lower() in SUPPORTED_EXTS:
                        files.append(Path(root) / n)
        else:
            for p in self.folder.iterdir():
                if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
                    files.append(p)
        return files


class RegroupWorker(_GroupingMixin, threading.Thread):
    """スキャン済みのitems(読み込み・ハッシュ計算まで終わったデータ)を使って、
    しきい値だけ変えてグループ化をやり直す。ファイルの再読み込みは行わないため、
    初回スキャンよりずっと短時間で終わる。"""

    def __init__(self, items, threshold, out_queue):
        super().__init__(daemon=True)
        self.items = items
        self.threshold = threshold
        self.q = out_queue
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def stop_early(self):
        self._cancel = True

    def run(self):
        try:
            self.q.put(('status', f'{len(self.items)}枚をしきい値{self.threshold}で再グループ化中...'))
            groups = self._group_by_similarity(self.items)
            if self._cancel:
                self.q.put(('cancelled', None))
                return
            self.q.put(('done', (groups, self.items)))
        except Exception as e:
            self.q.put(('error', str(e)))
