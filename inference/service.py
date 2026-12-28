"""Vital Spring — offline single-image service for Qwen3-VL + M6."""
import asyncio
import base64
import hashlib
import hmac
import io
import json
import os
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from PIL import Image

ROOT = Path(__file__).resolve().parent
NAME = 'Vital_Spring_8B_2026_12_21'
CFG = json.loads((ROOT / 'verified.json').read_bytes())
SYSTEM = (ROOT / 'system.txt').read_text(encoding='utf-8')
MODEL = os.environ.get('VS_MODEL', str(ROOT/'model'))
ADAPTER = os.environ.get('VS_ADAPTER', str(ROOT/'adapter'))
LIMIT = int(os.getenv('VS_CONTEXT', '16384'))
ENGINE = dict(CFG['engine'], max_model_len=LIMIT,
              max_num_seqs=int(os.getenv('VS_SEQS','4')),
              gpu_memory_utilization=float(os.getenv('VS_MEMORY','0.80')))
AUTH = os.getenv('VS_API_KEY','')
BOUND = 28 * 1024**2

@asynccontextmanager
async def lifespan(app):
    from transformers import AutoProcessor
    from vllm import AsyncEngineArgs, AsyncLLMEngine
    from vllm.lora.request import LoRARequest
    for k,d in CFG['adapter'].items():
        with (Path(ADAPTER)/k).open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=d:
                raise RuntimeError('Incorrect M6 adapter')
    app.state.processor = AutoProcessor.from_pretrained(MODEL,local_files_only=True)
    app.state.lora = LoRARequest('vital_spring_round2',1,ADAPTER)
    app.state.prepare = asyncio.Lock()
    app.state.engine = AsyncLLMEngine.from_engine_args(AsyncEngineArgs(model=MODEL,**ENGINE))
    try:
        yield
    finally:
        app.state.engine.shutdown()

app = FastAPI(title=NAME,lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)

def verify(request):
    if AUTH and not hmac.compare_digest(request.headers.get('authorization','').encode(),('Bearer '+AUTH).encode()):
        raise HTTPException(401,'Bearer token required')

@app.get('/health')
async def health():
    await app.state.engine.check_health()
    return {'status':'ready','model':NAME,'checkpoint':669,'max_context':LIMIT}

@app.get('/v1/models')
async def models(request:Request):
    verify(request)
    return {'object':'list','data':[{'id':NAME,'object':'model','owned_by':'vital-spring','created':1797811200}]}

def parse(d,chat):
    if not isinstance(d,dict):
        raise ValueError('JSON object required')
    d=dict(d)
    if chat:
        if d.get('model',NAME)!=NAME:
            raise HTTPException(404,'Unknown model')
        messages=d.get('messages')
        if not isinstance(messages,list) or len(messages)!=1 or not isinstance(messages[0],dict) or messages[0].get('role')!='user':
            raise ValueError('Use one user message. The server supplies the system prompt.')
        parts=messages[0].get('content')
        if not isinstance(parts,list) or not all(isinstance(p,dict) and p.get('type') in ['text','image_url'] for p in parts):
            raise ValueError('Expected text and image_url content parts')
        images=[p.get('image_url') for p in parts if p['type']=='image_url']
        if len(images)!=1 or not isinstance(images[0],dict):
            raise ValueError('One base64 data URL required')
        d['image']=images[0].get('url')
        d['question']='\n'.join(p.get('text','') for p in parts if p['type']=='text')
    if not isinstance(d.get('image'),str) or not isinstance(d.get('question'),str) or not d['question'].strip():
        raise ValueError('Provide one image and a question')
    for k in ('question','caption','abstract','context'):
        v=d.get(k,'')
        if not isinstance(v,str) or len(v)>100000 or '<|' in v or '<image>' in v:
            raise ValueError('Invalid '+k)
    cap=d.get('max_tokens',4096)
    if type(cap)!=int or not 1<=cap<=4096:raise ValueError('max_tokens must be 1..4096')
    if type(d.get('stream',False))!=bool or (not chat and d.get('stream')):
        raise ValueError('Use /v1/chat/completions for streaming')
    return d

def prepare(d):
    from qwen_vl_utils import fetch_image
    encoded=d['image']
    if encoded.startswith('data:'):
        head,encoded=encoded.split(',',1)
        if not head.startswith('data:image/') or not head.endswith(';base64'):raise ValueError('Invalid image data URL')
    raw=base64.b64decode(encoded,validate=True)
    with Image.open(io.BytesIO(raw),formats=['JPEG','PNG','WEBP']) as im:
        if im.width*im.height>40000000:raise ValueError('Image exceeds 40 MP')
        image=fetch_image({'image':im.convert('RGB'),'min_pixels':65536,'max_pixels':2097152},image_patch_size=16)
    text='<|vision_start|><|image_pad|><|vision_end|>\n【图注】\n'+d.get('caption','')+'\n\n【论文摘要】\n'+d.get('abstract','')+'\n\n【相关正文】\n'+d.get('context','')+'\n\n【用户问题】\n'+d['question']
    proc=app.state.processor
    prompt=proc.tokenizer.apply_chat_template([dict(role='system',content=SYSTEM),dict(role='user',content=text)],tokenize=False,add_generation_prompt=True)
    ids=proc(text=[prompt],images=[image],do_resize=False,return_tensors='pt').input_ids[0].tolist()
    if len(ids)>=LIMIT:raise ValueError('Input exceeds model context')
    return {'prompt':prompt,'multi_modal_data':{'image':image}},ids

async def run(request,chat):
    verify(request)
    try:
        body=bytearray()
        async for piece in request.stream():
            body.extend(piece)
            if len(body)>BOUND:raise HTTPException(413,'Request exceeds 28 MiB')
        d=parse(json.loads(body),chat)
        async with app.state.prepare:
            prompt,ids=await asyncio.to_thread(prepare,d)
    except (ValueError,OSError,TypeError,Image.DecompressionBombError) as e:
        raise HTTPException(400,str(e)[:180]) from None
    from vllm import SamplingParams
    from vllm.sampling_params import RequestOutputKind
    rid='chatcmpl-'+uuid.uuid4().hex
    params=dict(CFG['sampling'],max_tokens=min(d.get('max_tokens',4096),LIMIT-len(ids)),stop_token_ids=CFG['stop'])
    streaming=d.get('stream',False)
    params['output_kind']=RequestOutputKind.DELTA if streaming else RequestOutputKind.FINAL_ONLY
    outputs=app.state.engine.generate(prompt,SamplingParams(**params),rid,lora_request=app.state.lora)
    base=dict(id=rid,created=int(time.time()),model=NAME)
    if streaming:
        async def chunks():
            first=True
            async for out in outputs:
                choice=out.outputs[0]
                delta={'content':choice.text}
                if first:delta['role']='assistant'
                first=False
                data=dict(**base,object='chat.completion.chunk',choices=[dict(index=0,delta=delta,finish_reason=choice.finish_reason)])
                yield 'data: '+json.dumps(data,ensure_ascii=False)+'\n\n'
            yield 'data: [DONE]\n\n'
        return StreamingResponse(chunks(),media_type='text/event-stream')
    async for out in outputs:
        item=out.outputs[0]
        if list(out.prompt_token_ids)!=ids:raise HTTPException(500,'Input encoding mismatch')
        if not item.text.strip():raise HTTPException(502,'No generated text')
        n=len(ids);m=len(item.token_ids)
        if chat:
            return dict(**base,object='chat.completion',choices=[dict(index=0,message=dict(role='assistant',content=item.text),finish_reason=item.finish_reason)],usage=dict(prompt_tokens=n,completion_tokens=m,total_tokens=n+m))
        return dict(model=NAME,answer=item.text,finish_reason=item.finish_reason,usage=dict(input_tokens=n,output_tokens=m,total_tokens=n+m))
    raise HTTPException(503,'Model unavailable')

@app.post('/v1/interpret')
async def interpret(request:Request):
    return await run(request,False)

@app.post('/v1/chat/completions')
async def chat(request:Request):
    return await run(request,True)

if __name__=='__main__':
    import uvicorn
    uvicorn.run(app,host=os.getenv('VS_BIND','127.0.0.1'),port=int(os.getenv('VS_PORT','18210')),access_log=False,limit_concurrency=20)
