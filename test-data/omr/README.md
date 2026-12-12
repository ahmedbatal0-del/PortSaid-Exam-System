# بيانات اختبار OMR

ضع هنا مجموعة الاختبار بعد مراجعة بنيتها، مع الملفات التالية:

- `answer_key.csv`: المفتاح المرجعي وفق الأعمدة `sheet_id,question_no,correct_answer`.
- `predictions.csv`: ناتج محرك OMR وفق الأعمدة `sheet_id,question_no,predicted_answer,status,confidence`.
- `scans/`: صور الاختبار، مع عدم وضع أي بيانات شخصية حقيقية.

لا ترفع صورًا أو ملفات قبل التأكد من خلوها من بيانات الطلاب والمعلومات السرية. لا ترفع مفاتيح إجابة امتحانات فعلية إلى مستودع غير معتمد.

قوالب CSV موجودة باسم `answer_key.template.csv` و`predictions.template.csv`. طريقة تشغيل المحرك الأولي موضحة في `docs/OMR_ENGINE_AR.md`، وأداة التقييم في `docs/OMR_TEST_RUNNER_AR.md`.
