# تقييم إجابات الطلاب مقابل مفتاح الإجابة – OMR test runner

> **تمييز منهجي أساسي:** هذه الأداة تقارن الإجابة التي قرأها المحرك بمفتاح الإجابة الأكاديمي، أي إنها تقيس صحة إجابة الطالب والتغطية الآلية على مجموعة الاختبار. لا تقيس دقة قراءة العلامة التي وضعها الطالب؛ لهذا الغرض استخدم `tools/omr/validate.py` مع مرجع بشري مستقل للعلامات.

## 1) تنسيق مفتاح الإجابة

ملف CSV بترميز UTF-8، ويحتوي على الأعمدة:

```csv
sheet_id,question_no,correct_answer
SYN-001,1,B
SYN-001,2,D
```

## 2) تنسيق مخرجات محرك OMR

```csv
sheet_id,question_no,predicted_answer,status,confidence
SYN-001,1,B,ANSWER,0.99
SYN-001,2,,BLANK,0.98
SYN-001,3,,MULTIPLE,0.94
SYN-001,4,,REVIEW,0.61
```

الحالات: `ANSWER` إجابة واحدة، `BLANK` فارغ، `MULTIPLE` اختيارات متعددة، `REVIEW` تحتاج مراجعة. السؤال الغائب يحسب `MISSING`.

## 3) التشغيل

```bash
python tools/omr/evaluate.py --key test-data/omr/answer_key.csv --predictions test-data/omr/predictions.csv --out reports/omr/answer-scoring
```

ينشئ البرنامج `summary.json` و`question_level_results.csv`. ويعيد رمز خروج 2 عند وجود إجابة خاطئة اعتمدها المحرك آليًا، ورمز 1 عند وجود ملف غير صالح.

## 4) معنى المؤشرات

- **التغطية الآلية:** نسبة الأسئلة التي قرأها المحرك كإجابة واحدة ANSWER.
- **صحة الإجابات المقبولة آليًا:** الإجابات المقروءة المطابقة لمفتاح الإجابة ÷ الإجابات المقبولة آليًا.
- **Silent misreads مقابل المفتاح:** إجابات قرأها المحرك كإجابة واحدة لكنها لا تطابق المفتاح. قد يكون السبب قراءة خاطئة أو اختيارًا خاطئًا من الطالب؛ لذلك لا يجوز وصفها وحدها بأنها خطأ قراءة OMR.
- **غير مقبول آليًا:** BLANK وMULTIPLE وREVIEW وMISSING.

## 5) قياس دقة قراءة العلامة

استخدم مرجعًا بشريًا مستقلًا لما هو مرسوم فعلًا على الورقة، وليس مفتاح الإجابة. شغّل:

```bash
python tools/omr/validate.py --reference path/to/reference_marks.csv --predictions path/to/predictions.csv --out reports/omr/validation
```

يجب أن يحتوي المرجع على `reference_status` و`reference_answer` و`reference_marked_options` و`option_labels` الكاملة و`dataset_type`. راجع `docs/OMR_VALIDATION_AR.md` لطريقة التحكيم وفصل SYNTHETIC عن FIELD.

## 6) ضوابط

لا تضع بيانات طالب حقيقي أو مفتاح امتحان فعلي في المستودع. لا تعتبر غياب الأخطاء في عينة صغيرة دليلًا على دقة عامة أو اعتماد تشغيلي. يلزم اختبار مستقل على مطبوعات ومسوح حقيقية من أجهزة الجامعة بعد موافقات الخصوصية والحوكمة.
