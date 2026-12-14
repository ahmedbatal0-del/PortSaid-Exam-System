# التقرير الموحد لمقارنة ماسحات OMR

## الغرض
تجميع مخرجات benchmark التشغيلي والتحقق الطبقي وتقييم الجاهزية في تقرير عربي واحد قابل للمراجعة. لا يعيد هذا البرنامج حساب نتائج OMR ولا يقرأ الصور أو بيانات الطلاب.

## المدخلات
- إلزامي: `scanner_quality_benchmark.json` الناتج من `scanner_quality_benchmark.py`.
- اختياري: `field_stratified_summary.json` الناتج من `field_stratified_report.py`.
- اختياري: `scanner_readiness_assessment.json` الناتج من `scanner_readiness.py`، بشرط أن يكون FIELD وTEST-only.

يرفض البرنامج أي benchmark لا يحمل النوع `FIELD_SCANNER_OPERATIONAL_BENCHMARK`، ويرفض تقرير تحقق طبقي غير FIELD. ولا يقبل تقييم جاهزية غير FIELD/TEST-only.

## التشغيل

```bash
python -m tools.omr.scanner_comparison_report \
  --benchmark /secure/location/scanner_quality_benchmark.json \
  --stratified /secure/location/field_stratified_summary.json \
  --readiness /secure/location/scanner_readiness_assessment.json \
  --out /secure/location/unified-report
```

يمكن حذف مدخلي `--stratified` و`--readiness` عند عدم توافرهما.

## المخرجات
- `field_omr_scanner_comparison.json`: تقرير منظم.
- `field_omr_scanner_comparison.md`: تقرير عربي قابل للقراءة والمشاركة المؤسسية بعد المراجعة.

يعرض التقرير كل ماسح وطراز داخل CALIBRATION وTEST في صف مستقل، وأعداد manifest وسجلات التشغيل والسجلات المفقودة، ونجاح التسجيل والتطابق والأخطاء الصامتة والإحالة للمراجعة وزمن P95. ويحتفظ بأبعاد ظروف المسح وبملخصات التقسيم الأصلية.

## ضوابط منهجية
1. لا يقبل بيانات SYNTHETIC، ولا يخلطها بالبيانات الميدانية.
2. CALIBRATION للتطوير واختيار العتبات فقط؛ TEST للتقييم المستقل بعد تثبيت المحرك والعتبات.
3. لا يستخدم `overall_descriptive_only` في الترتيب أو اختيار العتبات أو تقييم الجاهزية.
4. لا يحذف الأوراق التي لا تملك سجلات تشغيل من مقام manifest؛ يعرضها كبيانات مفقودة.
5. لا يضع عتبات قبول من عنده ولا يمنح اعتمادًا أو تصريحًا للتصحيح في امتحان رسمي.
6. التقرير التجميعي لا يغني عن مراجعة توزيع الأقلام والورق والاتجاه وDPI واللون والصيغة والضغط والقالب، ولا عن فحص جودة البيانات المرجعية.

## الحالة الحالية
لا توجد في هذا المستودع بيانات FIELD حقيقية معتمدة للاستخدام في تقرير أداء ميداني. يمكن اختبار البرنامج ببيانات اصطناعية لأغراض الاختبار البرمجي فقط، ولا يجوز وصف مخرجاتها بأنها نتائج ميدانية أو دليل اعتماد.
