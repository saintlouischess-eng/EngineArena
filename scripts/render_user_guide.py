"""Build the offline Windows handbook from a small, deterministic Markdown subset.

No server, remote fonts or external rendering packages. Run from any folder.
"""
from __future__ import annotations

import html
from pathlib import Path
import re

ROOT=Path(__file__).resolve().parents[1]
DOC=ROOT/'docs'
REFERENCE=['RELEASE_2_0_10.md','STORAGE.md','SCALE_TESTING.md']
INLINE=re.compile(r"`([^`]+)`|\*\*([^*]+)\*\*|\[([^]]+)\]\(([^)]+)\)")


def inline(text):
    out=[];last=0
    for item in INLINE.finditer(text):
        out.append(html.escape(text[last:item.start()]))
        code,strong,label,url=item.groups()
        if code:out.append('<code>'+html.escape(code)+'</code>')
        elif strong:out.append('<strong>'+html.escape(strong)+'</strong>')
        elif label:
            if url=='USER_GUIDE.md':url='#top'
            reference=' data-reference="'+url+'"' if url in REFERENCE else ''
            if not (url.startswith(('https://','#')) or (re.fullmatch(r'[\w.-]+',url) and (DOC/url).is_file())):
                raise ValueError('Unresolved handbook link: '+url)
            out.append('<a href="'+html.escape(url,quote=True)+'"'+reference+'>'+html.escape(label)+'</a>')
        last=item.end()
    return ''.join(out)+html.escape(text[last:])


def markup(lines):
    data=[];i=0
    while i<len(lines):
        value=lines[i].strip()
        if not value:i+=1;continue
        if value.startswith('```'):
            j=lines.index('```',i+1)
            data.append('<pre><code>'+html.escape('\n'.join(lines[i+1:j]))+'</code></pre>')
            i=j+1;continue
        if value.startswith('!['):
            alt,filename=re.fullmatch(r'!\[([^]]+)\]\(([^)]+)\)',value).groups()
            if not re.fullmatch(r'arena-[a-z]+\.png',filename) or not (DOC/filename).is_file():
                raise ValueError('Unexpected guide image: '+filename)
            data.append('<figure><a class="zoom" href="'+filename+'"><img loading="lazy" src="'+filename+
                        '" alt="'+html.escape(alt,quote=True)+'"></a><figcaption>'+html.escape(alt)+
                        ' <span>Click to enlarge</span></figcaption></figure>')
        elif value.startswith('|'):
            rows=[]
            while i<len(lines) and lines[i].startswith('|'):
                rows.append([c.strip() for c in lines[i].strip().strip('|').split('|')]);i+=1
            if len(rows)<2 or not all(re.fullmatch('[-:]+',s) for s in rows[1]):
                raise ValueError('Malformed table')
            tag=lambda r,k:'<tr>'+''.join('<'+k+'>'+inline(t)+'</'+k+'>' for t in r)+'</tr>'
            data.append('<div class="table" tabindex="0"><table><thead>'+tag(rows[0],'th')+
                        '</thead><tbody>'+''.join(tag(r,'td') for r in rows[2:])+'</tbody></table></div>')
            continue
        elif re.match(r'^(?:- |\d+\. )',value):
            kind='ul' if value.startswith('- ') else 'ol'
            pattern=r'^- (.*)' if kind=='ul' else r'^\d+\. (.*)'
            group=[]
            while i<len(lines) and (m:=re.match(pattern,lines[i])):
                group.append('<li>'+inline(m[1])+'</li>');i+=1
            data.append('<'+kind+'>'+''.join(group)+'</'+kind+'>');continue
        elif value.startswith('> '):data.append('<aside class="tip">'+inline(value[2:])+'</aside>')
        elif value.startswith('### '):data.append('<h4>'+inline(value[4:])+'</h4>')
        elif value.startswith('## '):data.append('<h3>'+inline(value[3:])+'</h3>')
        elif value.startswith('# '):data.append('<h2>'+inline(value[2:])+'</h2>')
        else:data.append('<p>'+inline(value)+'</p>')
        i+=1
    return '\n'.join(data)


STYLE='''
*{box-sizing:border-box}
:root{color-scheme:dark;--bg:#0b111b;--panel:#121d2b;--high:#1c2b3e;--border:#2a3c54;--text:#e9f0fc;--light:#fff;--muted:#a5b6ce;--accent:#69dfc4;--link:#9ecbff;--accentbg:#183431;--bar:#0f1825;--shadow:#0003}
:root.light{color-scheme:light;--bg:#f4f7fa;--panel:#fff;--high:#e6edf5;--border:#c7d4e1;--text:#273749;--light:#111d2f;--muted:#51657b;--accent:#006e5b;--link:#185e9a;--accentbg:#dcf5ec;--bar:#fff;--shadow:#1e416009}
html{scroll-padding-top:90px}
body{margin:0;background:var(--bg);color:var(--text);font:16.5px/1.66 "Segoe UI Variable Text","Segoe UI",Arial,sans-serif;font-variant-numeric:tabular-nums;-webkit-font-smoothing:antialiased}
a{color:var(--link);text-decoration-thickness:1px;text-underline-offset:3px}
a:hover{color:var(--accent)}
a:focus-visible,button:focus-visible,input:focus-visible,div[tabindex]:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
button,input{border:1px solid var(--border);border-radius:8px;background:var(--panel);color:var(--text);font:inherit;font-size:14px;padding:8px 14px}
button{cursor:pointer;font-weight:590}button:hover{background:var(--high)}
header{position:sticky;top:0;z-index:4;background:var(--bar);border-bottom:1px solid var(--border)}
.bar,.layout{max-width:1330px;margin:auto;display:flex;padding-inline:34px;gap:18px}
.bar{height:68px;align-items:center}
.brand{display:flex;align-items:center;gap:11px;font-size:19px;letter-spacing:-.35px;font-weight:680;color:var(--light);line-height:1.25;text-decoration:none}
.brand svg{width:39px;height:39px;flex-shrink:0}
.edition{font-size:13px;font-weight:650;color:var(--accent);background:var(--accentbg);border-radius:6px;padding:3px 8px}
.push{flex:1}
.layout{display:grid;grid-template-columns:255px minmax(0,1fr);gap:clamp(30px,5vw,80px);align-items:start}
nav{position:sticky;top:90px;overflow:auto;max-height:calc(100vh - 110px);padding:8px 7px 18px 3px;scrollbar-width:thin}
nav input{width:100%;line-height:1.6;padding:8px 12px;margin:0 0 24px}
nav small,.kicker{display:block;color:var(--muted);text-transform:uppercase;letter-spacing:.12em;font-size:11px;font-weight:680;margin:0 0 10px}
nav>a{display:flex;align-items:baseline;gap:10px;padding:8px 10px;border-radius:7px;text-decoration:none;color:var(--muted);font-size:14px;line-height:1.43;font-weight:500}
nav>a[hidden]{display:none}
nav>a>span{font-size:12px;opacity:.75}
nav>a[aria-current],nav>a:hover{background:var(--high);color:var(--light)}
nav>a[aria-current] span{color:var(--accent);opacity:1;font-weight:700}
nav hr{height:1px;border:0;background:var(--border);margin:18px 8px}
#empty{color:var(--muted);font-size:14px}
main{max-width:913px;min-width:0;padding-bottom:66px}
.lead{margin-top:34px;padding:clamp(23px,3.3vw,44px);border:1px solid #2d4658;border-radius:18px;position:relative;overflow:hidden;isolation:isolate;background:linear-gradient(109deg,#14253a,#102733);color:#cfdeee;box-shadow:0 15px 42px var(--shadow)}
.lead:after{content:"";position:absolute;inset:-110px -115px -96px auto;width:55%;background:repeating-conic-gradient(#85dfd910 0% 25%,transparent 0% 50%) 0 0/86px 86px;transform:rotate(-18deg);mask-image:linear-gradient(90deg,transparent,#000);z-index:-1}
.lead h1{font-size:clamp(34px,4.4vw,53px);letter-spacing:-.045em;line-height:1.09;color:#f9fbff;margin:12px 0 17px;font-weight:670}
.lead .kicker{color:#77e5c9}
.lead p{max-width:620px;font-size:17px;line-height:1.6;margin:0 0 11px}
.lead p:last-of-type{font-size:13px;color:#b2c6dd}
.actions{display:flex;flex-wrap:wrap;gap:10px;margin-top:25px}
.actions a{color:#f4f7fd;background:#273e53;padding:9px 15px;border-radius:8px;text-decoration:none;font-weight:600;font-size:14px}
.actions a:first-child{background:#64dfc1;color:#072922}
section{padding:35px 0 22px;border-bottom:1px solid var(--border)}
h2,h3,h4{color:var(--light);font-weight:650;letter-spacing:-.025em;line-height:1.23}
h2{margin:0 0 19px;font-size:clamp(24px,2.5vw,30px)}
h3{margin-top:30px;font-size:21px}h4{font-size:17px}
section h2 span{font-size:14px;vertical-align:middle;letter-spacing:.02em;color:var(--accent);margin-right:14px;font-weight:650}
p{margin:0 0 17px}
strong{color:var(--light);font-weight:625}
ol,ul{margin:13px 0 24px;padding-left:1.74rem}
li{margin:0 0 11px;padding-left:.45rem}
li::marker{color:var(--accent);font-weight:625}
code{font-family:Consolas,"Cascadia Code",monospace;font-size:.91em;overflow-wrap:anywhere;color:var(--light);background:var(--high);padding:.12em .3em;border-radius:4px}
pre{max-width:100%;overflow:auto;padding:14px 20px;border-radius:9px;background:#080f1a;border:1px solid #33475f}
pre code{padding:0;color:#d1dfef;background:none}
.tip{padding:14px 18px;background:var(--accentbg);border-left:3px solid var(--accent);border-radius:0 8px 8px 0;margin:18px 0;color:var(--text)}
.table{max-width:100%;overflow:auto;border:1px solid var(--border);border-radius:11px;background:var(--panel);margin:15px 0 23px}
table{border-collapse:collapse;width:100%;font-size:15.5px;line-height:1.53}
td,th{padding:11px 18px;text-align:left;vertical-align:top}th{background:var(--high);font-weight:600;color:var(--light)}
td:first-child{width:32%;font-weight:520}td{border-top:1px solid var(--border)}
figure{margin:28px 0 18px}img{display:block;width:100%;height:auto}
.zoom{display:block;border-radius:12px;border:1px solid var(--border);overflow:hidden;cursor:zoom-in;box-shadow:0 7px 28px var(--shadow)}
figcaption{font-size:13.5px;color:var(--muted);padding:9px 2px 0;line-height:1.55}
figcaption span{color:var(--link);font-weight:610;white-space:nowrap}
dialog{width:min(950px,93vw);max-width:none;max-height:92vh;padding:0;background:var(--bg);color:var(--text);border-radius:14px;border:1px solid var(--border)}
dialog::backdrop{background:rgba(3,9,17,.80)}
dialog .tools{position:sticky;z-index:2;top:0;background:var(--bar);padding:10px 18px;border-bottom:1px solid var(--border);display:flex;justify-content:flex-end}
#content{padding:27px clamp(19px,4vw,44px);overflow-wrap:anywhere}
dialog:has(img){width:min(95vw,1760px)}dialog:has(img) #content{padding:0}
footer{margin-top:30px;color:var(--muted);font-size:14px}
@media(max-width:850px){
 .bar,.layout{padding-inline:18px;gap:14px}.layout{grid-template-columns:minmax(0,1fr)}
 nav{position:static;max-height:16rem;padding:16px 2px 10px;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:3px}
 nav input,nav hr,nav small,nav #empty{grid-column:1/-1;margin:3px 0}nav>a{font-size:13px}
 .lead{margin-top:8px}.bar{height:60px}.brand{font-size:17px}
}
@media(max-width:540px){
 .bar{gap:9px}.brand{font-size:16px}.edition,#print{display:none}header button{padding:5px 9px}
 body{font-size:16px}td,th{padding:9px;font-size:14px}section{padding:25px 0 16px}
 nav>a{padding:6px 4px;gap:6px}.lead{padding:22px}
}
@media print{
 :root{--text:#17212b;--light:#000;--bg:white;--muted:#26374b;--high:#eef2f7;--panel:white;--border:#abbac9;--accent:#006959;--accentbg:#edf7f7;--link:#004c68}
 header,nav,button,.actions,figcaption span{display:none!important}
 .layout{display:block;max-width:none;padding:0}
 body,.lead p,table{font-size:10.5pt}section{padding:13pt 0}
 .lead,.lead p:last-of-type,.lead h1,.lead .kicker{background:none;color:#122234;box-shadow:none}
 figure,li,tr,h2,h3{break-inside:avoid}h2,h3{break-after:avoid}a{text-decoration:none}
 dialog[open]{position:static;width:auto;max-height:none;overflow:visible}body:has(dialog[open]) .layout{display:none}
}
'''


SCRIPT="""
const root=document.documentElement;
const search=document.querySelector('nav input');
const links=Array.from(document.querySelectorAll('nav a[href^="#topic-"]'));
const topics=links.map(a=>document.getElementById(a.hash.slice(1)));
const group=document.querySelector('#empty'),dialog=document.getElementById('paper'),content=document.getElementById('content');
document.getElementById('theme').onclick=()=>{
 const light=root.classList.toggle('light');
 document.getElementById('theme').textContent=light?'Dark theme':'Light theme'
};
document.getElementById('print').onclick=()=>window.print();
search.oninput=()=>{
 const words=search.value.trim().toLowerCase().split(/\\s+/);
 links.forEach((a,i)=>{const text=topics[i].textContent.toLowerCase();a.hidden=!words.every(w=>text.includes(w))});
 group.hidden=links.some(a=>!a.hidden);
};
search.onkeydown=e=>{if(e.key==='Enter')links.find(a=>!a.hidden)?.click()};
document.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'&&!dialog.open){e.preventDefault();search.focus();search.select()}});
document.addEventListener('click',e=>{
 const a=e.target.closest('a');if(!a)return;
 if(a.classList.contains('zoom')){
  e.preventDefault();const image=a.querySelector('img').cloneNode(true);image.loading='eager';content.replaceChildren(image);
 }else if(a.dataset.reference){
  const doc=document.getElementById(a.dataset.reference);if(!doc)return;
  e.preventDefault();content.replaceChildren(doc.content.cloneNode(true));
 }else if(a.getAttribute('href')==='#top'&&dialog.open){dialog.close();return}
 else return;
 if(!dialog.open)dialog.showModal();
 dialog.scrollTop=0;document.querySelector('#close').focus({preventScroll:true});
});
document.getElementById('close').onclick=()=>dialog.close();
dialog.addEventListener('close',()=>content.replaceChildren());
let current;
function highlight(){
 const i=Math.max(0,topics.findLastIndex(s=>s.getBoundingClientRect().top<=127));
 if(current===i)return;current=i;
 links.forEach((a,j)=>{if(i===j)a.setAttribute('aria-current','location');else a.removeAttribute('aria-current')});
}
document.addEventListener('scroll',highlight,{passive:true});highlight();
"""


def main():
    markdown=(DOC/'USER_GUIDE.md').read_text(encoding='utf-8')
    source=markdown.strip().split('\n## ')
    title,*intro=source[0].splitlines()
    version=title.split()[3]
    nav=[];sections=[]
    for i,section in enumerate(source[1:],1):
        headline,*rest=section.splitlines()
        nav.append(f'<a href="#topic-{i}"><span>{i:02}</span>{html.escape(headline)}</a>')
        sections.append(f'<section id="topic-{i}"><h2><span>{i:02}</span>{html.escape(headline)}</h2>'+markup(rest)+'</section>')
    for f,title in zip(REFERENCE,['Release notes','Storage and recovery','Large tournament checks'],strict=True):
        nav.append(f'<a data-reference="{f}" href="{f}">{title} ↗</a>')
    nav.insert(len(sections),'<hr><small>Reference</small>')
    extras=''.join('<template id="'+f+'">'+markup((DOC/f).read_text(encoding='utf-8').splitlines())+'</template>' for f in REFERENCE)
    emblem=(ROOT/'ui/engine-arena.svg').read_text(encoding='utf-8').strip()
    page=f"""<!doctype html>
<html lang="en" id="top"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="dark light">
<title>Engine Arena {version} · User guide</title>
<style>{STYLE}</style></head><body>
<header><div class="bar"><a class="brand" href="#top">{emblem}Engine Arena</a><span class="edition">{version}</span>
<span class="push"></span><button id="theme">Light theme</button><button id="print">Print guide</button></div></header>
<div class="layout"><nav aria-label="Guide topics"><input type="search" placeholder="Find a topic    Ctrl K" aria-label="Find a topic">
<small>In this guide</small><p hidden id="empty" role="status">No matching chapters</p>{''.join(nav)}</nav>
<main><div class="lead"><div class="kicker">Windows desktop &nbsp; / &nbsp; User guide</div>
<h1>Engine Arena {version}</h1>{markup(intro)}
<div class="actions"><a href="#topic-2">Move a marathon</a><a href="#topic-3">Set up a match</a><a href="#topic-8">Review a game</a></div></div>
{''.join(sections)}<footer>Engine Arena {version} &nbsp; · &nbsp; Offline handbook &nbsp; · &nbsp; <a href="#top">Back to top ↑</a></footer></main>
</div>
<dialog id="paper" aria-label="Enlarged view"><div class="tools"><button id="close" autofocus>Close &nbsp; Esc</button></div><div id="content"></div></dialog>
{extras}
<script>{SCRIPT}</script></body></html>
"""
    (DOC/'USER_GUIDE.html').write_text(page,encoding='utf-8',newline='\n')
    print('Rendered',version,len(sections),'chapters and',len(REFERENCE),'reference sections')


if __name__=='__main__':main()
