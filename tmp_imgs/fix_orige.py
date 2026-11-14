import re
import urllib.request
from pathlib import Path

from fetch_and_crop import crop_circle, detect_faces, load_bgr, pick_face, process

UA = {"User-Agent": "Mozilla/5.0"}
pages = [
    "https://motorsport.uol.com.br/stockcar-br/news/stock-car-pilotos-da-scuderia-bandeiras-estreiam-com-mitsubishi-motors/10718574/",
    "https://motorsport.uol.com.br/stockcar-br/news/giassi-estreia-na-stock-car-ao-lado-de-orige-em-brasilia/10856989/",
    "https://rf1.pressroom.com.br/4626491f57/stock-car-vicente-orige-e-motorfix-apresentam-novo-layout-do-carro-444-para-a-estreia-na-equipe-car-racing.html",
]

for page in pages:
    try:
        html = urllib.request.urlopen(urllib.request.Request(page, headers=UA), timeout=30).read().decode(
            "utf-8", "ignore"
        )
    except Exception as e:
        print("page fail", page, e)
        continue
    og = re.search(r'property="og:image" content="([^"]+)"', html)
    urls = re.findall(
        r"https://cdn-\d+\.motorsport\.com/images/amp/[A-Za-z0-9]+/s1000/[^\s\"<>]+\.(?:jpg|webp|jpeg)",
        html,
    )
    print("\nPAGE", page.split("/")[-2] if False else page[:60])
    print(" og", og.group(1) if og else None)
    print(" s1000", len(set(urls)))
    candidates = []
    if og:
        candidates.append(og.group(1))
    candidates.extend(list(dict.fromkeys(urls))[:3])
    for i, u in enumerate(candidates):
        try:
            data = urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=45).read()
            dest = Path(f"tmp_imgs/orige_try{i}.bin")
            dest.write_bytes(data)
            print("  got", len(data), u[:90])
            im = load_bgr(dest)
            faces = detect_faces(im)
            print("  faces", len(faces), im.shape)
            if faces:
                process("Vicente Orige", dest, "largest", scale=5.0, cy_bias=0.35)
                raise SystemExit(0)
        except SystemExit:
            raise
        except Exception as e:
            print("  fail", e)

print("NO FACE FOUND")
