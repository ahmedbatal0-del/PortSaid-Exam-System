# معايرة عتبات OMR – مجموعة CALIBRATION فقط

## الغرض والنطاق
تنتج الأداة شبكة مقارنة لعتبات قراءة الفقاعات باستخدام صور FIELD ممسوحة ومحاذاة مسبقًا، مع مرجع بشري مستقل للعلامات. الأداة لا تختار أفضل عتبة تلقائيًا، ولا تغيّر قيم محرك الإنتاج، ولا تقرأ مجموعة TEST.

## ما الذي تقارنه؟
- `dark_pixel_threshold`: حد شدة البكسل الذي يعد داكنًا.
- `mark_ratio_min`: أقل نسبة بكسلات داكنة لاعتبار الاختيار مظللًا.
- `min_margin`: أقل فارق بين أعلى اختيار وثاني أعلى اختيار قبل إصدار ANSWER بدل REVIEW.
- `preprocessing`: مقارنة الصورة الأصلية grayscale بمسار CLAHE تجريبي؛ لا يتم اعتماد CLAHE تلقائيًا.

القيم الافتراضية شبكة استكشافية فقط وليست قيمًا معتمدة:
- dark threshold: 130, 150, 170, 190, 210, 230
- mark ratio: 0.08, 0.12, 0.16, 0.20, 0.24, 0.28, 0.32
- margin: 0.02, 0.04, 0.06, 0.08, 0.10, 0.12
- preprocessing: raw وCLAHE (clipLimit=2.0، tileGridSize=(8,8)) للمقارنة الاستكشافية.
- إجمالي المرشحين الافتراضي: 504 تركيبة (252 لكل مسار معالجة).

## المدخلات المطلوبة
1. Manifest صحيح وفق `validate_field_manifest.py` ويحتوي FIELD فقط، مع تقسيم CALIBRATION/TEST على مستوى `group_split_key`.
2. CSV للمرجع البشري المستقل، بالأعمدة المسموح بها فقط:
   `sheet_id,question_no,reference_status,reference_answer,reference_marked_options,option_labels,dataset_type`، مع `split` اختياري. ترفض الأداة أي عمود إضافي، بما في ذلك أعمدة الهوية.
3. مجلد آمن محلي للصور المحاذاة مسبقًا، باسم `{sheet_id}.png` أو `.tif` أو `.jpg`.
4. ملف layout JSON معتمد المراجعة يطابق قالبًا واحدًا وإصدارًا واحدًا في مجموعة المعايرة.

يجب أن تغطي المراجع جميع أسئلة القالب لكل ورقة معايرة. تُقبل حالات ANSWER وBLANK وMULTIPLE وREVIEW؛ صفوف المرجع REVIEW تستبعد من حساب التطابق ومصفوفة الاختيارات لأنها غير محسومة بشريًا.

## التشغيل
احتفظ بالصور والمرجع البشري في مساحة تخزين جامعية مصرح بها، ولا تضعهما في GitHub:

```bash
python -m tools.omr.calibrate_thresholds \
  --manifest /secure/university/field_manifest.csv \
  --references /secure/university/reference_marks.csv \
  --scans-dir /secure/university/aligned_scans \
  --layout /secure/university/approved_template_layout.json \
  --out /secure/university/calibration_report
```

لتغيير شبكة المرشحين صراحة، أو قصر المقارنة على الصورة الأصلية فقط:

```bash
python -m tools.omr.calibrate_thresholds \
  --manifest /secure/university/field_manifest.csv \
  --references /secure/university/reference_marks.csv \
  --scans-dir /secure/university/aligned_scans \
  --layout /secure/university/approved_template_layout.json \
  --dark-thresholds 140,160,180,200 \
  --mark-ratios 0.10,0.15,0.20,0.25 \
  --margins 0.03,0.06,0.09 \
  --preprocessing raw,clahe \
  --out /secure/university/calibration_report
```

## المخرجات
- `calibration_candidate_grid.csv`: أداء كل تركيبة معالجة/عتبات على مستوى السؤال والاختيار.
- `calibration_summary.json`: عدد الأوراق والأسئلة، نطاق الشبكة والقيود.

المقاييس تتضمن question exact match، ومعدل الخطأ، ومعدل الإحالة إلى REVIEW، والحساسية والنوعية والدقة وF1 ومعدل الإيجابيات الكاذبة على مستوى الاختيار.

## ضوابط منهجية إلزامية
- تتحقق الأداة من manifest وتختار صفوف CALIBRATION فقط؛ ولا تفتح صور TEST أو تحسب أداءها.
- ترفض بيانات SYNTHETIC، والمراجع الخاصة بورقة خارج مجموعة CALIBRATION، والـsplit المعلن TEST.
- تتطلب إصدار قالب واحدًا في تشغيل المعايرة؛ لا تخلط قوالب أو إصدارات.
- يجب أن تكون الصور محاذاة مسبقًا إلى القالب الصحيح. الأداة لا تعيد التسجيل ولا تخفي فشل المحاذاة.
- لا تستخدم مفتاح الإجابة الأكاديمي بوصفه مرجعًا لعلامات الطالب؛ المرجع هو تحكيم مستقل لما يظهر على الورقة.
- لا تختَر المرشح الأعلى دقة وحدها؛ يجب وضع سياسة مخاطر مسبقة توازن بين القراءة الخاطئة الصامتة والإحالة للمراجعة.
- لا تُفتح مجموعة TEST إلا بعد تثبيت المرشح والسياسة دون أي تعديل، وبإجراء تحقق مستقل موثق.
- لا يُعد هذا الإجراء معايرة احتمالية لقيمة confidence؛ تظل قيمة margin إشارة heuristic.
- لا تعتمد الأداة عتبات تشغيل ولا تعدل إعدادات `engine.py`. لا يوجد أي اعتماد إنتاجي أو نشر درجات.

## القيود الحالية
- يتطلب الإصدار الحالي صورًا محاذاة مسبقًا وملف layout واحدًا؛ لا يدعم بعد مجموعات قوالب متعددة في تشغيل واحد.
- لا يحسب فواصل ثقة أو حجم عينة كافيًا تلقائيًا. يلزم تصميم عينة مستقل ومناسب قبل الاستدلال.
- يجب الاحتفاظ بسجل مصدر الصورة وإعدادات الماسح والتحكيم البشري وفق بروتوكول الجامعة.
