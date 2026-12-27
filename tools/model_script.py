"""Clausewitz script reader shared by the model audits."""
import re

TOK=re.compile(r'#[^\n]*|"(?:\\.|[^"\\])*"|[{}=]|[^\s{}=#]+')
def parse(text):
    ts=[m.group() for m in TOK.finditer(text) if not m.group().startswith('#')];i=0
    def seq():
        nonlocal i
        out=[]
        while i<len(ts) and ts[i]!='}':
            k=ts[i].strip('"');i+=1
            if i<len(ts) and ts[i]=='=':
                i+=1
                if i<len(ts) and ts[i]=='{':i+=1;v=seq();i+=1
                else:v=ts[i].strip('"') if i<len(ts) else '';i+=1
            else:v=None
            out.append((k,v))
        return out
    return seq()
def val(node,k,default=''):
    return next((v for key,v in reversed(node) if key==k),default)
def walk(node,kind):
    for k,v in node:
        if k==kind and isinstance(v,list):yield v
        if isinstance(v,list):yield from walk(v,kind)
def read(p):return p.read_text(encoding='utf-8-sig',errors='replace')
