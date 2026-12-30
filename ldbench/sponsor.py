"""在本机识别片头赞助字幕，不保存截图和识别出的赞助商名称。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html import unescape
from unicodedata import normalize

from PIL import Image, ImageChops

PREFIX = "本片由"
SUFFIX = "赞助播出"
MIN_CONFIDENCE = 0.65
MIN_YELLOW_PIXELS = 12
MIN_YELLOW_RATIO = 0.025


class RecognitionError(RuntimeError):
    """OCR 未能给出可用结果，不能视作通过。"""


@dataclass(frozen=True)
class TextBox:
    text: str
    left: int
    top: int
    right: int
    bottom: int

    @property
    def height(self):
        return self.bottom - self.top

    def boundary(self, index):
        # 中文锚点接近等宽。只有合在一个文字框内时才需要估计字符边界。
        return round(self.left + (self.right - self.left) * index / len(self.text))


def yellow_mask(frame: Image.Image) -> Image.Image:
    # Pillow 的 H 范围为 0..255。容纳压缩及抗锯齿造成的金黄色偏移。
    h, s, v = frame.convert("HSV").split()
    hue = h.point(lambda x: 255 if 28 <= x <= 52 else 0)
    saturated = s.point(lambda x: 255 if x >= 105 else 0)
    bright = v.point(lambda x: 255 if x >= 145 else 0)
    return ImageChops.multiply(hue, ImageChops.multiply(saturated, bright))


def text_rows(output):
    if output.boxes is None or output.txts is None or output.scores is None:
        return []
    rows: list[list[TextBox]] = []
    boxes = []
    for points, text, score in zip(output.boxes, output.txts, output.scores, strict=True):
        if score < MIN_CONFIDENCE:
            continue
        text = normalize("NFKC", unescape(text)).replace("贊", "赞")
        text = re.sub(r"[\s\u200b\ufeff]+", "", text)
        xs, ys = zip(*points)
        box = TextBox(text, round(min(xs)), round(min(ys)), round(max(xs)), round(max(ys)))
        if text and box.height > 0 and box.right > box.left:
            boxes.append(box)
    # OCR 可能把两侧的白字和中间的黄字识别为三个独立文字框。
    for box in sorted(boxes, key=lambda b: b.left):
        for row in rows:
            anchor = row[0]
            overlap = min(anchor.bottom, box.bottom) - max(anchor.top, box.top)
            if overlap >= 0.55 * min(anchor.height, box.height):
                row.append(box)
                break
        else:
            rows.append([box])
    return rows


def contains_sponsor(mask: Image.Image, output) -> bool:
    for row in text_rows(output):
        chars = [(box, i) for box in row for i in range(len(box.text))]
        text = "".join(box.text for box in row)
        for match in re.finditer(PREFIX + r"(.{0,48}?)" + SUFFIX, text):
            # 即便商标本身漏识别，也能根据两侧固定文字间的真实空隙定位。
            before, i = chars[match.start(1) - 1]
            after, j = chars[match.end(1)]
            left, right = before.boundary(i + 1), after.boundary(j)
            top, bottom = min(before.top, after.top), max(before.bottom, after.bottom)
            if right - left < max(3, (bottom - top) * 0.3):
                continue
            middle = mask.crop((left, top, right, bottom))
            yellow = middle.histogram()[255]
            if yellow < max(MIN_YELLOW_PIXELS, middle.width * middle.height * MIN_YELLOW_RATIO):
                continue
            # 排除零星黄点、两端的黄色图标和整块黄色底板。
            columns, _ = middle.getprojection()
            if sum(columns) >= middle.width * 0.25 and yellow < middle.width * middle.height * 0.85:
                return True
    return False


class SponsorDetector:
    """每个模拟器会话复用一个识别器，无黄色的帧直接跳过。"""

    def __init__(self):
        self.engine = None

    def detect(self, frame: Image.Image) -> bool:
        mask = yellow_mask(frame)
        if mask.histogram()[255] < MIN_YELLOW_PIXELS:
            return False
        try:
            if self.engine is None:
                from rapidocr import RapidOCR

                self.engine = RapidOCR()
            output = self.engine(frame, use_cls=False)
            return contains_sponsor(mask, output)
        except Exception as exc:
            # 推理引擎和运行库可能抛出不同类型的异常，避免把路径或图像信息写入日志。
            raise RecognitionError(f"本地 OCR 异常（{type(exc).__name__}）") from exc
