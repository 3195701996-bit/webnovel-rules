"""Independent TLS Komga producer for OPDS and home-library device acceptance."""
from contextlib import suppress
from hashlib import sha256
from io import BytesIO
import json
import ipaddress
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import time
from zipfile import ZipFile, ZIP_STORED

from PIL import Image
import requests


def novel():
    out = BytesIO()
    with ZipFile(out, 'w') as z:
        z.writestr('mimetype', 'application/epub+zip', compress_type=ZIP_STORED)
        z.writestr('META-INF/container.xml', '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
            '<rootfiles><rootfile full-path="Book/book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr('Book/book.opf', '<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/" version="3.0" unique-identifier="id">'
            '<metadata><dc:identifier id="id">urn:webnovel:opds:survey</dc:identifier><dc:title>航道测量手记</dc:title>'
            '<dc:creator>测绘组</dc:creator><dc:language>zh</dc:language><meta property="dcterms:modified">2026-12-11T00:00:00Z</meta></metadata>'
            '<manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
            '<item id="one" href="one.xhtml" media-type="application/xhtml+xml"/><item id="two" href="two.xhtml" media-type="application/xhtml+xml"/></manifest>'
            '<spine><itemref idref="one"/><itemref idref="two"/></spine></package>')
        z.writestr('Book/nav.xhtml', '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><head><title>目录</title></head>'
            '<body><nav epub:type="toc"><ol><li><a href="one.xhtml">第1章 观潮</a></li><li><a href="two.xhtml">第2章 水深</a></li></ol></nav></body></html>')
        for name, title, text in [('one','第1章 观潮','清晨记录潮位，校核航道基准。'),('two','第2章 水深','沿岸测线已完成复测，水深数据逐项核对。')]:
            z.writestr(f'Book/{name}.xhtml', f'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>{title}</title></head><body><h1>{title}</h1><p>{text}</p></body></html>')
    return out.getvalue()


class KomgaService:
    def __init__(self, root, jar, java=None, openssl=None, bind="127.0.0.1"):
        address = ipaddress.ip_address(bind)
        local = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
        if address.version != 4 or not (address.is_loopback or any(address in net for net in local)):
            raise ValueError("Bind the isolated producer to one loopback or RFC1918 IPv4 address")
        self.bind = str(address)
        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        marker = self.root / '.owned-opds-fixture'
        if not marker.exists() and any(self.root.iterdir()):
            raise RuntimeError('Use an empty isolated service directory')
        marker.touch(mode=0o600)
        self.jar = Path(jar).resolve(strict=True)
        self.java = java or os.environ.get('WR_TEST_KOMGA_JAVA') or shutil.which('java')
        self.openssl = openssl or shutil.which('openssl')
        self.port = 0
        self.process = None
        self.log = None
        self.email, self.password = 'survey@example.invalid', secrets.token_hex(24)
        self.store_password = secrets.token_hex(24)
        self.ca = self.root / 'authority.pem'
        self.events = []
        self._certificates()
        self._samples()

    def _run(self, *args):
        result=subprocess.run([self.openssl, *args], cwd=self.root, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if result.returncode:
            raise RuntimeError('OpenSSL '+args[0]+' failed: '+result.stderr.decode(errors='replace')[:200])

    def _certificates(self):
        self._run('req','-x509','-newkey','rsa:2048','-noenc','-days','3','-subj','/CN=Webnovel isolated QA authority',
            '-addext','basicConstraints=critical,CA:TRUE','-addext','keyUsage=critical,keyCertSign,cRLSign',
            '-keyout','authority.key','-out','authority.pem')
        self._run('req','-new','-newkey','rsa:2048','-noenc','-subj','/CN=localhost','-keyout','server.key','-out','server.csr')
        (self.root/'server.ext').write_text('basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n'
            f'extendedKeyUsage=serverAuth\nsubjectAltName=DNS:localhost,IP:127.0.0.1,IP:::1,IP:{self.bind}\n')
        self._run('x509','-req','-in','server.csr','-CA','authority.pem','-CAkey','authority.key','-CAcreateserial',
            '-days','3','-extfile','server.ext','-out','server.pem')
        self._run('pkcs12','-export','-in','server.pem','-inkey','server.key','-certfile','authority.pem',
            '-out','server.p12','-passout','pass:'+self.store_password)
        for name in ('authority.key','server.key','server.p12'):
            (self.root/name).chmod(0o600)

    def _samples(self):
        library = self.root/'library'
        folder = library/'海岸交班簿'
        folder.mkdir(parents=True)
        self.files = {}
        for volume in (1,2):
            target = folder/f'第{volume}卷.cbz'
            with ZipFile(target,'w') as z:
                z.writestr('ComicInfo.xml', f'<ComicInfo><Title>海岸交班簿 第{volume}卷</Title><Series>海岸交班簿</Series>'
                    f'<Number>{volume}</Number><Writer>测绘组</Writer><PageCount>3</PageCount><AgeRating>Teen</AgeRating></ComicInfo>')
                for page,color in enumerate(('teal','orange','navy')):
                    out=BytesIO(); Image.new('RGB',(386,570),color).save(out,'PNG')
                    z.writestr(f'{page+1:04d}.png',out.getvalue())
            self.files[target.name] = sha256(target.read_bytes()).hexdigest()
        folder=library/'航道测量手记';folder.mkdir()
        target=folder/'航道测量手记.epub';target.write_bytes(novel())
        self.files[target.name] = sha256(target.read_bytes()).hexdigest()

    def start(self):
        if self.process is not None and self.process.poll() is None:
            raise RuntimeError('Komga already running')
        self.log=(self.root/'komga.log').open('a')
        command=[self.java,'-Xmx448m',f'-Duser.home={self.root}','-jar',str(self.jar),
            f'--server.address={self.bind}',f'--server.port={self.port}',f'--komga.config-dir={self.root/"config"}',
            '--spring.main.banner-mode=off','--server.ssl.enabled=true',f'--server.ssl.key-store=file:{self.root/"server.p12"}',
            '--server.ssl.key-store-type=PKCS12',f'--server.ssl.key-store-password={self.store_password}']
        self.process=subprocess.Popen(command,cwd=self.root,stdout=self.log,stderr=subprocess.STDOUT,
            env={key:os.environ[key] for key in ('PATH','LANG','TZ') if key in os.environ})
        deadline=time.monotonic()+60
        while self.process.poll() is None and time.monotonic()<deadline:
            found=re.findall(r'Tomcat started on port (\d+)',(self.root/'komga.log').read_text(errors='replace'))
            if found:
                self.port=int(found[-1]); self.url=f'https://{self.bind}:{self.port}'
                # Old log records remain after restart. Require the new socket to answer.
                try:
                    reply=self.request('GET','/api/v1/claim')
                    if reply.status_code in (200,401,403,404,405):
                        self.events.append('TLS server ready');return
                except requests.RequestException: pass
            time.sleep(.1)
        self.stop()
        raise RuntimeError(f'Komga failed to start; inspect {self.root/"komga.log"}')

    def request(self, method, path, **options):
        with requests.Session() as session:
            session.trust_env=False
            return session.request(method,self.url+path,verify=str(self.ca),timeout=10,**options)

    def api(self, method, path, **options):
        reply=self.request(method,'/api/'+path,auth=(self.email,self.password),**options)
        reply.raise_for_status()
        return reply.json() if reply.content else None

    def seed(self):
        reply=self.request('POST','/api/v1/claim',headers={'X-Komga-Email':self.email,'X-Komga-Password':self.password})
        reply.raise_for_status()
        self.api('POST','v1/libraries',json={'name':'海岸图册','root':str(self.root/'library')})
        deadline=time.monotonic()+60
        while time.monotonic()<deadline:
            books=self.api('GET','v1/books',params={'size':100})['content']
            if len(books)==3 and all(row.get('media',{}).get('status')=='READY' for row in books):
                self.books=books;break
            time.sleep(.2)
        else:raise RuntimeError('Komga did not index all three originals')
        self.keys=[self.api('POST','v2/users/me/api-keys',json={'comment':f'opds-{index+1}'})['key'] for index in range(2)]
        self.opds=self.url+'/opds/v1.2/catalog'
        reply=self.request('GET','/opds/v1.2/catalog',auth=(self.email,self.password))
        reply.raise_for_status()
        self.write_fixture()

    def write_fixture(self):
        raw=dict(url=self.opds,base_url=self.url,username=self.email,secret=self.password,first=self.keys[0],second=self.keys[1],
                 ca=str(self.ca),files=self.files,books=self.books,pid=self.process.pid,port=self.port)
        p=self.root/'fixture.json'
        with p.open('w') as f:
            os.fchmod(f.fileno(),0o600);json.dump(raw,f,ensure_ascii=False,indent=2)

    def stop(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:self.process.wait(timeout=15)
            except subprocess.TimeoutExpired:self.process.kill();self.process.wait(timeout=5)
            self.events.append('TLS server stopped')
        if self.log is not None:self.log.close();self.log=None


if __name__=='__main__':
    import argparse,sys
    parser=argparse.ArgumentParser()
    parser.add_argument('--root',required=True);parser.add_argument('--jar',required=True);parser.add_argument('--java')
    parser.add_argument('--openssl')
    parser.add_argument('--bind', default='127.0.0.1', help='One local IPv4 interface; never a wildcard address')
    args=parser.parse_args()
    service=KomgaService(args.root,args.jar,args.java,args.openssl,bind=args.bind)
    try:
        print('Starting isolated TLS Komga',flush=True)
        service.start();service.seed()
        print('READY fixture='+str(service.root/'fixture.json'),flush=True)
        for line in sys.stdin:
            command=line.strip()
            if command=='stop':service.stop();print('STOPPED',flush=True)
            elif command=='restart':service.start();print('RESTARTED',flush=True)
            elif command=='quit':break
    finally:service.stop()
