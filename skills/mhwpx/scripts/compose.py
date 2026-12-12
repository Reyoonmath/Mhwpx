from copy import deepcopy
from functools import lru_cache
from itertools import count
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile
import hashlib
import json
import re
import sys

from lxml import etree as E
from model import MARKS as marks, load_exam

ASSETS = Path(__file__).resolve().parents[1] / "assets"
D = Path(sys.argv[2]).resolve()
exam = load_exam(Path(sys.argv[1]))
questions = {q["id"]: q for q in exam["questions"]}
layout = exam["pages"]
TITLE = exam["title"]
z = ZipFile(ASSETS / "layout.hwpx")
def prototype(name):
    return E.parse(str(ASSETS / (name + ".xml"))).getroot()

def readxml(archive, member):
    return E.fromstring(archive.read(member))

head = readxml(z, "Contents/header.xml")
original = readxml(z, "Contents/section0.xml")
manifest = readxml(z, "Contents/content.hpf")
ns = original.nsmap
def node(name, **attrs):
    prefix, local = name.split(":")
    return E.Element(f"{{{ns[prefix]}}}{local}", {k: str(v) for k,v in attrs.items()})
def put(parent, name, **attrs):
    child = node(name, **attrs)
    parent.append(child)
    return child
def child(p, name):
    return p.find("{*}"+name)
def setattrs(element, **attrs):
    for k,v in attrs.items(): element.set(k,str(v))
    return element
ids = count(1300000000)
def uid(): return str(next(ids))
def xml(x): return E.tostring(x, encoding="UTF-8", xml_declaration=True, standalone=True)

para_defs = head.find(".//{*}paraProperties")
char_defs = head.find(".//{*}charProperties")
def clone_def(group, before):
    value = deepcopy(group.find(f"{{*}}*[@id='{before}']"))
    value.set("id", str(len(group)))
    group.append(value); group.set("itemCnt",str(len(group)))
    return value

@lru_cache(None)
def pp(base=5, align=None, before=None, after=None, left=None, right=None, indent=None, leading=None, tab=None, border=None):
    val = clone_def(para_defs,base)
    if align: child(val,"align").set("horizontal",align)
    setattrs(child(val,"breakSetting"), breakNonLatinWord="KEEP_WORD", breakLatinWord="KEEP_WORD")
    if tab is not None: val.set("tabPrIDRef",str(tab))
    if border: setattrs(child(val,"border"),borderFillIDRef=border,offsetBottom=190)
    for margin in val.findall(".//{*}margin"):
        mult = 2 if E.QName(margin.getparent()).localname=="default" else 1
        for tag,value in [("prev",before),("next",after),("left",left),("right",right),("intent",indent)]:
            if value is not None: child(margin,tag).set("value",str(round(value*100*mult)))
    if leading:
        for line in val.findall(".//{*}lineSpacing"): line.set("value",str(leading))
    return val.get("id")

boxchar=clone_def(char_defs,14); boxchar.set("borderFillIDRef","11")
tiny=clone_def(char_defs,12);tiny.set("height","150")
def para(pr="5",style=0):
    return node("hp:p",id=uid(),paraPrIDRef=pr,styleIDRef=style,pageBreak=0,columnBreak=0,merged=0)
def run(p,c): return put(p,"hp:run",charPrIDRef=c)
def txt(p,s,c=12):
    t=put(run(p,c),"hp:t"); t.text=s
    return t

eqs = {child(eq,"script").text:eq for eq in E.parse(str(D/"equations.xml")).getroot()}
def enrich(p,s,c=12):
    for token in re.split(r"(\$[^$]*\$|【[가나다]】|\t|\n)",s):
        if not token: continue
        if token.startswith("$"):
            eq=deepcopy(eqs[token[1:-1]]); setattrs(eq,id=uid(),zOrder=0)
            r=run(p,c);r.append(eq);put(r,"hp:t")
        elif token in ("【가】", "【나】", "【다】"):
            txt(p,"　　 ("+token[1]+") 　　",boxchar.get("id"))
        elif token=="\t": put(put(run(p,c),"hp:t"),"hp:tab",width=1000,leader=0,type=1)
        elif token=="\n": put(put(run(p,c),"hp:t"),"hp:lineBreak")
        else: txt(p,token,c)
    return p

TABLE=prototype("table")
CELL=TABLE.find("{*}tr/{*}tc")
sub_attrs=dict(child(CELL,"subList").attrib)
def sublist(parent, paragraphs, **attrs):
    sub=put(parent,"hp:subList",**sub_attrs)
    setattrs(sub,id="",textWidth=0,textHeight=0,vertAlign="TOP",**attrs)
    for p in paragraphs: sub.append(p)
    return sub
def table(p, rows, widths, border="3", pad=(0,0,0,0), cell_borders=None):
    t=deepcopy(TABLE)
    for ch in t.findall("{*}tr"): t.remove(ch)
    setattrs(t,id=uid(),zOrder=0,rowCnt=len(rows),colCnt=len(widths),repeatHeader=0,pageBreak="NONE",borderFillIDRef=border)
    setattrs(child(t,"sz"),width=sum(widths),height=100)
    setattrs(child(t,"pos"),treatAsChar=1,vertRelTo="PARA",horzRelTo="COLUMN",horzAlign="LEFT",vertOffset=0,horzOffset=0)
    for name in ["inMargin","outMargin"]: setattrs(child(t,name),left=0,right=0,top=0,bottom=0)
    for ri,row in enumerate(rows):
        tr=put(t,"hp:tr")
        for ci,paras in enumerate(row):
            tc=deepcopy(CELL);tr.append(tc); setattrs(tc,borderFillIDRef=cell_borders[ci] if cell_borders else border,hasMargin=1,editable=1)
            sub=child(tc,"subList"); sub.clear();setattrs(sub,**sub_attrs);setattrs(sub,id="",textWidth=0,textHeight=0,vertAlign="CENTER")
            for item in paras: sub.append(item)
            setattrs(child(tc,"cellAddr"),colAddr=ci,rowAddr=ri)
            setattrs(child(tc,"cellSpan"),rowSpan=1,colSpan=1)
            setattrs(child(tc,"cellSz"),width=widths[ci],height=100)
            setattrs(child(tc,"cellMargin"),**dict(zip(("left","right","top","bottom"),pad)))
    r=run(p,12);r.append(t);put(r,"hp:t")

def clean_par(text="",c=12,**style):
    return enrich(para(pp(**style)),text,c)
def block_box(lines, kind):
    notice=kind=="notice"
    body=[]
    for i,s in enumerate(lines):
        label = re.match(r"^(?:\([가나다]\)|[ㄱㄴㄷ]\.|○) ",s)
        body.append(clean_par(s,7 if notice else 14,base=5,align="LEFT",left=15 if label else 0,
                              indent=-15 if label else 0, before=0,after=1.3 if not notice else 1,
                              leading=150 if notice else 165))
    host=para(pp(base=5,align="CENTER",before=3,after=5))
    if kind=="view":
        # A small header band interrupts the upper rule at the original label.
        group=head.find(".//{*}borderFills")
        def borders(keep):
            val=deepcopy(group.find("{*}borderFill[@id='11']")); val.set("id",str(len(group)+1))
            for side in ("left","right","top","bottom"):
                if side not in keep: child(val,side+"Border").set("type","NONE")
            group.append(val); group.set("itemCnt",str(len(group)));return val.get("id")
        bottom=borders({"bottom"}); left=borders({"left"}); right=borders({"right"}); bodyframe=borders({"left","right","bottom"})
        small=lambda: clean_par(" ",tiny.get("id"),leading=100)
        title=clean_par("<보기>",14,align="CENTER",leading=105)
        side=(block_width-4799)//2
        table(host,[[[small()],[title],[small()]],[[small()],[small()],[small()]],[[small()],[small()],[small()]]],[side,4799,block_width-side-4799])
        t=host.find(".//{*}tbl");r0,r1,r2=t.findall("{*}tr")
        c0,c1,c2=list(r0);c0.set("borderFillIDRef",bottom);c2.set("borderFillIDRef",bottom)
        child(c1,"cellSpan").set("rowSpan","2");child(c1,"cellSz").set("height","1380")
        r1.remove(r1[1]);r1[0].set("borderFillIDRef",left);r1[1].set("borderFillIDRef",right)
        for c in [c0,c2,r1[0],r1[1]]:child(c,"cellSz").set("height","690")
        r2.remove(r2[2]);r2.remove(r2[1]);c=r2[0];c.set("borderFillIDRef",bodyframe)
        child(c,"cellSpan").set("colSpan","3");child(c,"cellSz").set("width",str(block_width))
        setattrs(child(c,"cellMargin"),left=1133,right=1133,top=440,bottom=680)
        sub=child(c,"subList");sub.remove(sub[0]);sub.extend(body)
    else:
        table(host,[[body]],[block_width],"11",(950 if notice else 1133,950 if notice else 1133,580 if notice else 850,580 if notice else 850))
    return host
picproto=prototype("picture")
figdir=D/"drawings"
assets=json.loads((D/"drawings.json").read_text(encoding="utf8"))
def figure(n):
    rec=next(r for r in assets if r["number"]==n)
    if hashlib.sha256((figdir/rec["file"]).read_bytes()).hexdigest()!=rec["sha256"]:
        raise ValueError(f"Drawing changed before placement: {n}")
    w,h=[round(rec[k]*7200/25.4) for k in ("width_mm","height_mm")]
    pic=deepcopy(picproto);setattrs(pic,id=uid(),instid=uid(),zOrder=0)
    for tag in ["orgSz","curSz","sz"]: setattrs(child(pic,tag),width=w,height=h)
    setattrs(child(pic,"rotationInfo"),centerX=w//2,centerY=h//2)
    for j,pt in enumerate(child(pic,"imgRect")): setattrs(pt,x=w if j in [1,2] else 0,y=h if j>=2 else 0)
    setattrs(child(pic,"imgClip"),right=w,bottom=h)
    setattrs(child(pic,"imgDim"),dimwidth=w,dimheight=h)
    child(pic,"img").set("binaryItemIDRef",f"figure{n}")
    p=para(pp(base=5,align="CENTER",before=3,after=8,leading=110));r=run(p,12);r.append(pic);put(r,"hp:t")
    return p
def choices(vals,n):
    mode=questions[n].get("choice_rows","auto")
    widths=[14+sum(int(child(eqs[t[1:-1]],"sz").get("width"))/100
                   if t.startswith("$") else sum(10.8 if ord(c)>127 else 5.5 for c in t)
                   for t in re.findall(r"\$[^$]+\$|[^$]+",v)) for v in vals]
    if mode=="auto":
        mode="five" if len(vals)==5 and sum(widths)<.66*block_width/100 and max(widths)<60 else "three"
        if max(widths)>98:mode="one"
    count={"one":1,"three":3,"five":5}[mode]
    sets=[range(i,min(i+count,len(vals))) for i in range(0,len(vals),count)]
    for seq in sets:
        start=seq.start
        p=para(pp(base=12 if count==5 else 19,align="LEFT",before=0,after=0),4)
        for i in seq:
            if i!=start: enrich(p,"\t",0)
            enrich(p,marks[i]+" "+vals[i],0)
        yield p
def question(n, before=0):
    out=[]
    for kind,val in questions[n]["blocks"]:
        if kind=="q":
            p=para(pp(base=34,align="LEFT",before=before,after=6),1)
            txt(p,questions[n]["label"],23)
            txt(p,"  ",12);enrich(p,val)
        elif kind=="display":
            p=clean_par(val,base=13,align="CENTER",left=0,right=0,before=1,after=4)
        elif kind=="p":
            p=clean_par(val,base=35,before=0,after=6,align="LEFT")
        elif kind in ("box","view"):p=block_box(val,kind)
        elif kind=="fig":p=figure(val)
        elif kind=="choices":
            out.extend(choices(val,n));continue
        elif kind=="long":
            for i,line in enumerate(val):
                out.append(clean_par(marks[i]+" "+line,0,base=12,align="LEFT",left=13,indent=-13,after=2))
            continue
        elif kind=="table":
            p=para(pp(base=5,align="CENTER",before=3,after=5))
            cols=len(val[0])
            widths=[block_width//cols]*cols
            widths[-1]+=block_width-sum(widths)
            table(p,[[[clean_par(text,14,align="CENTER")] for text in row] for row in val],widths,"11",(230,230,130,130))
        out.append(p)
    return out

def header_footer(first,page):
    control=run(first,12)
    hdr=put(put(control,"hp:ctrl"),"hp:header",id=uid(),applyPageType="BOTH")
    if page_header is not None:
        t=clean_par(page_header["title"],4,align="CENTER",leading=132,after=0)
        line=clean_par(page_header.get("subtitle",""),18,align="CENTER",leading=140)
        sublist(hdr,[t,line])
    else:
        sublist(hdr,[clean_par(" ",tiny.get("id"),leading=100)])
    footer=put(put(control,"hp:ctrl"),"hp:footer",id=uid(),applyPageType="BOTH")
    f=para(pp(base=5,align="CENTER",leading=108))
    divider=prototype("divider")
    top=12050 if page_header is not None else 5000
    height=102500-top
    setattrs(divider,id=uid(),instid=uid(),zOrder=0)
    setattrs(child(divider,"pos"),vertRelTo="PARA",horzRelTo="PAPER",vertOffset=0,horzOffset=0,horzAlign="CENTER",flowWithText=0,allowOverlap=1)
    for tag in ["curSz","sz"]: setattrs(child(divider,tag),width=1,height=height)
    setattrs(child(divider,"rotationInfo"),centerY=height//2)
    setattrs(divider.find(".//{*}scaMatrix"),e5=height/100)
    setattrs(child(divider,"lineShape"),color="#777777",width=28)
    if len(layout[page-1])==2:
        rr=run(first,12);rr.append(divider);put(rr,"hp:t")
    pieces=[[clean_par(exam.get("school",""),16,align="LEFT",leading=115)],
            [clean_par(f"{page} / {len(layout)}",15,align="CENTER",leading=115)],
            [clean_par(exam.get("subject",""),16,align="RIGHT",leading=115)]]
    table(f,[pieces],[25000,16614,25000])
    sublist(footer,[f])
    put(control,"hp:t")

all_sections=[]
for page,columns in enumerate(layout,1):
    page_header=(exam["page_headers"][page-1] if "page_headers" in exam else
                 {"title":TITLE,"subtitle":exam.get("subtitle","")} if page==1 else None)
    left=columns[0]
    right=columns[1] if len(columns)==2 else []
    block_width=30499 if len(columns)==2 else 65000
    sec=deepcopy(original)
    for p in list(sec): sec.remove(p)
    first=para(pp(base=5,align="LEFT",leading=100,after=0))
    r=run(first,12)
    sp=prototype("section");sp.set("masterPageCnt","0")
    for x in list(sp):
        if E.QName(x).localname=="masterPage":sp.remove(x)
    for border in sp.findall("{*}pageBorderFill"): border.set("borderFillIDRef","1")
    setattrs(child(child(sp,"pagePr"),"margin"),top=4251 if page_header is not None else 5000,header=7800 if page_header is not None else 0,bottom=4000,footer=3400)
    child(sp,"visibility").set("hideFirstHeader","1" if page_header is None else "0")
    r.append(sp); col=prototype("columns");col.set("colCount",str(len(columns)));put(r,"hp:ctrl").append(col)
    put(r,"hp:t"); header_footer(first,page)
    # Keep the layout controls in the first actual paragraph.
    leftblocks=[]
    if page==1:
        if exam.get("front"): leftblocks.append(block_box(exam["front"],"notice"))
    for n in left: leftblocks.extend(question(n,questions[n].get("before_pt",0)))
    anchor=leftblocks[0]
    for rr in reversed(list(first)): anchor.insert(0,rr)
    for p in leftblocks:sec.append(p)
    for j,n in enumerate(right):
        paragraphs=question(n,questions[n].get("before_pt",0))
        if j==0: paragraphs[0].set("columnBreak","1")
        for p in paragraphs:sec.append(p)
    if page==len(layout) and exam.get("closing"):
        sec.append(block_box(exam["closing"],"notice"))
    all_sections.append(sec)

manifest.find(".//{*}title").text=TITLE
mf=child(manifest,"manifest"); spine=child(manifest,"spine"); opf=E.QName(mf).namespace
for c in list(mf):
    if c.get("id","").startswith("masterpage"):mf.remove(c)
for i in range(1,len(layout)):
    E.SubElement(mf,f"{{{opf}}}item",id=f"section{i}",href=f"Contents/section{i}.xml",attrib={"media-type":"application/xml"})
    E.SubElement(spine,f"{{{opf}}}itemref",idref=f"section{i}")
for rec in assets:
    n=rec["number"];E.SubElement(mf,f"{{{opf}}}item",id=f"figure{n}",href=f"BinData/q{n}.png",attrib={"media-type":"image/png","isEmbeded":"1"})
head.set("secCnt",str(len(layout)))
out=D/"candidate.hwpx"
with ZipFile(out,"w") as target:
    for entry in z.namelist():
        if entry.startswith(("Contents/masterpage","Contents/section","Preview/")):continue
        data=xml(manifest) if entry=="Contents/content.hpf" else xml(head) if entry=="Contents/header.xml" else z.read(entry)
        target.writestr(entry,data,compress_type=ZIP_STORED if entry=="mimetype" else ZIP_DEFLATED)
    for i,sec in enumerate(all_sections):target.writestr(f"Contents/section{i}.xml",xml(sec),compress_type=ZIP_DEFLATED)
    for rec in assets:target.writestr("BinData/"+rec["file"],(figdir/rec["file"]).read_bytes())
    target.writestr("Preview/PrvText.txt",TITLE.encode("utf8"))
print(out)
