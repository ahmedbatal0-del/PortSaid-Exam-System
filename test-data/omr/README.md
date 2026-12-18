# بيانات اختبار OMR

ضع هنا مجموعة الاختبار بعد مراجعة بنيتها، مع الملفات التالية:

- `answer_key.csv`: المفتاح المرجعي وفق الأعمدة `sheet_id,question_no,correct_answer`.
- `reference_marks.csv`: قراءة بشرية مستقلة للعلامات وفق الأعمدة `sheet_id,question_no,reference_status,reference_answer,reference_marked_options,option_labels,dataset_type,split`؛ ويجب أن يسرد `option_labels` جميع اختيارات السؤال.
- `scans/`: صور الاختبار، مع عدم وضع أي بيانات شخصية حقيقية.

لا ترفع صورًا أو ملفات قبل التأكد من خلوها من بيانات الطلاب والمعلومات السرية. لا ترفع مفاتيح إجابة امتحانات فعلية إلى مستودع غير معتمد.

لا تستخدم مفتاح الإجابة الأكاديمي كمرجع لقراءة العلامة. شغّل `tools/omr/validate.py` وقارن ناتج المحرك بقراءة بشرية مستقلة. راجع `docs/OMR_VALIDATION_AR.md`.
