# iHx-Store

[لوحة المتابعة](https://ihx24.github.io/iHx-Store/) · [سجل الفحوصات والتشغيل اليدوي](https://github.com/iHx24/iHx-Store/actions/workflows/sync.yml)

أضف هذا الرابط في Sources داخل AltStore Classic.

```text
https://raw.githubusercontent.com/iHx24/iHx-Store/main/docs/source.json
```

تُفحص إصدارات الناشرين في 08:15 و20:15 بتوقيت الرياض. يستطيع صاحب صلاحية الكتابة اختيار Run workflow على main. يمكن حفظ رابط التشغيل على الشاشة الرئيسية للآيفون. لا تضع مفاتيح وصول في الروابط. قد توقف GitHub الجداول بعد 60 يومًا من خمول المستودع العام.

يقرأ الفحص أرقام الإصدار والبناء من الحزم ويطابق بصماتها مع بيانات GitHub. الحزم تبقى لدى الناشرين. تُعلّق التغييرات في الصلاحيات أو هوية الحزمة وإعادة استخدام الإصدار والبناء حتى المراجعة، وتبقى البيانات السابقة منشورة. تُحفظ آخر أربعة إصدارات مدرجة لكل تطبيق، ويحتفظ Git بتاريخ التغييرات. لاستعادة بيانات سابقة راجع الفروق واستعد ملف السورس من آخر التزام سليم ثم شغّل الاختبارات.

تطبيقات الطرف الثالث قد تستخدم معرّفات التطبيقات الأصلية. تحقق من حساب الناشر والخصوصية قبل التثبيت. قد تختلف صلاحيات التوقيع حسب الحساب. المطابقة مع بيانات الإصدار لا تعني إجراء تدقيق أمني أو اختبار على جهاز فعلي. يعرض قسم المتابعة وسوم الإصدارات فقط. تتم متابعة رابط LCSign الرسمي دون تخزين روابط مؤقتة.

## Development

Python 3.11+ and curl. Run `python3 tests.py` offline, `python3 sync.py` for refresh and `python3 sync.py verify` after publishing. No Apple credentials are used. Public read access, maintainer-only updates. A workflow push uses a repository-scoped token. Pages is served from docs.
