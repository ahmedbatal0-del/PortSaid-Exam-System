# تقييم جاهزية الماسحات وفق معايير الجامعة

## المبدأ
لا يضع النظام حدود قبول افتراضية. يجب أن تقدم الجهة الجامعية المختصة ملف معايير معتمدًا قبل التقييم. تستخدم الأداة مجموعة FIELD/TEST فقط، ولا تمنح اعتمادًا أو تصريحًا للتصحيح في امتحان حي.

## المؤشرات الإضافية
يعرض تقرير الماسحات عدد ومعدل **الأخطاء الآلية الصامتة**: سؤال تنبأ فيه المحرك بحالة ANSWER بينما اختلفت قراءته عن المرجع البشري المستقل. هذا المؤشر لا يشمل الحالات المحالة للمراجعة.

## ملف المعايير
ينبغي أن يكون JSON موثقًا ومعتمدًا خارج المستودع، وأن يتضمن:
- `criteria_id`, `approved_by`, `approval_reference`, `approved_at`.
- `template_id` و`template_version` المطابقين تمامًا لبيانات الاختبار.
- لكل ماسح: `scanner_code`, `scanner_model`, `min_test_sheets`, `min_scored_questions`, `max_silent_misreads`, `min_registration_success_rate`, `max_review_or_nonanswer_rate`، و`min_sheets_per_stratum`، و`required_strata` التي تحدد الأبعاد والقيم المطلوب تمثيلها في TEST.\n- يجب أن يحدد القرار الجامعي صراحةً الحد الأدنى للعينة داخل كل طبقة مطلوبة؛ الأداة لا تفترضه.

هذه الحقول لا تحمل قيمًا افتراضية في الكود؛ الجهة المعتمدة هي التي تحدد القيم. لا تضع بيانات اعتماد أو أسماء طلاب في الملف.

## التشغيل
بعد إنشاء benchmark من بيانات FIELD الحقيقية:

```bash
python -m tools.omr.scanner_readiness \
  --benchmark /secure/location/scanner_quality_benchmark.json \
  --criteria /secure/location/university_approved_scanner_criteria.json \
  --out /secure/location/scanner_readiness_assessment.json
```

## تفسير النتيجة
- `MEETS_PREAPPROVED_CRITERIA`: بيانات TEST لهذا الماسح حققت الشروط المحددة مسبقًا فقط.
- `DOES_NOT_MEET_PREAPPROVED_CRITERIA`: شرط واحد على الأقل لم يتحقق أو بيانات TEST غير كافية.
- `authorization` تظل دائمًا `NOT_GRANTED`.

حتى عند تحقيق المعايير، يلزم قرار اعتماد رسمي، واختبارات أمن وصلاحيات ونسخ احتياطي واستعادة، وتجربة تشغيل مراقبة ومراجعة بشرية. لا تستخدم بيانات SYNTHETIC لهذا التقييم، ولا تفتح TEST أثناء اختيار العتبات.
