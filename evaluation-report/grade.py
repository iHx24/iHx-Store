"""Reproduce mechanical checks on captured results. Does not invoke a translator."""
import json
from pathlib import Path
from check import check
for name, translations in json.loads(Path(__file__).with_name('results.json').read_text()).items():
    results=list(check(translations))
    print(name)
    for field in ('Arabic','numbers','terminology','script','default-off','negation','extra markup'):
        print(field, 'flags:', [n for n,flags in results if field in flags])
    print('no flags:',sum(not flags for _,flags in results))
