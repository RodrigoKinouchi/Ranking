"""Baixa fontes e gera fotos circulares 224x224 dos pilotos faltantes."""
from __future__ import annotations

import urllib.request
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / "tmp_imgs"
OUT = ROOT / "images"
MODEL = TMP / "face_detection_yunet_2023mar.onnx"

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}


def download(url: str, dest: Path) -> Path:
    if dest.exists() and dest.stat().st_size > 1000:
        return dest
    req = urllib.request.Request(url, headers=UA)
    data = urllib.request.urlopen(req, timeout=60).read()
    dest.write_bytes(data)
    print(f"dl {dest.name} {len(data)}")
    return dest


def load_bgr(path: Path) -> np.ndarray:
    im = cv2.imread(str(path))
    if im is not None:
        return im
    pil = Image.open(path).convert("RGB")
    return cv2.cvtColor(np.array(pil), cv2.COLOR_RGB2BGR)


def detect_faces(im: np.ndarray):
    h, w = im.shape[:2]
    det = cv2.FaceDetectorYN_create(str(MODEL), "", (w, h), 0.55, 0.3, 5000)
    det.setInputSize((w, h))
    _, faces = det.detect(im)
    if faces is None:
        return []
    return sorted(faces, key=lambda f: f[0] + f[2] / 2)


def crop_circle(
    im: np.ndarray,
    face,
    *,
    scale: float = 5.4,
    cy_bias: float = 0.4,
    cx_shift: float = 0.0,
    size: int = 224,
) -> Image.Image:
    h, w = im.shape[:2]
    x, y, fw, fh = map(float, face[:4])
    cx = x + fw / 2 + fw * cx_shift
    cy = y + fh / 2 + fh * cy_bias
    side = int(max(fw, fh) * scale)
    half = side / 2
    x0 = int(round(cx - half))
    y0 = int(round(cy - half))
    canvas = np.zeros((side, side, 3), dtype=np.uint8)
    sx0, sy0 = max(0, x0), max(0, y0)
    sx1, sy1 = min(w, x0 + side), min(h, y0 + side)
    dx0, dy0 = sx0 - x0, sy0 - y0
    patch = im[sy0:sy1, sx0:sx1]
    canvas[dy0 : dy0 + patch.shape[0], dx0 : dx0 + patch.shape[1]] = patch
    rgb = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB)
    pil = Image.fromarray(rgb).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((1, 1, size - 2, size - 2), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(pil, (0, 0), mask=mask)
    return out


def pick_face(faces, which: str):
    if not faces:
        raise RuntimeError("nenhum rosto")
    if which == "left":
        return faces[0]
    if which == "right":
        return faces[-1]
    if which == "largest":
        return max(faces, key=lambda f: f[2] * f[3])
    # middle by x
    return faces[len(faces) // 2]


def process(name: str, src: Path, which: str, **kwargs) -> Path:
    im = load_bgr(src)
    faces = detect_faces(im)
    print(name, "faces", len(faces), [(round(float(f[0])), round(float(f[2] * f[3]))) for f in faces])
    face = pick_face(faces, which)
    out = crop_circle(im, face, **kwargs)
    dest = OUT / f"{name}.png"
    out.save(dest)
    prev = Image.new("RGB", out.size, (10, 10, 10))
    prev.paste(out, (0, 0), out)
    prev.save(TMP / f"{name}_prev.jpg", quality=95)
    print("saved", dest, dest.stat().st_size)
    return dest


def main():
    # fontes
    sources = {
        "rafael": download(
            "https://racingonline.com.br/wp-content/uploads/2026/02/20260226_2048_863_CarRacing_RodrigoRuiz_00360-1-scaled.jpg",
            TMP / "rafael_src.jpg",
        ),
        "sette": download(
            "https://www.grandepremio.com/br/wp-content/uploads/2026/02/462376_1191920_gemini_generated_image_6mwafa6mwafa6mwa_web_.png",
            TMP / "sette2.png",
        ),
        "andre": download(
            "https://cdn-imgs.s3.sa-east-1.amazonaws.com/wp-content/uploads/2025/12/imagem_2025-12-16_154448698.png",
            TMP / "andre.png",
        ),
        "helio": download(
            "https://cdn-6.motorsport.com/images/amp/2GdwlKMY/s1000/mercado-livre-racing-thiago-ca.webp",
            TMP / "helio2.webp",
        ),
        "alfredinho": download(
            "https://cdn-4.motorsport.com/images/amp/YE9wq1LY/s1000/img-1087-jpeg.webp",
            TMP / "alfredinho.webp",
        ),
    }

    # Wikipedia Bartz
    import re

    req = urllib.request.Request(
        "https://en.wikipedia.org/wiki/Felipe_Barrichello_Bartz", headers=UA
    )
    html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
    thumbs = re.findall(r'src="(//upload\.wikimedia\.org/[^"]+)"', html)
    bartz_url = None
    for t in thumbs:
        if "Bartz" in t or "bartz" in t.lower() or "Felipe" in t:
            bartz_url = "https:" + t.replace("/thumb/", "/").split("/ bilibili")[0]
            # prefer full size from commons thumb path
            # //upload.../thumb/a/ab/File.jpg/220px-File.jpg -> //upload.../a/ab/File.jpg
            m = re.match(r"(//upload\.wikimedia\.org/wikipedia/commons)/thumb/(.+?)/\d+px-(.+)$", t)
            if m:
                bartz_url = "https:" + m.group(1) + "/" + m.group(2)
            else:
                bartz_url = "https:" + t
            break
    if not bartz_url and thumbs:
        t = thumbs[0]
        m = re.match(r"(//upload\.wikimedia\.org/wikipedia/commons)/thumb/(.+?)/\d+px-(.+)$", t)
        bartz_url = "https:" + (m.group(1) + "/" + m.group(2) if m else t)
    print("bartz_url", bartz_url)
    if bartz_url:
        sources["bartz"] = download(bartz_url, TMP / "bartz_src.jpg")

    # Orige — tentativa pressroom / motorsport
    orige_candidates = [
        "https://motorsport.uol.com.br/stockcar-br/news/stock-car-vicente-orige-sera-piloto-da-car-racing-na-temporada-2026/10785108/",
    ]
    # try common motorsport CDN patterns after fetching page
    try:
        req = urllib.request.Request(orige_candidates[0], headers=UA)
        page = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
        cdn = re.findall(r"https://cdn[^\"']+motorsport\.com/images/[^\"']+\.(?:jpg|webp|jpeg)", page)
        print("orige cdn hits", len(cdn))
        for u in cdn[:5]:
            print(" ", u)
        if cdn:
            # pick largest s1000 if available
            best = next((u for u in cdn if "/s1000/" in u or "/s1800/" in u), cdn[0])
            sources["orige"] = download(best.replace("/s2/", "/s1000/").replace("/s300/", "/s1000/"), TMP / "orige.webp")
    except Exception as e:
        print("orige fetch fail", e)

    jobs = [
        ("Rafael Reis", sources["rafael"], "left", {"scale": 5.4, "cy_bias": 0.4, "cx_shift": -0.8}),
        ("Sergio Sette Camara", sources["sette"], "largest", {"scale": 5.2, "cy_bias": 0.35}),
        ("Andre Moraes Jr", sources["andre"], "largest", {"scale": 5.0, "cy_bias": 0.35}),
        ("Helio Castroneves", sources["helio"], "middle", {"scale": 5.2, "cy_bias": 0.35}),
        ("Alfredinho Ibiapina", sources["alfredinho"], "largest", {"scale": 5.2, "cy_bias": 0.35}),
    ]
    if "bartz" in sources:
        jobs.append(("Felipe Bartz", sources["bartz"], "largest", {"scale": 5.2, "cy_bias": 0.35}))
    if "orige" in sources:
        jobs.append(("Vicente Orige", sources["orige"], "largest", {"scale": 5.2, "cy_bias": 0.35}))

    for name, src, which, kw in jobs:
        try:
            process(name, src, which, **kw)
        except Exception as e:
            print("FAIL", name, e)


if __name__ == "__main__":
    main()
