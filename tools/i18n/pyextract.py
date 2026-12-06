import ast,json,sys,re
out=[]
for f in sys.argv[1:]:
    src=open(f).read(); tree=ast.parse(src)
    docs=set()
    for n in ast.walk(tree):
        if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef,ast.Module)) and n.body and isinstance(n.body[0],ast.Expr) and isinstance(getattr(n.body[0],'value',None),ast.Constant):
            docs.add(id(n.body[0].value))
    inner=set()
    for n in ast.walk(tree):
        if isinstance(n,ast.JoinedStr):
            for v in n.values: inner.add(id(v))
    for n in ast.walk(tree):
        if isinstance(n,ast.Constant) and isinstance(n.value,str) and id(n) not in docs and id(n) not in inner:
            out.append({"file":f.split('/')[-1],"line":n.lineno,"text":n.value})
        elif isinstance(n,ast.JoinedStr):
            s="";k=0
            for v in n.values:
                if isinstance(v,ast.Constant): s+=v.value.replace('{','{{').replace('}','}}') if False else v.value
                else: s+="{%d}"%k; k+=1
            out.append({"file":f.split('/')[-1],"line":n.lineno,"text":s})
json.dump(out,open('pyraw.json','w'),ensure_ascii=False,indent=0)
print(len(out))
