# محرك OMR الأولي – طريقة التشغيل والقيود

## ما الذي يفعله؟
يقرأ درجات الحبر داخل مناطق (ROIs) محددة مسبقًا لكل اختيار، ثم يصنف السؤال إلى ANSWER أو BLANK أو MULTIPLE أو REVIEW. ينتج CSV يمكن تمريره إلى أداة التقييم.

## تسجيل الصفحة قبل قراءة الفقاعات
أصبح بالإمكان طلب المحاذاة صراحة باستخدام `--register`. يستخدم المكوّن أربعة ROIs لعلامات Fiducial وموضع QR الهندسي من التخطيط، ثم يحسب Homography ويحوّل الصورة إلى أبعاد الصفحة المحددة. عند فشل التسجيل، لا يحاول المحرك قراءة الفقاعات؛ بل يخرج كل أسئلة الورقة بحالة REVIEW وسبب المراجعة.

مثال:
```bash
python tools/omr/engine.py --image path/to/scan.png --layout path/to/layout.json --sheet-id SYN-001 --out reports/omr/predictions.csv --register --dpi 300 --registered-out reports/omr/aligned.png
```

يتطلب هذا المسار layout يحتوي page.width_mm وpage.height_mm وأربع علامات fiducials وidentity.qr_roi. يجب أن تتطابق هذه البيانات مع القالب المعتمد. لا تفترض أن مجرد وجود QR يعني صحة هوية الطالب؛ هذه مسؤولية تحقق مستقلة.

## ما الذي لا يفعله بعد؟
- لا يقرأ محتوى QR ولا يتحقق من ربطه بسجل الطالب.
- لا يحدد إصدار القالب من الصورة وحدها ولا يتحقق من hash القالب في مسار التسجيل المستقل.
- لا يعاير العتبات تلقائيًا ولا يضمن أن قيمة confidence احتمال إحصائي.
- لا يربط النتيجة بقاعدة البيانات أو ينشر درجات.

المحاذاة ما زالت نموذجًا أوليًا يحتاج معايرة على صور ماسحات الجامعة. لا تستخدمه على أوراق امتحانات فعلية في هذه المرحلة.

## ملف التخطيط layout.json
كل ROI مستطيل نسبي [x,y,width,height] بين 0 و1، ومقاسه نسبة إلى أبعاد الصورة. يجب أن يغطي المساحة الداخلية المعبأة للفقاعة، لا الإطار الأسود المطبوع. لا يوجد layout رسمي مرفق قبل تثبيت النسخة النهائية من ورقة الإجابة.

## تثبيت المتطلبات
أضيف `opencv-python-headless` و`numpy` إلى متطلبات backend. في بيئة التطوير ثبّت متطلبات backend قبل التشغيل.

## التشغيل
```bash
python tools/omr/engine.py --image path/to/aligned_scan.png --layout path/to/layout.json --sheet-id SYN-001 --out reports/omr/predictions.csv
python tools/omr/evaluate.py --key test-data/omr/answer_key.csv --predictions reports/omr/predictions.csv --out reports/omr/evaluation
```

اختبارات منطق التصنيف:
```bash
python -m unittest discover -s tools/omr -p "test_*.py"
```

العتبات الافتراضية (0.18 و0.06) قيم بدء هندسية/برمجية فقط، وليست معايرة تجريبية أو معيار قبول. يجب ضبطها باستخدام عينة تدريب منفصلة ثم التحقق على مجموعة مستقلة، مع مراجعة بشرية لكل حالة منخفضة الثقة.
