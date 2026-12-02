"""Optional generic person-box measurements from existing cached previews.
No identity, age, clothing, face or occlusion inference. Missing detections are neutral.
"""
import math

MODEL = 'ssdlite320-coco-a79551df-preview-v1'
_model = None


def measure(output, width, height):
    best = None
    for box, score, label in zip(output['boxes'], output['scores'], output['labels']):
        score = float(score)
        if int(label) != 1 or not math.isfinite(score) or score < .45:
            continue
        x1,y1,x2,y2 = map(float, box)
        if not all(map(math.isfinite, (x1,y1,x2,y2))): continue
        x1,x2 = sorted((max(0,min(width,x1)),max(0,min(width,x2))))
        y1,y2 = sorted((max(0,min(height,y1)),max(0,min(height,y2))))
        area = (x2-x1)*(y2-y1)/(width*height)
        if not area: continue
        candidate = (score,area)
        if best is None or score*math.sqrt(area)>best[0]*math.sqrt(best[1]):best=candidate
    return best or (0.,0.)


def adjustment(confidence, area, framing):
    if confidence < .45:return 0.
    target = {'any':.04,'prominent':.20,'close':.45}.get(framing,.20)
    return .18 * confidence * max(-1.,min(1.,math.log2(max(area,.0001)/target)/3))


def detect(images):
    global _model
    import torch
    from torchvision.models.detection import ssdlite320_mobilenet_v3_large, SSDLite320_MobileNet_V3_Large_Weights
    weights = SSDLite320_MobileNet_V3_Large_Weights.COCO_V1
    if _model is None:
        model=ssdlite320_mobilenet_v3_large(weights=None,weights_backbone=None)
        # Check the official checkpoint name/hash prefix even for cached files.
        from pathlib import Path
        import hashlib
        url='https://download.pytorch.org/models/ssdlite320_mobilenet_v3_large_coco-a79551df.pth'
        if weights.url != url:raise RuntimeError('Unexpected Torchvision detector weight URL')
        path=Path(torch.hub.get_dir())/'checkpoints'/url.rsplit('/',1)[1]
        if not path.is_file():
            path.parent.mkdir(parents=True,exist_ok=True)
            torch.hub.download_url_to_file(url,str(path),hash_prefix='a79551df',progress=True)
        with path.open('rb') as f:
            digest=hashlib.file_digest(f,'sha256').hexdigest()
        if not digest.startswith('a79551df'):raise RuntimeError('Detector checkpoint failed hash-prefix verification. Remove the corrupt checkpoint and retry.')
        model.load_state_dict(torch.load(path,map_location='cpu',weights_only=True))
        _model=model.eval()
    device='cuda' if torch.cuda.is_available() else 'cpu'
    transform=weights.transforms()
    result=[]
    try:
        _model.to(device)
        with torch.inference_mode():
            for start in range(0,len(images),8):
                chunk=images[start:start+8]
                outputs=_model([transform(im).to(device) for im in chunk])
                result.extend(measure({k:v.cpu().tolist() for k,v in out.items()},*im.size) for im,out in zip(chunk,outputs))
    finally:
        _model.cpu()
    return result,device
