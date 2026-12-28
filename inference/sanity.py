"""Offline test client. Python 3 standard library only."""
import os,base64,json,sys,urllib.request,urllib.error
from pathlib import Path
client=urllib.request.build_opener(urllib.request.ProxyHandler({}))
url=os.environ.get('VS_URL','http://127.0.0.1:18210')
name='Vital_Spring_8B_2026_12_21'
def call(route,payload=None):
    key=os.environ.get('VS_API_KEY','')
    headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'}
    data=None if payload is None else json.dumps(payload).encode()
    return client.open(urllib.request.Request(url+route,data=data,headers=headers),timeout=280)
def main():
    print(json.load(call('/health')),flush=True)
    assert json.load(call('/v1/models'))['data'][0]['id']==name
    example=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).with_name('example.png')
    image=base64.b64encode(example.read_bytes()).decode()
    if len(sys.argv)>2:
        payload=json.loads(Path(sys.argv[2]).read_bytes())
        target=payload.pop('expected_tokens')
        a=json.load(call('/v1/interpret',dict(payload,image=image)))
        assert a['usage']['input_tokens']==target,a['usage']
        print('template OK',a['usage'],a['finish_reason'],flush=True)
        Path('test/original-output.json').write_text(json.dumps(a,ensure_ascii=False))
    q='图中的主要差异是什么？请简要说明。'
    a=json.load(call('/v1/interpret',dict(question=q,image=image,context='这是一份队列分析结果。请重点关注分组比较。',max_tokens=260)))
    assert a['answer'].strip() and a['model']==name
    print('context OK',a['usage'],a['answer'][:128],flush=True)
    item={'role':'user','content':[{'type':'image_url','image_url':{'url':'data:image/png;base64,'+image}},{'type':'text','text':q}]}
    req=dict(model=name,messages=[item],max_tokens=128)
    result=json.load(call('/v1/chat/completions',req))
    assert result['choices'][0]['message']['content'].strip()
    print('chat OK',result['usage'],flush=True)
    with call('/v1/chat/completions',dict(req,stream=True)) as stream:
        lines=[l.decode().strip()[6:] for l in stream if l.startswith(b'data: ')]
    assert lines[-1]=='[DONE]' and ''.join(json.loads(l)['choices'][0]['delta']['content'] for l in lines[:-1]).strip()
    print('stream OK',len(lines),flush=True)
    for payload in [{'question':q},{'question':q,'image':'invalid'}]:
        try:call('/v1/interpret',payload)
        except urllib.error.HTTPError as ex:assert ex.code==400
        else:raise AssertionError('Expected validation failure')
    print('PASSED',flush=True)
if __name__=='__main__':main()
