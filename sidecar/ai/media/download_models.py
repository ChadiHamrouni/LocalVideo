"""Download the local speech models named in localreel.config.json: the Kokoro TTS files and the default STT model.
Run from sidecar/: `uv run python app.py download-models`."""

import urllib.request

from ..core.config import defaults, speech
from .speech import MODELS_DIR


def download() -> None:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    kokoro = speech()["tts"]["kokoro-onnx"]
    for name in kokoro["files"].values():
        dest = MODELS_DIR / name
        if dest.exists():
            print(f"ok   {name}")
            continue
        print(f"get  {name} ...", flush=True)
        urllib.request.urlretrieve(f"{kokoro['downloadUrl']}/{name}", dest)

    stt = defaults()["speech"]["stt"]
    quant = speech()["stt"][stt["provider"]].get("quantization")
    print(f"get  {stt['model']} ({quant or 'full precision'}) via onnx-asr ...", flush=True)
    import onnx_asr

    onnx_asr.load_model(stt["model"], quantization=quant if "parakeet" in stt["model"] else None)
    print("done")
