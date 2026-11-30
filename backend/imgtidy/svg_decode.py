"""Optional restricted rasterisation of simple SVG artwork."""
import io
import math
import re
from PIL import Image

NS = 'http://www.w3.org/2000/svg'
TAGS = {'{'+NS+'}'+t for t in 'svg g path rect circle ellipse line polyline polygon title desc'.split()}
ATTRS = set('width height viewBox preserveAspectRatio x y x1 y1 x2 y2 cx cy r rx ry d points transform fill fill-opacity fill-rule stroke stroke-width stroke-opacity stroke-linecap stroke-linejoin stroke-miterlimit stroke-dasharray stroke-dashoffset opacity'.split())


def rasterize(path):
    try:
        from defusedxml import ElementTree as ET
    except (ImportError, OSError) as exc:
        raise RuntimeError('SVG requires optional resvg_py and defusedxml. Install SVG support in Settings.') from exc
    with open(path, 'rb') as f:
        data = f.read(1024*1024+1)
    if len(data)>1024*1024:
        raise ValueError('SVG exceeds the 1 MiB decoder limit.')
    root=ET.fromstring(data, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    if root.tag != '{'+NS+'}svg':
        raise ValueError('Expected an SVG root element.')
    stack=[(root,0)]; count=0
    while stack:
        node,depth=stack.pop(); count+=1
        if depth>32 or count>5000 or node.tag not in TAGS:
            raise ValueError('Unsupported SVG element or complexity.')
        if node is not root and node.tag=='{'+NS+'}svg':
            raise ValueError('Nested SVG is not supported.')
        for key,value in node.attrib.items():
            if key not in ATTRS or re.search(r'url\s*\(|[\\@]', value, re.I):
                raise ValueError('Unsupported SVG attribute or resource reference.')
        stack.extend((child,depth+1) for child in node)
    def length(v):
        if v is None: return None
        if not re.fullmatch(r'\d+(?:\.\d+)?(?:px)?',v.strip()): return None
        return float(v.strip().removesuffix('px'))
    w,h=length(root.get('width')),length(root.get('height'))
    if w is None or h is None:
        try: _,_,w,h=map(float,re.split(r'[\s,]+',root.get('viewBox','').strip()))
        except ValueError: raise ValueError('SVG needs pixel dimensions or a viewBox.')
    if not all(math.isfinite(v) and 0<v<=1e6 for v in (w,h)):
        raise ValueError('Invalid SVG dimensions.')
    scale=min(1,2048/max(w,h))
    try:
        from resvg_py import svg_to_bytes
    except (ImportError, OSError) as exc:
        raise RuntimeError("SVG requires optional resvg_py. Install SVG support in Settings.") from exc
    # The allowlist above excludes all resource-bearing elements and attributes.
    png=svg_to_bytes(svg_string=ET.tostring(root, encoding='unicode'), width=max(1,round(w*scale)), height=max(1,round(h*scale)))
    with Image.open(io.BytesIO(png)) as decoded:
        result=decoded.convert('RGBA')
    result.format='SVG'
    return result
