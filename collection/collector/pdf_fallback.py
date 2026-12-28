"""Conservative PDF fallback: match a known complete publisher figure to a higher-resolution PDF image.

Never treats an arbitrary embedded PDF image as a complete figure. Vector/composite
layouts without a confidently matching complete raster are skipped.
"""
import io,re
from pathlib import Path
import pymupdf
from PIL import Image,ImageOps
from .net import fetch
from .storage import DATA,ROOT

def dhash(im):
    p=list(ImageOps.grayscale(im).resize((9,8)).get_flattened_data())
    return sum((p[y*9+x]>p[y*9+x+1])<<(y*8+x) for y in range(8) for x in range(8))

def recover(paper,fig):
    native=fetch(fig['image_url'])
    with Image.open(native) as low:
        low.load();lw,lh=low.size;ref=dhash(low)
    pdf=next((a for a in paper['attachments'] if a['kind']=='article_pdf'),None)
    if pdf is None:raise ValueError('no_PDF_fallback_available')
    src=fetch(pdf['url'],DATA/'papers'/paper['id']/'attachments'/'article.pdf')
    with src.open('rb') as stream:head=stream.read(5)
    if head!=b'%PDF-':raise ValueError('fallback_not_PDF')
    pdf.update(status='downloaded',path=str(src.relative_to(ROOT)),bytes=src.stat().st_size)
    best=None
    with pymupdf.open(src) as doc:
        for page_number,page in enumerate(doc):
            for info in page.get_images(full=True):
                xref=info[0];w,h=info[2:4]
                if w<lw*1.2 or h<lh*1.2 or abs(w/h-lw/lh)/(lw/lh)>.04:continue
                image=doc.extract_image(xref)
                try:
                    with Image.open(io.BytesIO(image['image'])) as im:
                        distance=(dhash(im)^ref).bit_count()
                        if distance>5:continue
                        if best is None or w*h>best[0]:best=(w*h,image['image'],image['ext'],page_number+1,xref,distance)
                except Exception:continue
    if best is None:raise ValueError('no_reliable_higher_resolution_complete_figure_in_PDF')
    dest=DATA/'papers'/paper['id']/'derived'/(re.sub(r'[^a-zA-Z0-9_-]','_',fig['source_id'])+'.'+best[2])
    dest.parent.mkdir(exist_ok=True);dest.write_bytes(best[1])
    fig['original_lowres_path']=str(native.relative_to(ROOT))
    fig['pdf_recovery']={'source':str(src.relative_to(ROOT)),'page':best[3],'xref':best[4],'dhash_distance':best[5],
       'basis':'higher_resolution_native_PDF_image_matching_complete_publisher_figure','upscaled':False}
    return dest
