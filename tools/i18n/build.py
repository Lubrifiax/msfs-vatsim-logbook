import os
H=os.path.dirname(os.path.abspath(__file__))
import json,re,glob,sys
norm=lambda t:re.sub(r'\s+',' ',t).strip()
js=json.load(open(os.path.join(H,'jslist.json'))); py=json.load(open(os.path.join(H,'pylist.json')))
pairs={}
def load(fn,lst):
    for line in open(fn,encoding='utf8'):
        line=line.rstrip('\n')
        if not line.strip(): continue
        i,en=line.split('\t',1)
        fr=norm(lst[int(i)]); en=en.strip()
        if en=='-' or (en==fr and not re.search(r'\{\d+\}',fr)): continue
        # placeholder check
        a=sorted(re.findall(r'\{\d+\}',fr)); b=sorted(re.findall(r'\{\d+\}',en))
        if not set(b)<=set(a): print('PH MISMATCH',fn,i,fr,'|',en)
        pairs[fr]=en
for f in sorted(glob.glob(os.path.join(H,'tr/js*.tsv'))): load(f,js)
load(os.path.join(H,'tr/py.tsv'),py)
# extra: direct fr\ten pairs
for f in sorted(glob.glob(os.path.join(H,'tr/extra*.tsv'))):
    for line in open(f,encoding='utf8'):
        line=line.rstrip('\n')
        if '\t' not in line or line.startswith('#'): continue
        fr,en=line.split('\t',1); fr=norm(fr.replace('\\n','\n')); en=en.strip().replace('\\n','\n')
        if en and en!='-' and (en!=fr or re.search(r'\{\d+\}',fr)):
            a=sorted(re.findall(r'\{\d+\}',fr)); b=sorted(re.findall(r'\{\d+\}',en))
            if a!=b: print('PH MISMATCH',f,fr,'|',en)
            pairs[fr]=en
# noms des fichiers du pont en anglais (le zip anglais les renomme)
FILES=[("lancer_pont_demo.bat","start_bridge_demo.bat"),("lancer_pont.bat","start_bridge.bat"),
       ("ecouter_atc_demo.bat","listen_atc_demo.bat"),("ecouter_atc.bat","listen_atc.bat"),
       ("pont-carnet-de-vol.zip","flight-logbook-bridge.zip"),("journal-installation.txt","install-log.txt"),("LISEZMOI.txt","README.txt")]
for k in list(pairs):
    for a_,b_ in FILES: pairs[k]=pairs[k].replace(a_,b_)
for a_,b_ in FILES: pairs[a_]=b_
pairs["ecouter_atc.bat --appli NomDuLogiciel.exe"]="listen_atc.bat --appli ProgramName.exe"
exact={k:v for k,v in pairs.items() if not re.search(r'\{\d+\}',k)}
pats=[[k,v] for k,v in pairs.items() if re.search(r'\{\d+\}',k) and re.search(r'[A-Za-zÀ-ÿ·,:()]',re.sub(r'\{\d+\}','',k))]
out="// Dictionnaire anglais généré (français -> anglais). Ne pas modifier à la main : voir i18n/.\n"
out+="i18nLoad("+json.dumps({"exact":exact,"pats":pats},ensure_ascii=False,separators=(',',':'))+");\n"
open(os.path.join(H,'../../app/static/i18n-en.js'),'w',encoding='utf8').write(out)
print(len(exact),len(pats),len(out))
