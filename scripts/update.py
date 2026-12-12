"""Fetch official schedule; fail closed when an operating date cannot be confirmed."""
import base64, datetime as dt, json, os, re, time, unicodedata
from pathlib import Path
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo
import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from hashlib import pbkdf2_hmac

INDEX='https://timetables.jreast.co.jp/timetable/list0888.html'
ROOT=Path(__file__).resolve().parents[1]
JST=ZoneInfo('Asia/Tokyo')
MONTH=re.compile(r'(20\d\d)年\s*(\d{1,2})月')
TRAIN=re.compile(r'/train/\d+/\d+\.html$')
STATION=re.compile(r'/timetable/tt0888/08880([12])([01])\.html$')
WEEK=set('日月火水木金土')

def norm(s): return unicodedata.normalize('NFKC',s).strip()
def txt(tag): return norm(tag.get_text(' ',strip=True))
def link(base, href):
    u=urljoin(base,href)
    if urlparse(u).scheme!='https' or urlparse(u).hostname!='timetables.jreast.co.jp':
        raise ValueError('unexpected source host')
    return u

class Client:
    def __init__(self):
        self.s=requests.Session()
        self.s.mount('https://', HTTPAdapter(max_retries=Retry(total=3, backoff_factor=2, status_forcelist=[429,500,502,503,504], allowed_methods=['GET'], respect_retry_after_header=True)))
        self.s.headers['User-Agent']='Hazawa-family-timetable/0.1'
        self.last=0
    def get(self,u):
        time.sleep(max(0,0.8-(time.monotonic()-self.last)))
        try:
            r=self.s.get(u,timeout=25);r.raise_for_status()
            if urlparse(r.url).hostname!='timetables.jreast.co.jp': raise ValueError('unexpected redirect')
            return BeautifulSoup(r.content,'html.parser')
        finally: self.last=time.monotonic()

def station_pages(soup):
    result={}
    for a in soup.select('a[href]'):
        m=STATION.search(urlparse(urljoin(INDEX,a['href'])).path)
        if m: result[(m[1],m[2])]=link(INDEX,a['href'])
    if len(result)!=4: raise ValueError('four station timetable links not found')
    return result

def train_links(soup,base):
    return {link(base,a['href']) for a in soup.select('a[href]') if TRAIN.search(urlparse(urljoin(base,a['href'])).path)}

def bold(cell):
    for e in [cell,*cell.find_all(True)]:
        if e.name in ('b','strong'): return True
        if re.search(r'font-weight\s*:\s*(bold|[6-9]00)\b',e.get('style',''),re.I): return True
        if any(re.search(r'(?:^|[-_])bold(?:$|[-_])',c,re.I) for c in e.get('class',[])): return True
    return False

def calendars(soup,base):
    dates=set(); coverage=set(); alternates=set(); found=0
    for table in soup.find_all('table'):
        rows=[r for r in table.find_all('tr') if r.find_parent('table') is table]
        if not any(set(txt(c) for c in r.find_all(['td','th'],recursive=False))==WEEK for r in rows): continue
        month=None
        for s in table.stripped_strings:
            if MONTH.fullmatch(norm(s)): month=MONTH.fullmatch(norm(s));break
        if month is None:
            for s in table.find_all_previous(string=True):
                m=MONTH.fullmatch(norm(str(s)))
                if m: month=m;break
        if month is None: raise ValueError('calendar month missing')
        y,m=map(int,month.groups());found+=1;seen=set()
        for r in rows:
            for c in r.find_all(['td','th'],recursive=False):
                v=txt(c)
                if not re.fullmatch(r'\d{1,2}',v): continue
                day=int(v);d=dt.date(y,m,day).isoformat()
                if day in seen: raise ValueError('duplicate calendar day')
                seen.add(day);coverage.add(d)
                a=c.find('a',href=True)
                if a and TRAIN.search(urlparse(urljoin(base,a['href'])).path): alternates.add(link(base,a['href']))
                elif 'ok' in c.get('class',[]) or bold(c): dates.add(d)
                elif a: raise ValueError('unrecognized alternate calendar link')
        if not seen: raise ValueError('calendar without dates')
    if not found or (not dates and not alternates): raise ValueError('no confirmed operating days found; verify calendar markup')
    return dates,coverage,alternates

def parse_train(soup,base,direction):
    dates,coverage,alternates=calendars(soup,base)
    heading=soup.find('h1')
    name=re.search(r'(のぞみ|ひかり|こだま)\s*(\d+)号',txt(heading) if heading else '')
    if not name:
        name=re.search(r'(のぞみ|ひかり|こだま)\s*(\d+)号',txt(soup))
    if not name: raise ValueError('train title missing')
    name=f'{name[1]}{name[2]}号'
    matches=[]
    for r in soup.find_all('tr'):
        cells=r.find_all(['th','td'],recursive=False)
        if len(cells)>=2 and txt(cells[0])=='新横浜':
            t=re.search(r'(\d{1,2}):(\d{2})\s*'+('発' if direction=='down' else '着'), ' '.join(txt(c) for c in cells[1:]))
            if t: matches.append(f'{int(t[1]):02d}:{t[2]}')
    if len(set(matches))!=1: raise ValueError('Shin-Yokohama arrival/departure missing or ambiguous')
    return {'name':name,'direction':direction,'stationTime':matches[0],'dates':sorted(dates)},coverage,alternates

def run():
    password=os.environ.get('TIMETABLE_PASSWORD','')
    if len(password)<16: raise ValueError('set TIMETABLE_PASSWORD (at least 16 characters)')
    today=dt.datetime.now(JST).date().isoformat(); client=Client()
    pages=station_pages(client.get(INDEX)); urls=sorted(pages.values())
    meta=ROOT/'site'/'status.json'; encrypted=ROOT/'site'/'schedule.enc.json'
    if meta.exists() and encrypted.exists() and os.environ.get('FORCE_REFRESH')!='1':
        old=json.loads(meta.read_text())
        if old.get('sources')==urls and old.get('coverageStart','')<=today<=old.get('coverageEnd','') and old.get('updated','')[:10]>= (dt.date.fromisoformat(today)-dt.timedelta(days=6)).isoformat():
            print('Current issue checked; existing encrypted timetable retained.');return
    queue=set()
    for (d,_),url in pages.items():
        links=train_links(client.get(url),url)
        if len(links)<80: raise ValueError('too few station timetable entries')
        queue.update((u,'down' if d=='1' else 'up') for u in links)
    visited=set(); records=[]; common=None
    while queue:
        u,d=min(queue); queue.remove((u,d))
        if (u,d) in visited: continue
        visited.add((u,d))
        soup=client.get(u)
        try: rec,coverage,alt=parse_train(soup,u,d)
        except Exception as exc:
            # Log structure only, without reproducing timetable data.
            print('DIAGNOSTIC',u,flush=True)
            for table in soup.find_all('table'):
                rows=[r for r in table.find_all('tr') if r.find_parent('table') is table]
                print('table',table.get('class'),table.get('id'),'rows',len(rows),flush=True)
                for row in rows[:4]:
                    cells=row.find_all(['th','td'],recursive=False)
                    print('row',[(c.name,c.get('class'),c.get('style'),txt(c) if txt(c) in WEEK else re.sub(r'\d','D',txt(c))[:12],[(e.name,e.get('class'),e.get('style')) for e in c.find_all(True)[:4]]) for c in cells[:8]],flush=True)
                for row in rows:
                    cells=row.find_all(['th','td'],recursive=False)
                    if cells and txt(cells[0])=='新横浜':
                        print('station structure',[(c.name,c.get('class'),re.sub(r'\d','D',txt(c))) for c in cells],flush=True)
            print('stylesheets',[a.get('href') for a in soup.select('link[rel=stylesheet]')],flush=True)
            raise RuntimeError(f'Unable to verify train page: {u}: {exc}') from exc
        records.append(rec); common=coverage if common is None else common & coverage
        queue.update((a,d) for a in alt if (a,d) not in visited)
        if len(visited)%100==0: print(f'Verified {len(visited)} train pages',flush=True)
    if not common or today not in common: raise ValueError('current date not covered by all calendars')
    daily={d:{} for d in sorted(common)}
    for r in records:
        for d in set(r['dates']) & common:
            key=(r['direction'],r['name']); item={k:v for k,v in r.items() if k!='dates'}
            if key in daily[d] and daily[d][key]!=item: raise ValueError('conflicting operating variants')
            daily[d][key]=item
    for d,items in daily.items():
        if d>=today and any(sum(r['direction']==direction for r in items.values())<40 for direction in ('up','down')):
            raise ValueError('unexpectedly sparse active-day timetable')
    payload={'days':{d:sorted(items.values(),key=lambda x:(x['stationTime'],x['direction'],x['name'])) for d,items in daily.items()},'updated':dt.datetime.now(JST).isoformat(),'sources':urls}
    salt=os.urandom(16);iv=os.urandom(12);iterations=600000
    key=pbkdf2_hmac('sha256',password.encode(),salt,iterations,32)
    ciphertext=AESGCM(key).encrypt(iv,json.dumps(payload,ensure_ascii=False).encode(),None)
    b64=lambda b:base64.b64encode(b).decode()
    encrypted.write_text(json.dumps({'version':1,'iterations':iterations,'salt':b64(salt),'iv':b64(iv),'data':b64(ciphertext)}))
    meta.write_text(json.dumps({'sources':urls,'coverageStart':min(common),'coverageEnd':max(common),'updated':payload['updated']}))
    print(f'Encrypted timetable created from {len(visited)} verified pages.')

if __name__=='__main__': run()
