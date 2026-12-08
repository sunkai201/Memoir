from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from pathlib import Path
import os,secrets,json,re,sqlite3,socket,shutil
from datetime import datetime, timezone
from urllib.parse import urlsplit,parse_qs
from http.cookies import SimpleCookie
os.chdir(Path(__file__).resolve().parent)
token=secrets.token_urlsafe(20)
with sqlite3.connect('memories.db') as c:
 c.execute('CREATE TABLE IF NOT EXISTS entries (id INTEGER PRIMARY KEY, bucket TEXT, value TEXT)')
import hashlib,tempfile
MIME={'jpg':'image/jpeg','png':'image/png','webp':'image/webp','mp4':'video/mp4','webm':'video/webm'}
with sqlite3.connect('memories.db') as c:
 c.execute('CREATE TABLE IF NOT EXISTS album_uploads (key TEXT PRIMARY KEY,ext TEXT NOT NULL)')
def album_item(key,ext):
 return dict(key=key,url='media/'+key+'.'+ext,video=ext in ('mp4','webm'))
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def send(self,status,data=b'',mime='text/plain',extra=()):
  self.send_response(status);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store')
  for k,v in extra:self.send_header(k,v)
  self.end_headers();self.wfile.write(data)
 def allowed(self):
  cookies=SimpleCookie(self.headers.get('Cookie',''))
  return 'invite' in cookies and secrets.compare_digest(cookies['invite'].value,token)
 def do_GET(self):
  url=urlsplit(self.path)
  if parse_qs(url.query).get('invite')==[token]:
   return self.send(303,extra=[('Location','/'),('Set-Cookie','invite='+token+'; HttpOnly; SameSite=Strict; Path=/')])
  if not self.allowed():return self.send(403,b'Open the invitation link from the host.')
  if url.path=='/album-uploads':
   with sqlite3.connect('memories.db') as c:items=[album_item(k,e) for k,e in c.execute('SELECT key,ext FROM album_uploads ORDER BY rowid')]
   return self.send(200,json.dumps(items).encode(),'application/json')
  if re.fullmatch(r'/media/[0-9a-f]{64}(?:_t)?\.(?:jpg|png|webp|mp4|webm)',url.path):
   file=Path(url.path[1:])
   if not file.is_file():return self.send(404)
   size=file.stat().st_size;head=self.headers.get('Range');begin,end=0,size-1
   if head:
    match=re.fullmatch(r'bytes=(\d+)-(\d*)',head)
    if not match:return self.send(416,extra=[('Content-Range','bytes */'+str(size))])
    begin=int(match[1]);end=min(end,int(match[2])) if match[2] else end
    if begin>end:return self.send(416,extra=[('Content-Range','bytes */'+str(size))])
   self.send_response(206 if head else 200);self.send_header('Accept-Ranges','bytes');self.send_header('Cache-Control','private, max-age=86400')
   self.send_header('Content-Type',MIME[file.suffix[1:]])
   remaining=end-begin+1;self.send_header('Content-Length',str(remaining))
   if head:self.send_header('Content-Range',f'bytes {begin}-{end}/{size}')
   self.end_headers()
   with file.open('rb') as source:
    source.seek(begin)
    try:
     while remaining:
      buf=source.read(min(65536,remaining))
      if not buf:break
      self.wfile.write(buf);remaining-=len(buf)
    except (ConnectionResetError,BrokenPipeError,ConnectionAbortedError):pass
   return
  if url.path in ('/assets/group-placeholder.svg','/assets/avatar-placeholder.svg'):
   return self.send(200,Path(url.path[1:]).read_bytes(),'image/svg+xml')
  if url.path=='/':return self.send(200,Path('Class_Memoir.html').read_bytes(),'text/html; charset=utf-8')
  if url.path=='/mode':return self.send(200,b'{"shared":true}','application/json')
  if not re.fullmatch(r'/api/(comments-[a-f0-9]{64}|notes|(?:photos|contact)-[0-9]{1,2})',url.path):return self.send(404)
  with sqlite3.connect('memories.db') as c:values=[json.loads(x[0]) for x in c.execute('SELECT value FROM entries WHERE bucket=? ORDER BY id',(url.path,))]
  self.send(200,json.dumps(values).encode(),'application/json')
 def do_POST(self):
  if not self.allowed():return self.send(403)
  if self.path=='/album-uploads':
   try:n=int(self.headers.get('Content-Length',''))
   except ValueError:return self.send(400)
   if not 0<n<=256*1024*1024:return self.send(413)
   mime=self.headers.get('Content-Type','');ext=next((e for e,m in MIME.items() if m==mime),None)
   if not ext:return self.send(415)
   Path('media').mkdir(exist_ok=True)
   tmp=None
   try:
    with tempfile.NamedTemporaryFile(dir='media',delete=False) as f:
     tmp=Path(f.name);digest=hashlib.sha256();remaining=n;header=b''
     while remaining:
      block=self.rfile.read(min(65536,remaining))
      if not block:return self.send(400)
      header=(header+block[:16])[:16];digest.update(block);f.write(block);remaining-=len(block)
    valid={'jpg':header.startswith(bytes.fromhex('ffd8ff')),'png':header.startswith(bytes.fromhex('89504e470d0a1a0a')),'webp':header.startswith(b'RIFF') and header[8:12]==b'WEBP','mp4':header[4:8]==b'ftyp','webm':header.startswith(bytes.fromhex('1a45dfa3'))}
    if not valid[ext]:return self.send(415)
    key=digest.hexdigest();target=Path('media')/(key+'.'+ext)
    if not target.exists():os.replace(tmp,target)
    with sqlite3.connect('memories.db') as c:c.execute('INSERT OR IGNORE INTO album_uploads VALUES (?,?)',(key,ext))
    return self.send(200,json.dumps(album_item(key,ext)).encode(),'application/json')
   finally:
    if tmp:tmp.unlink(missing_ok=True)
  if self.path=='/media-key':
   import hashlib
   try:n=int(self.headers['Content-Length'])
   except (ValueError,TypeError):return self.send(400)
   if not 0<n<=32*1024*1024:return self.send(413)
   key=hashlib.sha256(self.rfile.read(n)).hexdigest()
   return self.send(200,json.dumps({'key':key}).encode(),'application/json')
  if not re.fullmatch(r'/api/(comments-[a-f0-9]{64}|notes|(?:photos|contact)-[0-9]{1,2})',self.path):return self.send(404)
  try:
   n=int(self.headers['Content-Length'])
   if not 0<n<=32*1024*1024:return self.send(413)
   values=json.loads(self.rfile.read(n))
   if not isinstance(values,list) or len(values)!=1:raise ValueError()
   v=values[0]
   if '/comments-' in self.path:
    if not isinstance(v,dict) or not isinstance(v.get('name'),str) or not 0<len(v['name'])<=50 or not isinstance(v.get('text'),str) or not 0<len(v['text'].strip())<=500:raise ValueError()
    v={'name':v['name'],'text':v['text'].strip(),'time':datetime.now(timezone.utc).isoformat()}
   elif self.path.endswith('/notes'):
    if not isinstance(v,dict) or not all(isinstance(v.get(k),str) for k in ('msg','author')) or not all(type(v.get(k)) in (int,float) for k in ('x','y')):raise ValueError()
   elif not isinstance(v,str):raise ValueError()
   elif '/photos-' in self.path and not v.startswith('data:image/'):raise ValueError()
  except (ValueError,TypeError):return self.send(400)
  with sqlite3.connect('memories.db') as c:c.execute('INSERT INTO entries(bucket,value) VALUES (?,?)',(self.path,json.dumps(v)))
  self.send(200,b'{}','application/json')
if __name__=='__main__':
 server=ThreadingHTTPServer(('127.0.0.1',8765),Handler)
 print('Local: http://localhost:8765/?invite='+token)
 print('Same Wi-Fi: http://'+socket.gethostbyname(socket.gethostname())+':8765/?invite='+token,flush=True)
 server.serve_forever()

