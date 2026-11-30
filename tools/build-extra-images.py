#!/usr/bin/env python3
"""Фото для категорий FN, RA и пожарных установок -> assets/img/products/espa/*.jpg.

FN, FNS, FNF — вырезки из общего фото серий в каталоге (espa-promgamma-fn-fns-fnf.pdf, стр. 5).
RA1-F — фото со стр. 1 каталога RA; RA1-S, RA2-S, RA2-F — рисунки со стр. 13–14 (фото в каталоге нет).
Пожарные установки — официальные фото FE, FD, FED с espa.com/es; впечатанные подписи закрашиваются.

Нужны Pillow и poppler (pdfimages, pdftoppm). Запуск:  python3 tools/build-extra-images.py
"""
import os
import subprocess
import tempfile
import urllib.request

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, "assets", "docs")
OUT = os.path.join(ROOT, "assets", "img", "products", "espa")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
FIRE = {  # официальные фото ESPA (h=600) и прямоугольники с подписями FE/FD/FED
    "fe": ("https://www.espa.com/thumb/images/5630/eyJoIjo2MDAsInVwIjowLCJxIjo5MH0/fe.jpg?s=a9548c61a100f96ef3aa08596898cbb39058f79a344c39f79a4c4b64ccf20503", (248, 528, 298, 570)),
    "fd": ("https://www.espa.com/thumb/images/5629/eyJoIjo2MDAsInVwIjowLCJxIjo5MH0/fd.jpg?s=3163c00b5e2c62a597af1dd50c49dd279a8b94a31c881b90419145b8810c7a69", (30, 158, 74, 197)),
    "fed": ("https://www.espa.com/thumb/images/5631/eyJoIjo2MDAsInVwIjowLCJxIjo5MH0/fed.jpg?s=c6f302698caca4bf57b3103156d6c79b89da5009993a8af5d7bcc337ff44fd0d", (26, 180, 84, 220)),
}
FN_CROPS = {"fnf": (20, 25, 480, 305), "fns": (480, 125, 946, 372), "fn4": (100, 330, 432, 612), "fn": (478, 388, 802, 642)}
RA_DRAWINGS = {"ra1-s": (13, (170, 530, 432, 892)), "ra2-s": (13, (788, 588, 1242, 922)), "ra2-f": (14, (818, 318, 1202, 624))}


def pad(im, margin=0.06):
    """Белые поля вокруг объекта, чтобы карточка не обрезала края."""
    w, h = im.size
    m = int(max(w, h) * margin)
    out = Image.new("RGB", (w + 2 * m, h + 2 * m), "white")
    out.paste(im, (m, m))
    return out


def save(im, name):
    pad(im.convert("RGB")).save(os.path.join(OUT, name + ".jpg"), "JPEG", quality=88)
    print(name, im.size)


def main():
    os.makedirs(OUT, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["pdfimages", "-png", "-f", "5", "-l", "5", os.path.join(DOCS, "espa-promgamma-fn-fns-fnf.pdf"),
                        os.path.join(tmp, "fn")], check=True)
        big = max((f for f in os.listdir(tmp) if f.startswith("fn")), key=lambda f: os.path.getsize(os.path.join(tmp, f)))
        photo = Image.open(os.path.join(tmp, big)).convert("RGB")
        for name, box in FN_CROPS.items():
            save(photo.crop(box), name)

        subprocess.run(["pdfimages", "-png", "-f", "1", "-l", "1", os.path.join(DOCS, "espa-ra.pdf"), os.path.join(tmp, "ra")], check=True)
        ra = max((f for f in os.listdir(tmp) if f.startswith("ra")), key=lambda f: os.path.getsize(os.path.join(tmp, f)))
        save(Image.open(os.path.join(tmp, ra)), "ra1-f")
        for page in (13, 14):
            subprocess.run(["pdftoppm", "-f", str(page), "-l", str(page), "-r", "200", "-png",
                            os.path.join(DOCS, "espa-ra.pdf"), os.path.join(tmp, f"d{page}")], check=True)
        for name, (page, box) in RA_DRAWINGS.items():
            src = next(f for f in os.listdir(tmp) if f.startswith(f"d{page}"))
            save(Image.open(os.path.join(tmp, src)).crop(box), name)

    for name, (url, label) in FIRE.items():
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=40) as r:
            im = Image.open(__import__("io").BytesIO(r.read())).convert("RGB")
        ImageDraw.Draw(im).rectangle(label, fill="white")
        save(im, "fire-" + name)


if __name__ == "__main__":
    main()
