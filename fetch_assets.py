"""Fetch upstream model files and demo clip into ignored local paths."""
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

model = "chuanqi305/MobileNet-SSD/master/"
files = [
    (".models/deploy.prototxt", model + "deploy.prototxt",
     "2d180f723b3109e21f8287f6b3c691390d07b60eed998327cd3259ffa0e50608"),
    (".models/mobilenet_iter_73000.caffemodel", model + "mobilenet_iter_73000.caffemodel",
     "52eed8be80522c152a17fb56740de705b79881bde1a167e0e747310523685fc7"),
    ("public/demo.mp4", "OlafenwaMoses/ImageAI/master/data-videos/traffic.mp4",
     "185f562ed82a874f72cb361dde93254b64027a0656b304f0cad7c9b4c7fcbae6"),
]
for name, remote, digest in files:
    path = Path(name)
    if path.exists():
        content = path.read_bytes()
    else:
        with urlopen("https://raw.githubusercontent.com/" + remote, timeout=90) as response:
            content = response.read()
    if sha256(content).hexdigest() != digest:
        raise SystemExit(f"Unexpected checksum for {name}. Check upstream revision.")
    if not path.exists():
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(content)
    print("Verified", name)
