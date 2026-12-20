# دليل تشغيل بيئة الاختبار التجريبي المحلية

**النطاق:** تشغيل محلي على محطة اختبار Windows 10/11 مثبت عليها Docker Desktop وGit. هذا الدليل لا ينشر النظام على خادم الجامعة ولا يمنح اعتمادًا مؤسسيًا.

## 1. شروط ما قبل التشغيل
- موافقة الجهة المختصة على التجربة ونطاقها.
- جهاز مخصص للاختبار، وعدم استخدام بيانات طلاب أو امتحانات فعلية.
- Docker Desktop يعمل، وGit متاح.
- مساحة تخزين محلية محمية ومشفرة وفق سياسة الجامعة.
- لا تبدأ OMR قبل إغلاق بوابة G0: PDF نهائي معتمد، قالب وإصدار، وlayout JSON مطابق ومراجع.

## 2. جلب نسخة الاختبار
افتح PowerShell:
```powershell
git clone https://github.com/ahmedbatal0-del/PortSaid-Exam-System.git
cd PortSaid-Exam-System
git checkout main
git pull --ff-only
```
سجل commit المستخدم:
```powershell
git rev-parse HEAD
```

## 3. إعداد أسرار محلية
```powershell
Copy-Item .env.example .env
```
افتح `.env` بمحرر محلي، وغيّر على الأقل:
- `POSTGRES_PASSWORD`: كلمة مرور عشوائية قوية وفريدة.
- `JWT_SECRET_KEY`: قيمة عشوائية طويلة وفريدة.
- `BOOTSTRAP_ADMIN_NAME`: الاسم الظاهر لحساب مسؤول الاختبار.
- `BOOTSTRAP_ADMIN_PASSWORD`: كلمة مرور قوية لا تقل عن 14 حرفًا.
- `CORS_ORIGINS`: اتركها `http://127.0.0.1:5173` عند استخدام عنوان الواجهة الموضح في هذا الدليل.
- اترك إعدادات التطوير محلية ولا ترسل ملف `.env` أو كلمات المرور في المحادثة أو GitHub.

يمكن توليد قيم عشوائية محليًا عبر PowerShell:
```powershell
[Convert]::ToBase64String((1..48 | ForEach-Object { Get-Random -Maximum 256 }))
```
نفّذ الأمر بصورة مستقلة لكل سر، ولا تستخدم القيمة نفسها لأكثر من متغير. تأكد أن ملف `.env` غير متتبع في Git قبل المتابعة.

## 4. تحقق من إعداد Compose ثم شغّل محليًا
ملف `docker-compose.yml` لا ينشر منافذ API أو Web على واجهة الشبكة افتراضيًا. ملف `docker-compose.pilot.yml` هو الوحيد الذي ينشر المنفذين 8000 و5173 على `127.0.0.1` للتجربة المحلية. لا تحذف ملف override من أوامر التشغيل التالية:
```powershell
docker compose --env-file .env -f docker-compose.yml -f docker-compose.pilot.yml config
docker compose --env-file .env -f docker-compose.yml -f docker-compose.pilot.yml up --build -d
docker compose --env-file .env -f docker-compose.yml -f docker-compose.pilot.yml ps
docker compose --env-file .env -f docker-compose.yml -f docker-compose.pilot.yml logs --tail 100 api
```
تحقق من:
- خدمة db بحالة healthy.
- api وweb يعملان دون أخطاء ترحيل قاعدة البيانات.
- `http://127.0.0.1:8000/api/v1/health` يعيد JSON يتضمن `status: ok` و`api: available`.
- `http://127.0.0.1:8000/api/v1/health/database` يعيد `status: ok` و`database: connected` عند نجاح اتصال قاعدة البيانات.
- `http://127.0.0.1:8000/docs` و`http://127.0.0.1:5173` يفتحان محليًا.
تأكد أن ناتج `docker compose ... config` يعرض `127.0.0.1:8000` و`127.0.0.1:5173` فقط، ولا يعرض `0.0.0.0` أو `:::`.
لا تعتبر فتح الواجهة أو Swagger دليلًا على سلامة جميع الوظائف.

## 5. إنشاء مسؤول الاختبار
بعد نجاح الخدمات فقط، أنشئ حسابًا تجريبيًا محليًا:
```powershell
docker compose --env-file .env -f docker-compose.yml -f docker-compose.pilot.yml exec api python backend/scripts/create_admin.py
```
يقرأ السكربت `BOOTSTRAP_ADMIN_USERNAME` و`BOOTSTRAP_ADMIN_NAME` و`BOOTSTRAP_ADMIN_PASSWORD` من متغيرات البيئة داخل الحاوية؛ تأكد من ضبطها في `.env` قبل التشغيل. لا تستخدم حسابًا جامعيًا حقيقيًا أو كلمة مرور مستخدمة في أي نظام آخر. إذا أظهر البرنامج أن الحساب موجود بالفعل، لا تكرر إنشاء الحساب؛ تحقق من سجل الدخول محليًا.

## 6. اختبار تشغيل آمن قبل المسح
- سجل الدخول بحساب الاختبار.
- أنشئ بيانات جامعة/كلية/امتحان اصطناعية فقط وفق صلاحيات التطبيق.
- تحقق من أن البيئة لا تحتوي على طلاب أو درجات حقيقية.
- لا تربط الماسح برفع تلقائي إلى API قبل اختبار المسح محليًا ومراجعة كل الملفات.
- لا تصدر أوراقًا شخصية مرتبطة بأشخاص حقيقيين في هذه المرحلة.

## 7. اختبار TIFF دون OMR
ضع ملفات اختبار اصطناعية فقط في مجلد محلي مثل `C:\OMR-PILOT\ADF-TEST`، ثم شغّل من نسخة المشروع:
```powershell
python tools/omr/validate_tiff_batch.py --input-dir "C:\OMR-PILOT\ADF-TEST" --report "C:\OMR-PILOT\tiff-preflight.json"
```
هذا الفحص يختبر نوع TIFF وعدد الصفحات والأبعاد وقراءة OpenCV grayscale. لا يقرأ الإجابات ولا يثبت دقة OMR. لا تضف `--layout` أو `--out` إلا بعد اعتماد layout مطابق تمامًا للورقة المطبوعة.

## 8. الإيقاف الآمن
```powershell
docker compose --env-file .env -f docker-compose.yml -f docker-compose.pilot.yml down
```
لا تستخدم `down -v` لأنه يحذف volumes وقاعدة بيانات الاختبار وملفاتها. لا تحذف مجلد التخزين قبل التحقق من سياسة الاحتفاظ والإتلاف.

## 9. ما يجب تسجيله في محضر الجلسة
التاريخ والوقت، commit، إصدار Docker، أسماء الخدمات وحالتها، كود الماسح وطرازه، DPI الفعلي، نمط اللون، ضغط TIFF، عدد الأوراق والملفات والصفحات، نتيجة الفحص، الأخطاء، زمن المعالجة، واسم المشرف. استخدم معرفات اصطناعية فقط.

## 10. حدود الاعتماد
هذا الدليل يتيح تشغيل بيئة تطوير/اختبار محلية فقط. لا يثبت جاهزية خادم الجامعة، ولا HTTPS أو الاختراق أو الاستعادة، ولا دقة OMR. يحظر استخدام النتائج في رصد الدرجات أو نشرها قبل اكتمال G0–G5 والموافقات الجامعية.
