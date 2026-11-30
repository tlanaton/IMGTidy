"""Offline comparison of actual built-in model embeddings before/after dependency upgrades."""
import argparse
import json
import os
from pathlib import Path
import sys


def compare(a, b):
    import numpy as np
    if a['fingerprint'] != b['fingerprint'] or a['device'] != b['device'] or a['precision'] != b['precision']:
        raise ValueError('Model, device or precision differs; comparison invalid')
    results = {}
    for key in ('images', 'texts'):
        x, y = np.asarray(a[key]), np.asarray(b[key])
        if x.shape != y.shape or x.ndim != 2 or not x.size or not np.isfinite(x).all() or not np.isfinite(y).all():
            raise ValueError(f'{key}: invalid or changed shape')
        if not np.allclose(np.linalg.norm(x, axis=1), 1, atol=.001) or not np.allclose(np.linalg.norm(y, axis=1), 1, atol=.001):
            raise ValueError(f'{key}: invalid vector norms')
        results[key] = float(np.min(np.sum(x*y, axis=1)/(np.linalg.norm(x, axis=1)*np.linalg.norm(y, axis=1))))
    return results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='action', required=True)
    c = sub.add_parser('capture'); c.add_argument('--root', type=Path, required=True); c.add_argument('--output', type=Path, required=True)
    c.add_argument('--model', choices=['siglip2','openclip'], default='siglip2'); c.add_argument('--precision', choices=['fp32','fp16'], default='fp32')
    d = sub.add_parser('compare'); d.add_argument('baseline', type=Path); d.add_argument('candidate', type=Path)
    args = p.parse_args()
    if args.action == 'compare':
        results = compare(json.loads(args.baseline.read_text()), json.loads(args.candidate.read_text()))
        print(json.dumps(results, indent=2)); return 0 if min(results.values()) >= .9999 else 1
    cache = args.root.resolve() / 'models'
    if not cache.is_dir(): p.error('Existing private models folder required')
    os.environ.update(HF_HOME=str(cache), TORCH_HOME=str(cache/'torch'), HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'backend'))
    import numpy as np
    from PIL import Image, ImageDraw
    from importlib.metadata import version
    from imgtidy.config import DEFAULTS
    from imgtidy.models import load_embedder, _test_image
    images = [_test_image(), Image.new('RGB',(180,320),'navy'), Image.new('RGB',(320,180),'white')]
    ImageDraw.Draw(images[1]).ellipse((10,20,150,170),fill='orange')
    ImageDraw.Draw(images[2]).rectangle((50,30,250,150),fill='green')
    model = load_embedder(args.model, DEFAULTS['models'][args.model], args.precision)
    try:
        result = dict(fingerprint=model.fingerprint,device=model.device,precision=model.precision,
                      versions={k:version(k) for k in ('transformers','torch','torchvision','open-clip-torch','huggingface-hub','pillow')},
                      images=model.encode_images(images).tolist(),texts=model.encode_texts(['a blue sky','an orange circle','a green rectangle']).tolist())
        compare(result,result)
        with args.output.open('x', encoding='utf8') as f: json.dump(result,f)
        print('Saved',args.output)
    finally:
        model.unload()
        for img in images: img.close()
    return 0

if __name__ == '__main__': sys.exit(main())
