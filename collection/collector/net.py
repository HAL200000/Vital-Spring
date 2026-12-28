import hashlib, json, os, shutil, threading, time
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
import requests
from .storage import CONFIG, DATA, ROOT, connect, now, uid

_lock=threading.Lock(); _next={}; _local=threading.local()

def begin_paper():
    _local.paper_deadline=time.monotonic()+CONFIG.get('paper_timeout_seconds',900)

def check_deadline():
    if time.monotonic()>getattr(_local,'paper_deadline',float('inf')):
        raise TimeoutError('single_paper_timeout')

def session():
    if not hasattr(_local,'session'):
        _local.session=requests.Session()
        _local.session.headers['User-Agent']='BioFigureResearchCollector/1.0 (academic local research; rate limited)'
    return _local.session

def throttle(url):
    host=urlsplit(url).netloc
    interval=CONFIG['request_interval_seconds']
    if host=='pmc-oa-opendata.s3.amazonaws.com':interval=CONFIG.get('pmc_cloud_request_interval_seconds',interval)
    if 'eutils' in host: interval=max(0.4,interval)
    with _lock:
        wait=max(0,_next.get(host,0)-time.monotonic())
        _next[host]=time.monotonic()+wait+interval
    if wait: time.sleep(wait)

def https_url(url):
    return url.replace('s3://pmc-oa-opendata/','https://pmc-oa-opendata.s3.amazonaws.com/')

def fetch(url, path=None, max_mb=None):
    check_deadline()
    url=https_url(url)
    if urlsplit(url).scheme not in ['http','https']: raise ValueError('unsupported URL scheme')
    with connect() as c:
        row=c.execute('SELECT * FROM downloads WHERE url=?',(url,)).fetchone()
    if row:
        cached=ROOT/row['path']
        if cached.exists() and cached.stat().st_size==row['bytes']:
            return cached
    ext=Path(urlsplit(url).path).suffix
    if len(ext)>8 or not ext: ext='.bin'
    dest=Path(path) if path else DATA/'cache'/(uid(url)+ext)
    dest.parent.mkdir(parents=True,exist_ok=True)
    maximum=(max_mb or CONFIG['max_file_mb'])*1024*1024
    last=None
    for attempt in range(CONFIG['retries']):
        check_deadline()
        if shutil.disk_usage(ROOT).free<CONFIG['min_free_disk_gb']*1024**3:
            raise RuntimeError('minimum_free_disk_reached')
        temp=dest.with_suffix(dest.suffix+f'.{threading.get_ident()}.part')
        try:
            throttle(url)
            with session().get(url,timeout=(12,CONFIG['timeout_seconds']),stream=True) as r:
                if r.status_code in [401,403,404,410]:
                    raise ValueError(f'HTTP {r.status_code}: {url}')
                r.raise_for_status()
                length=int(r.headers.get('Content-Length') or 0)
                if length>maximum: raise ValueError(f'file_exceeds_limit:{length}')
                digest=hashlib.sha256(); md5=hashlib.md5(); total=0; transfer_start=time.monotonic()
                with temp.open('wb') as f:
                    for chunk in r.iter_content(16*1024):
                        check_deadline()
                        if time.monotonic()-transfer_start>180:raise TimeoutError('single_file_transfer_timeout')
                        total+=len(chunk)
                        if total>maximum: raise ValueError('file_exceeds_limit_stream')
                        digest.update(chunk);md5.update(chunk);f.write(chunk)
                expected=parse_qs(urlsplit(url).query).get('md5',[None])[0]
                if expected and expected!=md5.hexdigest(): raise ValueError('MD5_mismatch')
                if not total: raise ValueError('empty_response')
                os.replace(temp,dest)
                with connect() as c:
                    c.execute('INSERT OR REPLACE INTO downloads VALUES(?,?,?,?,?,?)',
                              (url,str(dest.relative_to(ROOT)),total,digest.hexdigest(),r.headers.get('Content-Type',''),now()))
            return dest
        except ValueError: raise
        except Exception as e:
            last=e
            if attempt+1<CONFIG['retries']: time.sleep(2**attempt)
        finally:
            if temp.exists(): temp.unlink()
    raise RuntimeError(f'{type(last).__name__}: {str(last)[:350]}')

def get_json(url): return json.loads(fetch(url).read_text('utf-8'))
