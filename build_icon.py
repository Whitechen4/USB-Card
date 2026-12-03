# -*- coding: utf-8 -*-
"""生成 icon.ico（多尺寸），给 exe 和安装包用。"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from usb_card import icon_image  # noqa: E402

if __name__ == "__main__":
    img = icon_image(256, (47, 111, 237, 255))
    out = os.path.join(HERE, "icon.ico")
    img.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                         (64, 64), (128, 128), (256, 256)])
    print("icon.ico ok -> %s" % out)
