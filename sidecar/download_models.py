"""Download local speech models: Kokoro TTS files and the Parakeet STT model (int8)."""
import os
import urllib.request
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
MODELS = Path(__file__).parent / "models"
MODELS.mkdir(exist_ok=True)
BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"

for name in ["kokoro-v1.0.onnx", "voices-v1.0.bin"]:
    dest = MODELS / name
    if dest.exists():
        print(f"ok   {name}")
        continue
    print(f"get  {name} ...", flush=True)
    urllib.request.urlretrieve(f"{BASE}/{name}", dest)

print("get  parakeet-tdt-0.6b-v3 (int8) via onnx-asr ...", flush=True)
import onnx_asr  # noqa: E402

onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3", quantization="int8")
print("done")
