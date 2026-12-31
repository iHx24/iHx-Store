"""Check the eight translations on stdin (one per line). No model or network required."""
import re
import sys
from pathlib import Path
import json
cases = json.loads(Path(__file__).with_name("inputs.json").read_text())
glossary = json.loads(Path(__file__).with_name("glossary.json").read_text())

terms = [
    ("BattLab", "سجل"),
    ("Feather", "iOS", "مكتب"),
    ("SideInstaller", "مصدر", "تطبيق", "عرض"),
    ("دخول", "تجريب"),
    ("احتياط",),
    ("164", glossary["build"].removeprefix("ال")),
    ("مؤقت",),
    ("iOS", "ملف", "اختصار"),
]
def digits(s):
    s = s.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬","0123456789.,"))
    return sorted(re.findall(r"\d+(?:\.\d+)*",re.sub(r"(?<=\d),(?=\d{3}\b)", "",s)))
def check(lines):
    if len(lines)!=len(cases): raise ValueError("Expected eight translations")
    for i,(src,dst,keys) in enumerate(zip(cases,lines,terms),1):
        clean=re.sub("[ً-ٟـ]","",dst)
        flags=[]
        if re.search("[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\u0400-\u04ff]",dst):flags.append("script")
        if not re.search("[ء-ي]",clean):flags.append("Arabic")
        if digits(src)!=digits(clean):flags.append("numbers")
        if any(term not in clean and not (term == "عرض" and "رسم" in clean) for term in keys):flags.append("terminology")
        if i == 7 and not re.search("معطل|إيقاف|متوقف|غير مفع",clean):
            flags.append("default-off")
        if i == 5 and not re.search("لا (?:تحذف|يحذف)|دون حذف",clean):
            flags.append("negation")
        if re.search("https?://|<[^>]+>",clean):flags.append("extra markup")
        yield i,flags
if __name__=="__main__":
    for number,flags in check(sys.stdin.read().splitlines()):
        print(number,flags or "OK")
