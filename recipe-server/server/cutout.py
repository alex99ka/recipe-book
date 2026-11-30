"""Cut the subject out of a photo with IS-Net (the general model rembg uses),
run on the CPU through onnxruntime. The model is baked into the image
(Dockerfile) and loaded per call, so its memory is held only while it runs."""
import threading

import numpy as np
from PIL import Image

MODEL = "/models/isnet-general-use.onnx"
_one_at_a_time = threading.Lock()    # ~0.5-1 GB while it runs, on a 4 GB Pi


def subject_mask(img: Image.Image) -> Image.Image:
    """An L mask the size of `img`: 255 the subject, 0 the background."""
    import onnxruntime as ort
    x = np.asarray(img.convert("RGB").resize((1024, 1024), Image.LANCZOS), dtype=np.float32)
    x = x / max(float(x.max()), 1.0) - np.array([0.485, 0.456, 0.406], dtype=np.float32)
    x = x.transpose(2, 0, 1)[None]
    with _one_at_a_time:
        sess = ort.InferenceSession(MODEL, providers=["CPUExecutionProvider"])
        pred = sess.run(None, {sess.get_inputs()[0].name: x})[0][0, 0]
    pred = (pred - pred.min()) / max(float(pred.max() - pred.min()), 1e-6)
    return Image.fromarray((pred * 255).astype(np.uint8)).resize(img.size, Image.LANCZOS)
