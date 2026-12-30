"""iHx-Store | Only fixed publishers, no executable content is run."""
import concurrent.futures as futures
import datetime as dt
import hashlib, json, os, plistlib, re, subprocess, sys, tempfile, time, zipfile
from pathlib import Path
from urllib.parse import urlsplit

ROOT='https://raw.githubusercontent.com/iHx24/iHx-Store/main/docs/'
RAW='https://raw.githubusercontent.com/'
SITE='https://ihx24.github.io/iHx-Store/'
API='https://api.github.com/repos/'
OUT=Path('docs')
APPS={
 'BattLab':('huami1314/BattLab','com.huami.battlab',r'BattLab_[0-9.]+\.ipa','main/Sources/Assets.xcassets/AppIcon.appiconset/icon-1024.png','قراءة تقارير البطارية المحلية ومتابعة صحتها ودورات الشحن.','Battery diagnostics from local analytics.'),
 'Feather':('claration/feather','thewonderofyou.Feather',r'Feather\.ipa','main/Feather/Resources/Assets.xcassets/AppIcon.appiconset/feather.png','تنظيم التطبيقات ومصادرها وإدارة التوقيع على الجهاز.','On-device signing and source management.'),
 'NeoFreeBird':('NeoFreeBird/app','com.atebits.Tweetie2',r'NeoFreeBird-sideloaded-Twitter_[0-9._]+\.ipa','v7/resources/icon_rounded.png','واجهة تويتر التقليدية. نسخة معدلة من طرف ثالث، تشترك مع X في معرّف التطبيق.','Twitter branding. Third-party build using the X identifier.'),
 'RXTikTok':('RXTikTok/rxtiktok.github.io','com.zhiliaoapp.musically',r'RXTikTok-v[0-9.]+-[0-9.]+\.ipa','main/icons/RXLogo.jpg','نسخة معدلة من طرف ثالث. تتطلب بعض المزايا ترخيص المطور.','Third-party modification. Licensing may apply.')
}
# Only release labels for entries outside the installation catalog.
WATCH={'WQ Files':'kolbicz/WQFiles','Cyanide Terminus':'kolbicz/Cyanide-terminus','SideInstaller':'FrizzleM/SideInstaller','Samae':'Mikasa-san/Samae','iPadn':'mengangs/ipadn','FilzaJailed27':'34306/FilzaJailed27','Lara-F2':'Ping-2o/lara-f2','LocalDevVPN':'jkcoxson/LocalDevVPN','Jinsb':'34306/jinsb','Penumbra':'Mariaax/penumbra'}
def require(ok,msg):
    if not ok: raise ValueError(msg)
def request(url,dest=None):
    cmd=['curl','--proto','=https','--proto-redir','=https','--max-redirs','4','-fsSL','--retry','1','--max-time','240' if dest else '28','--max-filesize','850000000' if dest else '18000000']
    if dest: cmd+=['-o',str(dest),'-w','%{url_effective}']
    result=subprocess.check_output(cmd+[url],stderr=subprocess.DEVNULL)
    if dest:
        require(urlsplit(result.decode()).hostname in ('github.com','release-assets.githubusercontent.com','objects.githubusercontent.com'),'unexpected host')
    else: return result
def release(repo):
    if repo=='RXTikTok/rxtiktok.github.io':
        version=json.loads(request(RAW+repo+'/main/source.json'))['apps'][0]['version']
        require(re.fullmatch('[0-9.]+',version),'invalid tag')
        return json.loads(request(API+repo+'/releases/tags/'+version))
    return json.loads(request(API+repo+'/releases/latest'))
def label(s):
    require(re.fullmatch('[a-zA-Z0-9._+ -]{1,64}',s),'invalid label')
    return s
def asset(name,d):
    repo,bid,pattern,*_=APPS[name]
    require(not d['draft'] and not d['prerelease'],'not stable')
    tag=label(d['tag_name'])
    item,=[x for x in d['assets'] if re.fullmatch(pattern,x['name'])]
    url='https://github.com/'+repo+'/releases/download/'+tag+'/'+item['name']
    require(item['browser_download_url']==url and item['state']=='uploaded','asset mismatch')
    require(re.fullmatch('sha256:[0-9a-f]{64}',item['digest'] or ''),'missing digest')
    return item,tag
def inspect_ipa(path,bid,item):
    require(path.stat().st_size==item['size'],'size mismatch')
    with path.open('rb') as f: digest=hashlib.file_digest(f,'sha256').hexdigest()
    require('sha256:'+digest==item['digest'],'digest mismatch')
    with zipfile.ZipFile(path) as z:
        files=z.namelist()
        require(len(files)==len(set(files)) and not any('..' in f.split('/') or f.startswith('/') for f in files),'unsafe archive')
        info,=[f for f in files if re.fullmatch(r'Payload/[^/]+\.app/Info.plist',f)]
        perms=set()
        privacy={}
        for f in [info]+[j for j in files if re.fullmatch(r'Payload/[^/]+\.app/PlugIns/[^/]+\.appex/Info.plist',j)]:
            require(z.getinfo(f).file_size<2000000,'plist size')
            p=plistlib.loads(z.read(f))
            if f==info: main=p
            privacy.update({k:v for k,v in p.items() if k.startswith('NS') and k.endswith('UsageDescription') and isinstance(v,str)})
            exe=f[:-10]+p['CFBundleExecutable']
            require(z.getinfo(exe).file_size<750000000,'executable size')
            data=z.read(exe)
            for match in re.finditer(b'\xfa\xde\x71\x71',data):
                i=match.start()
                n=int.from_bytes(data[i+4:i+8],'big')
                if 8<n<500000 and data[i+8:i+9]==b'<':
                    perms.update(plistlib.loads(data[i+8:i+n]).keys())
            del data
    require(main['CFBundleIdentifier']==bid,'bundle mismatch')
    perms-={'application-identifier','com.apple.developer.team-identifier','get-task-allow'}
    return main,dict(entitlements=sorted(perms),privacy=privacy)
def build(name,d,old=None,local=None):
    repo,bid,pattern,icon,ar,en=APPS[name]
    item,tag=asset(name,d)
    history=old['versions'] if old else []
    if old and history[0]['sha256']==item['digest'][7:] and history[0]['downloadURL']==item['browser_download_url']: return old
    with tempfile.TemporaryDirectory() as tmp:
        path=local or Path(tmp)/'package'
        if not local: request(item['browser_download_url'],path)
        p,permissions=inspect_ipa(path,bid,item)
    version=label(p['CFBundleShortVersionString'])
    build=label(str(p['CFBundleVersion']))
    require(not any((x['version'],x['buildVersion'])==(version,build) for x in history),'reused version')
    if old:
        require(permissions==old['appPermissions'],'permission change')
        require(item['created_at']>history[0]['date'],'older release')
    display=tag.removeprefix('v')
    v=dict(version=version,buildVersion=build,marketingVersion=display if version==display else display+' ('+version+')',date=item['created_at'],downloadURL=item['browser_download_url'],size=item['size'],sha256=item['digest'][7:],minOSVersion=p['MinimumOSVersion'],localizedDescription=name+' '+display+' · '+ar)
    return dict(name=name,bundleIdentifier=bid,developerName=repo.split('/')[0],iconURL=RAW+repo+'/'+icon,localizedDescription=ar+'\n'+en,subtitle=ar.split('.')[0],versions=[v]+history[:3],appPermissions=permissions)
def source(apps):
    return dict(name='iHx-Store',identifier='io.github.ihx24.ihxstore',subtitle='تطبيقات مختارة من مصادرها الأصلية',description='بيانات الحزم من ملفاتها الأصلية. التحميل من ناشر كل مشروع.',website=SITE,iconURL=ROOT+'icon.png',headerURL=ROOT+'banner.png',tintColor='#20E3C2',featuredApps=[a['bundleIdentifier'] for a in apps],apps=apps,news=[])
def validate(s):
    require(s==source(s['apps']) and list(APPS)==[a['name'] for a in s['apps']],'catalog mismatch')
    ids=set()
    for a in s['apps']:
        repo,bid,pattern,*_=APPS[a['name']]
        require(bid not in ids and bid==a['bundleIdentifier'],'identity')
        ids.add(bid)
        require(a['versions'] and a['appPermissions'].keys()>={'entitlements','privacy'},'incomplete')
        seen=set()
        for v in a['versions']:
            require(re.fullmatch('https://github.com/'+re.escape(repo)+'/releases/download/[a-zA-Z0-9._+-]+/'+pattern,v['downloadURL']),'url')
            key=label(v['version']),label(v['buildVersion'])
            require(key not in seen and v['size']>0 and re.fullmatch('[a-f0-9]{64}',v['sha256']),'version')
            seen.add(key)
            dt.datetime.fromisoformat(v['date'])
def write(file,data):
    path=OUT/file
    raw=json.dumps(data,ensure_ascii=False,indent=2)+'\n'
    if not path.exists() or path.read_text()!=raw:
        tmp=path.with_suffix('.tmp')
        tmp.write_text(raw)
        tmp.replace(path)
def watch(name):
    try:
        items=json.loads(request(API+WATCH[name]+'/releases?per_page=5'))
        return next((label(i['tag_name']) for i in items if not i['draft']),'—')
    except Exception: return None
def run():
    old=json.loads((OUT/'source.json').read_text())
    validate(old)
    prev=json.loads((OUT/'status.json').read_text())
    apps=[]; issues=[]
    with futures.ThreadPoolExecutor(4) as pool:
        jobs={k:pool.submit(watch,k) for k in WATCH}
        for a in old['apps']:
            name=a['name']
            try: apps.append(build(name,release(APPS[name][0]),a))
            except Exception as err:
                print('Review:',name,type(err).__name__)
                issues.append(name); apps.append(a)
        status={}
        for k,j in jobs.items():
            val=j.result()
            if not val: issues.append(k)
            status[k]=val or prev['watch'].get(k,'—')
    try:
        require(b'https://res.lcsignx.com/LCSign.ipa' in request('https://www.sign.lc/'),'link changed')
    except Exception: issues.append('LCSign')
    status['LCSign']='—'
    s=source(apps);validate(s)
    write('source.json',s)
    write('status.json',dict(checked=dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),watch=status,issues=issues,history=([dict(checked=prev['checked'],issues=prev['issues'])]+prev.get('history',[]))[:14]))
    print('Checked 15 projects. Issues:',issues)
def verify():
    expected=json.loads((OUT/'source.json').read_text());validate(expected)
    for i in range(5):
        try:
            actual=json.loads(request(ROOT+'source.json?rev='+os.getenv('GITHUB_RUN_ID','local')+str(i)))
            validate(actual)
            if actual==expected: return print('Verified public catalog')
        except Exception: pass
        time.sleep(12)
    raise ValueError('Remote verification failed')
if __name__=='__main__': verify() if sys.argv[1:]==['verify'] else run()
