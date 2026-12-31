"""Arabic editorial benchmark. Public test strings only. No publishing."""
import hashlib, json, sys, time, subprocess, resource, urllib.request as net
from pathlib import Path
models = {
 'qwen4':('Qwen/Qwen3-4B-GGUF','bc640142c66e1fdd12af0bd68f40445458f3869b','Qwen3-4B-Q4_K_M.gguf','7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5'),
 'qwen8':('Qwen/Qwen3-8B-GGUF','7c41481f57cb95916b40956ab2f0b139b296d974','Qwen3-8B-Q4_K_M.gguf','d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785'),
 'gemma':('mradermacher/translategemma-4b-it-GGUF','d37868f759d2f817a43d28dd80cf9f982ffa62fd','translategemma-4b-it.Q4_K_M.gguf','81200d03e843d2ec1ece6eeafe7d13cb6e5211e1fcd336ade55790b683a08330')}
cases=[
'BattLab reads daily analytics logs on your device. It does not modify them or send them to a server.',
'Feather 2.10.1 adds an update checker to the library and shows the minimum iOS version in app details.',
'SideInstaller 2.7.4 fixes a freeze when opening a source with about 11,000 apps. Only visible rows are now rendered.',
'This preview addresses sign-in error 503. It may not resolve all connection issues.',
'Back up your settings before updating. Restoring a backup replaces existing preferences, but does not delete your photos.',
'No release notes were provided for build 164.',
'The cache cleaner skips files smaller than 10 MB. The feature is off by default.',
'Shortcuts require iOS 16 or later. On iOS 15, you can still browse files.']
guide='Translate the following app text into clear Modern Standard Arabic. Preserve Latin product names, digits, versions, limits, warnings and negation. Use مصدر for source, إصدار for version, نسخة احتياطية for backup, ذاكرة التخزين المؤقت for cache and تسجيل الدخول for sign-in. Output the translation only.'
def call(path,data=None):
 req=net.Request('http://127.0.0.1:8961/'+path,None if data is None else json.dumps(data).encode(),{'Content-Type':'application/json'})
 return json.load(net.urlopen(req,timeout=180))
def run(name):
 start=time.monotonic()
 if name=='copilot':
  p=subprocess.run(['copilot','-s','-p',guide+' Return one numbered translation per input line.\n'+'\n'.join(f'{i+1}. {c}' for i,c in enumerate(cases))],text=True,capture_output=True,timeout=180)
  if p.returncode:
   print('Copilot unavailable',p.returncode,' '.join(w for w in p.stderr.split() if w.lower() in ['unauthorized','forbidden','401','403','credits','quota','permission','authentication','failed','error','subscription','token','not','allowed']))
   sys.exit(1)
  print('RESULT',json.dumps(p.stdout,ensure_ascii=False),round(time.monotonic()-start,2));return
 repo,rev,file,sha=models[name]
 weights=Path(name+'.gguf')
 if not weights.exists():
  subprocess.run(['curl','-fLsS','--retry','2','--max-time','420','-o',str(weights),'https://huggingface.co/'+repo+'/resolve/'+rev+'/'+file],check=True)
 with weights.open('rb') as f:
  if hashlib.file_digest(f,'sha256').hexdigest()!=sha:raise ValueError('digest mismatch')
 print('Validated',name,'after',round(time.monotonic()-start,2),flush=True)
 proc=subprocess.Popen(['./llama-server','-m',str(weights),'-t','4','-tb','4','-c','2048','-np','1','--port','8961','--host','127.0.0.1','--no-webui'],stderr=open('server.log','w'))
 try:
  for _ in range(100):
   if proc.poll()!=None:raise RuntimeError(Path('server.log').read_text()[-600:])
   try:call('health');break
   except OSError:time.sleep(1)
  tick=time.monotonic()
  for i,x in enumerate(cases):
   if name=='gemma':
    prompt='<start_of_turn>user\nYou are a professional English (en) to Arabic (ar) translator. Your goal is to accurately convey the meaning and nuances of the original English text while adhering to Arabic grammar, vocabulary, and cultural sensitivities.\nProduce only the Arabic translation, without any additional explanations or commentary. Please translate the following English text into Arabic:\n\n\n'+x+'<end_of_turn>\n<start_of_turn>model\n'
   else:prompt='<|im_start|>user\n'+guide+'\n'+x+'<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n'
   r=call('completion',dict(prompt=prompt,temperature=0,n_predict=155,stop=['<end_of_turn>','<|im_end|>'],seed=42))
   print('RESULT',i+1,json.dumps(r['content'].strip(),ensure_ascii=False),flush=True)
  print('SECONDS',round(time.monotonic()-tick,2))
 finally:
  proc.terminate();proc.wait(timeout=30)
 print('RSS_KIB',resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
if __name__=='__main__':run(sys.argv[1])
