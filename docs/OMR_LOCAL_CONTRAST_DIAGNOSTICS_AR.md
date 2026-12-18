# تشخيص التباين المحلي لصور OMR

أضيفت أداة `tools/omr/local_contrast_diagnostics.py` لمقارنة خصائص منطقة الفقاعة الداخلية قبل وبعد تطبيق CLAHE (Contrast Limited Adaptive Histogram Equalization).

## المخرجات
لكل اختيار:
- متوسط شدة الإضاءة والانحراف المعياري للصورة الأصلية.
- نسبة البكسلات الداكنة في الصورة الأصلية.
- متوسط الإضاءة والانحراف المعياري ونسبة البكسلات الداكنة بعد CLAHE.

## التشغيل
```bash
python -m tools.omr.local_contrast_diagnostics \
  --image reports/omr/synthetic-mixed/synthetic_mixed_cases.png \
  --layout reports/omr/synthetic-mixed/synthetic_layout.json \
  --out reports/omr/synthetic-mixed/local_contrast.csv
```

## حدود الاستخدام
- هذه أداة تشخيصية لا تصدر إجابات أو حالات ANSWER/BLANK/MULTIPLE.
- لا تستخدم مخرجات CLAHE في محرك الإنتاج ولا تغيّر العتبات الافتراضية.
- قد يضخم CLAHE ضوضاء الورق وآثار الطباعة والمحو؛ لذلك لا تعني زيادة الإشارة تحسنًا في صحة التصنيف.
- لا تُعتمد أي معالجة قبل معايرتها على مجموعة FIELD مستقلة ذات مرجع بشري، مع إبقاء مجموعة اختبار محجوزة لم تُستخدم في الضبط.
- لا تُدمج نتائج SYNTHETIC وFIELD في مقياس أداء واحد.
