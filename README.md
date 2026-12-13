# نظام التصحيح الإلكتروني الذكي – جامعة بورسعيد

منصة تطوير لإدارة الامتحانات وأوراق الإجابة والتصحيح الإلكتروني. المستودع خاص ويُستخدم حاليًا للتطوير المرحلي.

## الوحدات الحالية
- Backend API: FastAPI + PostgreSQL.
- Web Admin: React + Vite، بواجهة عربية RTL.
- Authentication: JWT access token، وتجزئة كلمات المرور باستخدام Argon2.
- Authorization: أدوار وصلاحيات أولية مع نطاق وصول مرتبط بالكلية.
- Docker Compose لتشغيل بيئة التطوير.

## تشغيل بيئة التطوير
1. انسخ `.env.example` إلى `.env` على بيئة Codespaces/التطوير.
2. عيّن قيمة عشوائية قوية وفريدة لـ `JWT_SECRET_KEY`، وغيّر كلمة مرور PostgreSQL.
3. شغّل: `docker compose up --build -d`
4. أنشئ أول مسؤول نظام من داخل مجلد المشروع:
   `docker compose exec -e BOOTSTRAP_ADMIN_USERNAME=systemadmin -e BOOTSTRAP_ADMIN_NAME="System Administrator" -e BOOTSTRAP_ADMIN_PASSWORD="YOUR_UNIQUE_LONG_PASSWORD" api python scripts/create_admin.py`
5. افتح منفذ 5173 للواجهة، ومنفذ 8000 لوثائق API على `/docs`.

لا تضع كلمة المرور الحقيقية في Git أو في ملفات المشروع. استخدم كلمة مرور قوية لا تقل عن 14 حرفًا، ولا ترسلها في المحادثة.

## الأدوار الأولية
- `super_admin`: إدارة النظام بالكامل.
- `university_admin`: إدارة الجامعة والكليات.
- `faculty_admin`: إدارة بيانات الكلية المصرح بها.

## تنبيه أمني
هذه نسخة تطوير وليست معتمدة للإنتاج. يلزم قبل الاستخدام الفعلي: إدارة أسرار خارج ملفات المستودع، HTTPS، تدوير وإبطال الرموز، حماية من محاولات الدخول المتكررة، مراجعة صلاحيات مستقلة، سجلات تدقيق غير قابلة للعبث، اختبارات اختراق، نسخ احتياطي واستعادة، ومراجعة أمن المعلومات بالجامعة. لا تستخدم بيانات طلاب حقيقية أو تصدر درجات فعلية في هذه المرحلة.

## الحالة التفصيلية
راجع `docs/DEVELOPMENT_STATUS_AR.md`.

## اختبار محرك OMR
راجع `docs/OMR_TEST_RUNNER_AR.md` لتنسيق ملفات الإجابات والتنبؤات وتشغيل أداة التقييم في `tools/omr/evaluate.py`. هذه الأداة تقيس مخرجات المحرك ولا تقوم بقراءة الصور بنفسها.
لتشغيل اختبارات Backend وOMR محليًا: `python -m pip install -r backend/requirements-dev.txt` ثم `python -m pytest backend/tests` و`python -m unittest discover -s tools/omr -p "test_*.py"`.

## PostgreSQL والترحيلات
- يطبق API ترحيلات قاعدة البيانات تلقائيًا قبل بدء الخدمة في Docker.
- المخطط الأساسي هو `database/schema.sql`، والترحيلات اللاحقة مرقمة في `database/migrations/`. لا تعدّل ترحيلًا سبق تطبيقه؛ يتحقق المشغل من بصمة SHA-256 ويوقف التشغيل عند اختلافها.
- لتشغيل المشغل يدويًا على قاعدة تطوير: `DATABASE_URL=postgresql://... python -m backend.app.migrations`.
- اختبارات PostgreSQL تتطلب قاعدة اختبار اصطناعية ينتهي اسمها بـ `_test` عبر `TEST_DATABASE_URL`؛ لا توجهها إلى قاعدة الجامعة أو بيانات حقيقية.

## استيراد الطلاب
- ارفع ملف CSV بترميز UTF-8، مع الأعمدة `student_code,full_name` وعمود `academic_year` اختياريًا؛ قالب فارغ في `test-data/students.template.csv`.
- اختر كلية واحدة لكل ملف. الحد الأقصى 5 MiB و5000 سجل.
- الاستيراد ذري: أي رقم جامعي مكرر أو سجل غير صالح يرفض الملف كاملًا دون إضافة سجلات جزئية. تُسجل السجلات المستوردة في سجل التدقيق.
## محرك قراءة أوراق الإجابة OMR
- المحرك الأولي المعتمد على مناطق الفقاعات: `tools/omr/engine.py`.
- شرح التشغيل والقيود: `docs/OMR_ENGINE_AR.md`.
- اختبارات منطق التصنيف: `tools/omr/test_engine.py`.
- تقييم المخرجات مقابل مفتاح الإجابة: `tools/omr/evaluate.py` و`docs/OMR_TEST_RUNNER_AR.md`.

هذا محرك أولي يتطلب تخطيط ROIs مضبوطًا ومحاذاة مسبقة للورقة؛ لا يتضمن حتى الآن اكتشاف علامات الأركان أو تصحيح الدوران والمنظور أو التعرف على هوية الطالب.
