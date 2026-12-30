import json, re, collections, sys
SID="SWEEPSID-0199abc"
res={}; wire=collections.defaultdict(list)
for l in open('res.jsonl'):
    r=json.loads(l); res[r['case']]=r
for l in open('wire.jsonl'):
    w=json.loads(l)
    if w['case'] and not w['tok']: wire[w['case']].append(w)
UU=re.compile(r'[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}')
def n(s): return UU.sub('<u>',str(s))
VOL={'authorization','x-amz-date','date','x-date','content-length','traceparent','amz-sdk-invocation-id','x-request-id'}
def norm(ws): return [(w['m'],n(w['url']),{k:n(v) for k,v in w['h'].items() if k not in VOL},re.sub(r'"(created|timestamp|date)": ?\d+','',n(w['b']))) for w in ws]
got=collections.defaultdict(lambda: collections.Counter()); diff=collections.defaultdict(set); bad=[]; nowire=collections.defaultdict(set); models=set(); ok=0
for c in sorted(res):
    m,d,s,mode=c.rsplit('|',3)
    if mode!='on': continue
    p=m.split('|')[0]; models.add(m)
    a,b,o=(wire[f'{m}|{d}|{s}|{x}'] for x in ('off1','off2','on'))
    if res[c]['s']!=res[f'{m}|{d}|{s}|off1']['s']: bad.append((c,res[f'{m}|{d}|{s}|off1']['s'],res[c]['s'],res[c]['t'][:200]))
    if not o:
        nowire[p].add((m.split('|')[1],d,res[c]['s'],res[f'{m}|{d}|{s}|off1']['s'],res[c]['t'][:170])); continue
    ok+=1
    na,nb,no=norm(a),norm(b),norm(o)
    if len(na)!=len(no): bad.append((c,'calls',len(na),len(no)))
    for x,y in zip(na,no):
        hs={k for k in set(x[2])|set(y[2]) if x[2].get(k)!=y[2].get(k)}
        for k in hs: got[(p,'header '+k, 'id' if y[2].get(k)==SID else str(y[2].get(k))[:40])][d]+=1
        if x[1]!=y[1]: diff[p].add(('url',x[1][:80],y[1][:80]))
        if x[3]!=y[3]: 
            diff[p].add(('body',d,'SID in body' if SID in y[3] else 'other', 'volatile' if na!=nb else 'STABLE', y[3][-200:] if na==nb else ''))
print('providers',len({m.split('|')[0] for m in models}),'models',len(models),'cases with upstream request',ok)
print('STATUS CHANGED',len(bad)); [print('  ',x) for x in bad[:20]]
print('HEADERS THAT CHANGE'); [print('  ',k,dict(v)) for k,v in got.items()]
print('BODY/URL CHANGES'); [print('  ',k,list(v)[:3]) for k,v in diff.items()]
print('NO UPSTREAM REQUEST'); 
for p,v in nowire.items(): print('  ',p,len(v),sorted(v)[0])
