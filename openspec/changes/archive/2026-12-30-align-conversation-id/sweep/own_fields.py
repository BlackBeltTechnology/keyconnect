import json, time, urllib.request, urllib.error
exec(open("/x/drive.py").read().split("for n in IDX:")[0])
M="fireworks_ai|"; fw=[n for n in IDX if n.startswith(M)][0]; oc=[n for n in IDX if n.startswith("opencode_go|")][0]
B={"messages":[{"role":"user","content":"hi"}]}
def go(case,model,path="/v1/chat/completions",body=B,**h):
    s,t=post(path,{"model":model,**body},{"x-sweep-case":case,"x-sweep-sid":"OURS-uuid",**h}); print(case,s)
go("fw-own-header",fw,**{"x-session-affinity":"client-own"})
go("oc-own-header",oc,**{"x-opencode-session":"client-own"})
go("oc-top-session",oc,body={**B,"session_id":"mine"})
go("oc-top-session-resp",oc,"/v1/responses",{"input":"hi","session_id":"mine"})
go("oc-top-newline",oc,body={**B,"session_id":"a\nb"})
go("oc-meta-session",oc,body={**B,"metadata":{"session_id":"m"}})
go("oc-trace",oc,**{"x-litellm-trace-id":"trace-1"})
go("oc-claude",oc,"/v1/messages",{**B,"max_tokens":5},**{"x-claude-code-session-id":"cccccccc-1"})
