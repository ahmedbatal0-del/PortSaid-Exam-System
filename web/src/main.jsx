import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Activity, BookOpenCheck, Building2, ClipboardCheck, ClipboardList, FileSpreadsheet, GraduationCap, LayoutDashboard, RefreshCw, Search, Settings, ShieldCheck, Users, Wifi, WifiOff } from 'lucide-react';
import './style.css';

const API = import.meta.env.VITE_API_URL || '';

function App() {
  const [active, setActive] = useState('overview');
  const [token, setToken] = useState(sessionStorage.getItem('exam_access_token') || '');
  const [loginUser, setLoginUser] = useState('');
  const [loginPass, setLoginPass] = useState('');
  const [loginError, setLoginError] = useState('');
  const [health, setHealth] = useState('checking');
  const [faculties, setFaculties] = useState([]);
  const [students, setStudents] = useState([]);
  const [exams, setExams] = useState([]);
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState('');
  const [facultyName, setFacultyName] = useState('');
  const [facultyCode, setFacultyCode] = useState('');
  const [studentCode, setStudentCode] = useState('');
  const [studentName, setStudentName] = useState('');
  const [studentQuery, setStudentQuery] = useState('');
  const [studentFaculty, setStudentFaculty] = useState('');
  const [studentImportFaculty, setStudentImportFaculty] = useState('');
  const [studentImportFile, setStudentImportFile] = useState(null);
  const [seatMapExam, setSeatMapExam] = useState('');
  const [seatMapFile, setSeatMapFile] = useState(null);
  const [seatMapBusy, setSeatMapBusy] = useState(false);
  const [seatAssignments, setSeatAssignments] = useState([]);
  const [seatAssignmentsLoading, setSeatAssignmentsLoading] = useState(false);
  const [examTitle, setExamTitle] = useState('');
  const [examCourse, setExamCourse] = useState('');
  const [examFaculty, setExamFaculty] = useState('');
  const [examDate, setExamDate] = useState('');
  const [examQuestions, setExamQuestions] = useState(20);
  const [examMarks, setExamMarks] = useState(20);
  const [answerKeyExam, setAnswerKeyExam] = useState('');
  const [answerKeyText, setAnswerKeyText] = useState('');
  const [questionMarksText, setQuestionMarksText] = useState('');
  const [statusExam, setStatusExam] = useState('');
  const [manualGradeExam, setManualGradeExam] = useState('');
  const [manualGradeStudent, setManualGradeStudent] = useState('');
  const [manualAnswersText, setManualAnswersText] = useState('');
  const [manualGradeResult, setManualGradeResult] = useState(null);
  const [lateEnrollmentExam, setLateEnrollmentExam] = useState('');
  const [lateEnrollmentStudent, setLateEnrollmentStudent] = useState('');
  const [lateEnrollmentReason, setLateEnrollmentReason] = useState('');
  const [lateEnrollmentBusy, setLateEnrollmentBusy] = useState(false);
  const [resultsExam, setResultsExam] = useState('');
  const [examResults, setExamResults] = useState([]);
  const [resultsQuery, setResultsQuery] = useState('');
  const [resultsStatusFilter, setResultsStatusFilter] = useState('all');
  const [selectedResult, setSelectedResult] = useState(null);
  const [resultNote, setResultNote] = useState('');
  const [resultsBusy, setResultsBusy] = useState(false);
  const [identityExam, setIdentityExam] = useState('');
  const [identityStudent, setIdentityStudent] = useState('');
  const [identityTicket, setIdentityTicket] = useState(null);
  const [intakeExam, setIntakeExam] = useState('');
  const [scanFile, setScanFile] = useState(null);
  const [intakeResult, setIntakeResult] = useState(null);
  const [codeImage, setCodeImage] = useState(null);
  const [codeReadResult, setCodeReadResult] = useState(null);
  const [codeResolveExam, setCodeResolveExam] = useState('');
  const [codeResolveResults, setCodeResolveResults] = useState({});
  const [codeHistory, setCodeHistory] = useState([]);
  const [codeReadBusy, setCodeReadBusy] = useState(false);
  const [omrExam, setOmrExam] = useState('');
  const [receivedSheets, setReceivedSheets] = useState([]);
  const [reviewQueue, setReviewQueue] = useState([]);
  const [omrMetrics, setOmrMetrics] = useState(null);
  const [selectedScan, setSelectedScan] = useState('');
  const [selectedReviewItem, setSelectedReviewItem] = useState(null);
  const [scanPreviewUrl, setScanPreviewUrl] = useState('');
  const [scanZoom, setScanZoom] = useState(1);
  const [reviewChoices, setReviewChoices] = useState({});
  const [omrBusy, setOmrBusy] = useState(false);
  const [scannerReport, setScannerReport] = useState(null);
  const [scannerReportName, setScannerReportName] = useState('');
  const [sessionExam, setSessionExam] = useState('');
  const [scannerSessions, setScannerSessions] = useState([]);
  const [scannerSessionTotal, setScannerSessionTotal] = useState(0);
  const [scannerSessionQuery, setScannerSessionQuery] = useState('');
  const [scannerSessionStatus, setScannerSessionStatus] = useState('all');
  const [scannerCode, setScannerCode] = useState('');
  const [scannerModel, setScannerModel] = useState('');
  const [scannerSourceDevice, setScannerSourceDevice] = useState('');
  const [selectedSessionDetail, setSelectedSessionDetail] = useState(null);
  const [sessionSheetQuery, setSessionSheetQuery] = useState('');
  const [sessionBusy, setSessionBusy] = useState(false);
  const [scannerAggregate, setScannerAggregate] = useState(null);
  const [intakeScanBatchId, setIntakeScanBatchId] = useState('');

  async function request(path, options = {}) {
    const response = await fetch(`${API}${path}`, {
      ...options,
      headers: { ...(options.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }), ...(token ? { Authorization: 'Bearer ' + token } : {}), ...(options.headers || {}) }
    });
    const body = await response.json().catch(() => ({}));
    if (response.status === 401 && path !== '/api/v1/auth/token') { sessionStorage.removeItem('exam_access_token'); setToken(''); }
    if (!response.ok) {
      const detail = body.detail;
      const message = typeof detail === 'string' ? detail : (detail?.message || (detail ? JSON.stringify(detail) : 'تعذر تنفيذ الطلب'));
      throw new Error(message);
    }
    return body;
  }

  async function login(event) {
    event.preventDefault(); setLoginError('');
    try {
      const data = await request('/api/v1/auth/token', { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body: new URLSearchParams({ username: loginUser, password: loginPass }) });
      sessionStorage.setItem('exam_access_token', data.access_token); setToken(data.access_token); setLoginPass('');
    } catch (e) { setLoginError(e.message); }
  }
  function logout() {
    sessionStorage.removeItem('exam_access_token');
    setToken('');
    setFaculties([]);
    setStudents([]);
    setExams([]);
    setIdentityExam('');
    setIdentityStudent('');
    setIdentityTicket(null);
    setIntakeExam('');
    setScanFile(null);
    setIntakeResult(null);
  }

  async function refresh() {
    setLoading(true);
    try {
      await request('/api/v1/health');
      setHealth('online');
      const [f, s, e] = await Promise.all([
        request('/api/v1/faculties'),
        request('/api/v1/students?limit=100'),
        request('/api/v1/exams?limit=100')
      ]);
      setFaculties(f); setStudents(s); setExams(e);
      setNotice('');
    } catch (error) {
      setHealth('offline');
      setNotice('واجهة الإدارة تعمل، لكن تعذر الاتصال بالخادم. شغّل API وتأكد من عنوان الاتصال.');
    } finally { setLoading(false); }
  }

  useEffect(() => { if (token) refresh(); }, [token]);

  useEffect(() => {
    if (!token || !seatMapExam) { setSeatAssignments([]); return; }
    let cancelled = false;
    setSeatAssignmentsLoading(true);
    request(`/api/v1/exams/${seatMapExam}/seat-assignments`)
      .then(data => { if (!cancelled) setSeatAssignments(data.items || []); })
      .catch(error => { if (!cancelled) setNotice(error.message); })
      .finally(() => { if (!cancelled) setSeatAssignmentsLoading(false); });
    return () => { cancelled = true; };
  }, [token, seatMapExam]);

  useEffect(() => {
    if (!selectedScan || !token) { setScanPreviewUrl(''); return; }
    let objectUrl = '';
    let cancelled = false;
    fetch(`${API}/api/v1/answer-sheets/${selectedScan}/${selectedReviewItem ? 'registered-scan' : 'scan'}`, { headers: { Authorization: 'Bearer ' + token } })
      .then(response => { if (!response.ok) throw new Error('تعذر تحميل صورة الورقة'); return response.blob(); })
      .then(blob => { if (!cancelled) { objectUrl = URL.createObjectURL(blob); setScanPreviewUrl(objectUrl); } })
      .catch(error => { if (!cancelled) setNotice(error.message); });
    return () => { cancelled = true; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [selectedScan, token, selectedReviewItem?.question_result_id]);

  async function addFaculty(event) {
    event.preventDefault();
    try {
      await request('/api/v1/faculties', { method: 'POST', body: JSON.stringify({ code: facultyCode, name_ar: facultyName }) });
      setFacultyCode(''); setFacultyName(''); setNotice('تم تسجيل الكلية.'); refresh();
    } catch (e) { setNotice(e.message); }
  }

  async function addStudent(event) {
    event.preventDefault();
    try {
      await request('/api/v1/students', { method: 'POST', body: JSON.stringify({ student_code: studentCode, full_name: studentName, faculty_id: studentFaculty }) });
      setStudentCode(''); setStudentName(''); setNotice('تم تسجيل الطالب.'); refresh();
    } catch (e) { setNotice(e.message); }
  }

  async function importSeatAssignments(event) {
    event.preventDefault();
    if (!seatMapExam || !seatMapFile) { setNotice('اختر الامتحان وملف توزيع أرقام الجلوس.'); return; }
    setSeatMapBusy(true);
    try {
      const form = new FormData();
      form.append('file', seatMapFile);
      const result = await request(`/api/v1/exams/${seatMapExam}/seat-assignments/import`, { method: 'POST', body: form });
      setNotice(`تم ربط ${result.new_assignments} رقم جلوس بسجلات الطلاب، والتطابقات الموجودة مسبقًا: ${result.already_matching}.`);
      setSeatMapFile(null);
      const updated = await request(`/api/v1/exams/${seatMapExam}/seat-assignments`);
      setSeatAssignments(updated.items || []);
      await refresh();
    } catch (e) { setNotice(e.message); }
    finally { setSeatMapBusy(false); }
  }

  async function loadCodeHistory() {
    try {
      const params = new URLSearchParams();
      if (codeResolveExam) params.set('exam_id', codeResolveExam);
      const suffix = params.toString() ? `?${params.toString()}` : '';
      const result = await request(`/api/v1/codes/history${suffix}`);
      setCodeHistory(result.items || []);
    } catch (error) { setNotice(error.message); }
  }

  async function resolveDecodedCode(value, index) {
    try {
      const params = new URLSearchParams({ value });
      if (codeResolveExam) params.set('exam_id', codeResolveExam);
      const result = await request(`/api/v1/codes/resolve?${params.toString()}`);
      setCodeResolveResults(previous => ({ ...previous, [index]: result }));
    } catch (error) { setNotice(error.message); }
  }

  async function decodeCodes(event) {
    event.preventDefault();
    if (!codeImage) { setNotice('اختر صورة تحتوي على QR أو باركود.'); return; }
    setCodeReadBusy(true);
    setCodeReadResult(null);
    setCodeResolveResults({});
    try {
      const form = new FormData();
      form.append('file', codeImage);
      const decodeParams = new URLSearchParams();
      if (codeResolveExam) decodeParams.set('exam_id', codeResolveExam);
      const decodeUrl = `/api/v1/codes/decode${decodeParams.toString() ? `?${decodeParams.toString()}` : ''}`;
      const result = await request(decodeUrl, { method: 'POST', body: form });
      setCodeReadResult(result);
      await loadCodeHistory();
      setNotice(result.count ? `تمت قراءة ${result.count} رمزًا. يلزم التحقق من محتوى الرمز قبل استخدامه.` : 'لم يتم العثور على رمز قابل للقراءة في الصورة.');
    } catch (error) { setNotice(error.message); }
    finally { setCodeReadBusy(false); }
  }

  async function importStudents(event) {
    event.preventDefault();
    if (!studentImportFile) { setNotice('اختر ملف CSV للاستيراد.'); return; }
    const form = new FormData();
    form.append('faculty_id', studentImportFaculty);
    form.append('file', studentImportFile);
    try {
      const result = await request('/api/v1/students/import', { method: 'POST', body: form });
      setStudentImportFile(null);
      event.target.reset();
      await refresh();
      setNotice(`تم استيراد ${result.imported_count} طالب بنجاح.`);
    } catch (e) { setNotice(e.message); }
  }

  async function addExam(event) {
    event.preventDefault();
    try {
      await request('/api/v1/exams', { method: 'POST', body: JSON.stringify({
        faculty_id: examFaculty, course_name: examCourse, exam_title: examTitle,
        exam_date: examDate, duration_minutes: 120, total_marks: Number(examMarks),
        question_count: Number(examQuestions), answer_key: {}
      }) });
      setExamTitle(''); setExamCourse(''); setNotice('تم إنشاء الامتحان كمسودة دون مفتاح إجابة.'); refresh();
    } catch (e) { setNotice(e.message); }
  }

  async function loadAnswerKey(examId) {
    setAnswerKeyExam(examId);
    setAnswerKeyText('');
    setQuestionMarksText('');
    if (!examId) return;
    try {
      const exam = await request(`/api/v1/exams/${examId}`);
      setAnswerKeyText(JSON.stringify(exam.answer_key || {}, null, 2));
      setQuestionMarksText(JSON.stringify(exam.question_marks || {}, null, 2));
    } catch (e) { setNotice(e.message); }
  }

  async function saveAnswerKey(event) {
    event.preventDefault();
    let answerKey;
    let questionMarks;
    try {
      answerKey = JSON.parse(answerKeyText);
      if (!answerKey || typeof answerKey !== 'object' || Array.isArray(answerKey)) throw new Error();
      questionMarks = JSON.parse(questionMarksText);
      if (!questionMarks || typeof questionMarks !== 'object' || Array.isArray(questionMarks)) throw new Error();
    } catch {
      setNotice('أدخل مفتاح الإجابة وأوزان الأسئلة بصيغة JSON صحيحة.');
      return;
    }
    try {
      const result = await request(`/api/v1/exams/${answerKeyExam}/answer-key`, {
        method: 'PUT',
        body: JSON.stringify({ answer_key: answerKey, question_marks: questionMarks })
      });
      setAnswerKeyText(JSON.stringify(result.answer_key, null, 2));
      setQuestionMarksText(JSON.stringify(result.question_marks, null, 2));
      setNotice('تم حفظ الإجابات وأوزانها للمسودة.');
    } catch (e) { setNotice(e.message); }
  }

  async function advanceExamStatus(event) {
    event.preventDefault();
    const exam = exams.find(item => item.id === statusExam);
    const nextStatus = { draft: 'approved', approved: 'open', open: 'closed' }[exam?.status];
    if (!exam || !nextStatus) return;
    try {
      await request(`/api/v1/exams/${exam.id}/status`, {
        method: 'PATCH',
        body: JSON.stringify({ status: nextStatus })
      });
      await refresh();
      setNotice(`تم تحديث حالة الامتحان إلى ${nextStatus}.`);
    } catch (e) { setNotice(e.message); }
  }


  async function lateEnrollStudent(event) {
    event.preventDefault();
    if (!lateEnrollmentExam || !lateEnrollmentStudent || lateEnrollmentReason.trim().length < 10) {
      setNotice('اختر الامتحان والطالب، واكتب سببًا لا يقل عن 10 أحرف.');
      return;
    }
    setLateEnrollmentBusy(true);
    try {
      const result = await request(`/api/v1/exams/${lateEnrollmentExam}/late-enrollments`, {
        method: 'POST',
        body: JSON.stringify({
          student_id: lateEnrollmentStudent,
          reason: lateEnrollmentReason.trim()
        })
      });
      setManualGradeExam(lateEnrollmentExam);
      setManualGradeStudent(lateEnrollmentStudent);
      setManualGradeResult(null);
      setLateEnrollmentReason('');
      setNotice(result.enrolled
        ? 'تم التسجيل الإداري المتأخر لأغراض التصحيح اليدوي فقط، وسُجلت العملية في سجل التدقيق.'
        : 'لم يتم تأكيد التسجيل.');
    } catch (e) { setNotice(e.message); }
    finally { setLateEnrollmentBusy(false); }
  }

  async function manuallyGrade(event) {
    event.preventDefault();
    let answers;
    try {
      answers = JSON.parse(manualAnswersText);
      if (!answers || typeof answers !== 'object' || Array.isArray(answers)) throw new Error();
    } catch {
      setNotice('أدخل إجابات الطالب بصيغة JSON صحيحة.');
      return;
    }
    try {
      const result = await request(`/api/v1/exams/${manualGradeExam}/manual-grades`, {
        method: 'POST',
        body: JSON.stringify({ student_id: manualGradeStudent, answers })
      });
      setManualGradeResult(result);
      setNotice(`تم التصحيح: ${result.score} من ${result.max_score}.`);
    } catch (e) { setNotice(e.message); }
  }

  async function issueAnswerSheetIdentity(event) {
    event.preventDefault();
    try {
      const ticket = await request(`/api/v1/exams/${identityExam}/answer-sheet-identities`, {
        method: 'POST',
        body: JSON.stringify({ student_id: identityStudent })
      });
      setIdentityTicket({
        examId: identityExam,
        studentId: identityStudent,
        answerSheetId: ticket.answer_sheet_id,
        qrCodePngBase64: ticket.qr_code_png_base64
      });
      setNotice('تم إصدار رمز QR. إعادة الإصدار تلغي الرمز السابق.');
    } catch (e) { setNotice(e.message); }
  }

  async function receiveAnswerSheet(event) {
    event.preventDefault();
    if (!scanFile) { setNotice('اختر صورة ورقة الإجابة.'); return; }
    const form = new FormData();
    form.append('file', scanFile);
    if (intakeScanBatchId) form.append('scan_batch_id', intakeScanBatchId);
    try {
      const result = await request(`/api/v1/exams/${intakeExam}/answer-sheets/intake`, {
        method: 'POST',
        body: form
      });
      setIntakeResult(result);
      setScanFile(null);
      event.target.reset();
      setNotice('تم استلام الورقة والتحقق من ارتباط QR بالامتحان والطالب.');
    } catch (e) { setNotice(e.message); }
  }


  async function loadScannerAggregate(examId) {
    setScannerAggregate(null);
    if (!examId) return;
    try {
      const report = await request(`/api/v1/exams/${examId}/scan-sessions/aggregate`);
      setScannerAggregate(report);
    } catch (e) { setNotice(e.message); }
  }

  async function exportScannerAggregate(examId) {
    if (!examId) return;
    setSessionBusy(true);
    try {
      const response = await fetch(API + `/api/v1/exams/${examId}/scan-sessions/aggregate.csv`, {
        headers: { Authorization: 'Bearer ' + token }
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || 'تعذر تصدير التقرير التجميعي');
      }
      const blob = await response.blob();
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'exam-scan-aggregate-' + examId + '.csv';
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
      setNotice('تم تجهيز التقرير التجميعي لجلسات المسح بصيغة CSV.');
    } catch (e) { setNotice(e.message); }
    finally { setSessionBusy(false); }
  }

  async function loadScannerSessions(examId) {
    setSessionExam(examId);
    setScannerAggregate(null);
    setScannerSessions([]);
    setScannerSessionTotal(0);
    setSelectedSessionDetail(null);
    if (!examId) return;
    setSessionBusy(true);
    try {
      const result = await request(`/api/v1/exams/${examId}/scan-sessions?limit=100`);
      setScannerSessions(result.items || []);
      setScannerSessionTotal(Number(result.count ?? result.items?.length ?? 0));
      await loadScannerAggregate(examId);
    } catch (e) { setNotice(e.message); }
    finally { setSessionBusy(false); }
  }

  async function createScannerSession(event) {
    event.preventDefault();
    if (!sessionExam) return;
    setSessionBusy(true);
    try {
      await request(`/api/v1/exams/${sessionExam}/scan-sessions`, {
        method: 'POST',
        body: JSON.stringify({
          scanner_code: scannerCode.trim(),
          scanner_model: scannerModel.trim(),
          source_device: scannerSourceDevice.trim() || null
        })
      });
      setScannerCode(''); setScannerModel(''); setScannerSourceDevice('');
      await loadScannerSessions(sessionExam);
      setNotice('تم فتح جلسة المسح وتسجيلها في سجل التدقيق.');
    } catch (e) { setNotice(e.message); }
    finally { setSessionBusy(false); }
  }

  async function completeScannerSession(sessionId) {
    setSessionBusy(true);
    try {
      await request(`/api/v1/scan-sessions/${sessionId}/complete`, { method: 'POST' });
      await loadScannerSessions(sessionExam);
      setNotice('تم إنهاء جلسة المسح.');
    } catch (e) { setNotice(e.message); }
    finally { setSessionBusy(false); }
  }

  async function inspectScannerSession(sessionId) {
    setSessionBusy(true);
    try {
      const result = await request(`/api/v1/scan-sessions/${sessionId}`);
      setSelectedSessionDetail(result);
    } catch (e) { setNotice(e.message); }
    finally { setSessionBusy(false); }
  }

  async function exportScannerSessionReport(sessionId) {
    setSessionBusy(true);
    try {
      const response = await fetch(API + `/api/v1/scan-sessions/${sessionId}/report.csv`, {
        headers: { Authorization: 'Bearer ' + token }
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        const detail = body.detail;
        throw new Error(typeof detail === 'string' ? detail : (detail?.message || 'تعذر تصدير تقرير جلسة المسح'));
      }
      const blob = await response.blob();
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'scanner-session-' + sessionId + '.csv';
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
      setNotice('تم تجهيز تقرير جلسة المسح بصيغة CSV.');
    } catch (e) { setNotice(e.message); }
    finally { setSessionBusy(false); }
  }

  async function importScannerComparison(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    try {
      const parsed = JSON.parse(await file.text());
      if (parsed.report_type !== 'FIELD_OMR_SCANNER_COMPARISON' || parsed.dataset_type !== 'FIELD' || !Array.isArray(parsed.scanner_comparison) || !parsed.coverage) {
        throw new Error('الملف ليس تقرير مقارنة ماسحات ميدانيًا معتمد البنية.');
      }
      setScannerReport(parsed);
      setScannerReportName(file.name);
      setNotice(parsed.evidence_status === 'NO_FIELD_EVIDENCE'
        ? 'تم تحميل التقرير، لكنه لا يحتوي على سجلات أداء ميدانية. لن تظهر مقارنة أداء.'
        : 'تم تحميل تقرير المقارنة الميداني محليًا للعرض.');
    } catch (error) {
      setScannerReport(null);
      setScannerReportName('');
      setNotice(error instanceof SyntaxError ? 'ملف JSON غير صالح.' : error.message);
    } finally {
      event.target.value = '';
    }
  }

  async function loadOmrWorkspace(examId) {
    setOmrExam(examId);
    setReceivedSheets([]); setReviewQueue([]); setOmrMetrics(null); setSelectedScan(''); setSelectedReviewItem(null); setScanPreviewUrl('');
    if (!examId) return;
    setOmrBusy(true);
    try {
      const [sheets, queue, quality] = await Promise.all([
        request(`/api/v1/exams/${examId}/received-answer-sheets`),
        request(`/api/v1/exams/${examId}/omr-review-queue`),
        request(`/api/v1/exams/${examId}/omr-quality-summary`)
      ]);
      setReceivedSheets(sheets.items || []);
      setReviewQueue(queue.items || []);
      setOmrMetrics(quality.metrics || null);
    } catch (e) { setNotice(e.message); }
    finally { setOmrBusy(false); }
  }

  async function runOmr(sheetId) {
    setOmrBusy(true);
    try {
      const result = await request(`/api/v1/answer-sheets/${sheetId}/omr-runs`, { method: 'POST' });
      setNotice(`تم تشغيل OMR وحفظ ${result.question_count} سؤال. ${result.requires_human_review ? 'توجد أسئلة تحتاج مراجعة بشرية.' : 'لم تظهر حالات مراجعة آلية.'}`);
      await loadOmrWorkspace(omrExam);
    } catch (e) { setNotice(e.message); }
    finally { setOmrBusy(false); }
  }

  async function submitOmrReview(item) {
    const choice = reviewChoices[item.question_result_id] || { decision: '', answer: '', note: '' };
    if (!choice.decision) {
      setNotice('اختر قرار المراجعة أولًا قبل الحفظ.');
      return;
    }
    if (choice.decision === 'corrected' && !String(choice.answer || '').trim()) {
      setNotice('أدخل الإجابة الصحيحة قبل حفظ التصحيح اليدوي.');
      return;
    }
    if (choice.decision === 'accepted' && (item.result_status !== 'ANSWER' || !item.predicted_answer)) {
      setNotice('لا يمكن اعتماد قراءة آلية غير واضحة.');
      return;
    }
    try {
      await request(`/api/v1/omr-question-results/${item.question_result_id}/review`, {
        method: 'POST', body: JSON.stringify({ decision: choice.decision, answer: choice.decision === 'corrected' ? choice.answer.trim().toUpperCase() : null, note: choice.note || null })
      });
      setNotice('تم حفظ قرار المراجعة وسجل التدقيق.');
      await loadOmrWorkspace(omrExam);
    } catch (e) { setNotice(e.message); }
  }

  async function loadExamResults(examId) {
    setResultsExam(examId);
    setSelectedResult(null);
    if (!examId) { setExamResults([]); return; }
    setResultsBusy(true);
    try {
      const data = await request(`/api/v1/exams/${examId}/results?status=all&limit=500`);
      setExamResults(data.items || []);
    } catch (e) { setNotice(e.message); }
    finally { setResultsBusy(false); }
  }

  async function prepareOmrGrades() {
    if (!resultsExam) return;
    setResultsBusy(true);
    try {
      const data = await request(`/api/v1/exams/${resultsExam}/omr-grades`, { method: 'POST' });
      setNotice(`تم إعداد ${data.created_count} نتيجة كمسودة. لا توجد نتائج منشورة.`);
      await loadExamResults(resultsExam);
    } catch (e) { setNotice(typeof e.message === 'string' ? e.message : JSON.stringify(e.message)); }
    finally { setResultsBusy(false); }
  }

  async function inspectExamResult(resultId) {
    try {
      const data = await request(`/api/v1/exam-results/${resultId}`);
      setSelectedResult(data);
      setResultNote('');
    } catch (e) { setNotice(e.message); }
  }

  async function transitionExamResult(action) {
    if (!selectedResult) return;
    setResultsBusy(true);
    try {
      const data = await request(`/api/v1/exam-results/${selectedResult.result_id}/${action}`, {
        method: 'POST',
        body: JSON.stringify({ note: resultNote || null })
      });
      setNotice(action === 'review' ? 'تم تسجيل المراجعة المستقلة.' : 'تم اعتماد النتيجة إداريًا.');
      await loadExamResults(resultsExam);
      await inspectExamResult(selectedResult.result_id);
    } catch (e) { setNotice(typeof e.message === 'string' ? e.message : JSON.stringify(e.message)); }
    finally { setResultsBusy(false); }
  }

  async function publishExamResults() {
    if (!resultsExam) return;
    if (!window.confirm('سيتم نشر نتائج جميع الطلاب المسجلين بعد التأكد من اعتمادها. هل تريد الاستمرار؟')) return;
    setResultsBusy(true);
    try {
      const data = await request(`/api/v1/exams/${resultsExam}/publish-results`, { method: 'POST' });
      setNotice(`تم نشر ${data.published_count} نتيجة.`);
      await refresh();
      await loadExamResults(resultsExam);
    } catch (e) { setNotice(typeof e.message === 'string' ? e.message : JSON.stringify(e.message)); }
    finally { setResultsBusy(false); }
  }

  async function exportPublishedGradedSheet(resultId) {
    setResultsBusy(true);
    try {
      const response = await fetch(API + '/api/v1/exam-results/' + resultId + '/graded-sheet.pdf', {
        headers: { Authorization: 'Bearer ' + token }
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        const detail = body.detail;
        throw new Error(typeof detail === 'string' ? detail : (detail?.message || 'تعذر تجهيز نسخة ورقة الإجابة بالدرجة'));
      }
      const blob = await response.blob();
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'graded-answer-sheet-' + resultId + '.pdf';
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
      setNotice('تم تجهيز النسخة الضوئية متضمنة الدرجة المنشورة.');
    } catch (e) { setNotice(e.message); }
    finally { setResultsBusy(false); }
  }

  async function exportPublishedGradedSheetsZip() {
    if (!resultsExam) return;
    setResultsBusy(true);
    try {
      const response = await fetch(API + '/api/v1/exams/' + resultsExam + '/graded-sheets.zip', {
        headers: { Authorization: 'Bearer ' + token }
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        const detail = body.detail;
        throw new Error(typeof detail === 'string' ? detail : (detail?.message || 'تعذر تصدير أوراق الإجابة بالدرجات'));
      }
      const blob = await response.blob();
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'exam-' + resultsExam + '-graded-sheets.zip';
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
      setNotice('تم تجهيز ملف ZIP لأوراق الإجابة المنشورة متضمنًا فهرس الطلاب والدرجات.');
    } catch (e) { setNotice(e.message); }
    finally { setResultsBusy(false); }
  }

  async function exportPublishedResultsCsv() {
    if (!resultsExam) return;
    setResultsBusy(true);
    try {
      const response = await fetch(API + '/api/v1/exams/' + resultsExam + '/results/export.csv', {
        headers: { Authorization: 'Bearer ' + token }
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        const detail = body.detail;
        throw new Error(typeof detail === 'string' ? detail : (detail?.message || 'تعذر تصدير النتائج'));
      }
      const blob = await response.blob();
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'exam-' + resultsExam + '-published-results.csv';
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
      setNotice('تم تجهيز ملف النتائج المنشورة بصيغة CSV.');
    } catch (e) { setNotice(e.message); }
    finally { setResultsBusy(false); }
  }

  function workflowStatusLabel(status) {
    return ({ draft: 'مسودة', reviewed: 'تمت المراجعة', approved: 'معتمدة', published: 'منشورة' })[status] || status || '—';
  }

  const menu = [
    ['overview', 'لوحة المعلومات', LayoutDashboard],
    ['faculties', 'إدارة الكليات', Building2],
    ['students', 'إدارة الطلاب', Users],
    ['seat-assignments', 'ربط أرقام الجلوس بالطلاب', Users],
    ['code-reader', 'قارئ QR والباركود', Search],
    ['exams', 'إدارة الامتحانات', ClipboardList],
    ['scanning', 'المسح واستقبال الأوراق', FileSpreadsheet],
    ['scanner-sessions', 'جلسات المسح', Activity],
    ['omr-review', 'مراجعة OMR', ClipboardCheck],
    ['results-workflow', 'إدارة واعتماد النتائج', ClipboardCheck],
    ['scanner-comparison', 'مقارنة الماسحات', Activity],
    ['reports', 'التقارير والنتائج', Activity],
    ['settings', 'الإعدادات', Settings]
  ];
  const title = menu.find(x => x[0] === active)?.[1] || 'لوحة المعلومات';
  const filteredExamResults = examResults.filter(result => {
    const query = resultsQuery.trim().toLocaleLowerCase('ar');
    const haystack = [result.student_code, result.full_name, workflowStatusLabel(result.workflow_status), result.grading_version]
      .filter(value => value !== null && value !== undefined).join(' ').toLocaleLowerCase('ar');
    return haystack.includes(query) &&
      (resultsStatusFilter === 'all' || result.workflow_status === resultsStatusFilter);
  });
  const pendingReviewQueue = reviewQueue.filter(item => !item.reviewed_at);
  const reviewedHistory = reviewQueue.filter(item => item.reviewed_at);
  const filteredScannerSessions = scannerSessions.filter(session => {
    const haystack = [session.scanner_code, session.scanner_model, session.source_device, session.operator_name]
      .filter(Boolean).join(' ').toLocaleLowerCase('ar');
    return haystack.includes(scannerSessionQuery.trim().toLocaleLowerCase('ar')) &&
      (scannerSessionStatus === 'all' || session.status === scannerSessionStatus);
  });

  const filteredSessionSheets = (selectedSessionDetail?.sheets || []).filter(sheet => {
    const query = sessionSheetQuery.trim().toLocaleLowerCase('ar');
    const haystack = [sheet.answer_sheet_id, sheet.form_serial, sheet.status]
      .filter(Boolean).join(' ').toLocaleLowerCase('ar');
    return haystack.includes(query);
  });

  const scannerSessionMetrics = scannerSessions.reduce((metrics, session) => {
    metrics.attempts += Number(session.total_pages || 0);
    metrics.accepted += Number(session.accepted_pages || 0);
    metrics.rejected += Number(session.rejected_pages || 0);
    metrics.failed += Number(session.failed_pages || 0);
    if (session.status === 'active') metrics.active += 1;
    if (session.status === 'completed') metrics.completed += 1;
    if (Number(session.rejected_pages || 0) > 0 || Number(session.failed_pages || 0) > 0) metrics.needsReview += 1;
    return metrics;
  }, { attempts: 0, accepted: 0, rejected: 0, failed: 0, active: 0, completed: 0, needsReview: 0 });
  const scannerUnclassified = Math.max(0, scannerSessionMetrics.attempts -
    scannerSessionMetrics.accepted - scannerSessionMetrics.rejected - scannerSessionMetrics.failed);
  const scannerPercent = value => scannerSessionMetrics.attempts
    ? `${(value / scannerSessionMetrics.attempts * 100).toFixed(1)}%`
    : '—';

  if (!token) return <div className="login-screen"><form className="login-card" onSubmit={login}><div className="login-brand"><img src="https://beta.psu.edu.eg/wp-content/uploads/2025/08/psu-logo.png" alt="شعار جامعة بورسعيد" /><div><span>جامعة بورسعيد</span><small>بوابة التصحيح الإلكتروني</small></div></div><h1>نظام التصحيح الإلكتروني</h1><p>منظومة جامعية لإدارة الامتحانات والتصحيح</p>{loginError && <div className="notice" role="alert" aria-live="assertive">{loginError}</div>}<label className="field">اسم المستخدم<input required autoComplete="username" value={loginUser} onChange={e=>setLoginUser(e.target.value)}/></label><label className="field">كلمة المرور<input required type="password" autoComplete="current-password" value={loginPass} onChange={e=>setLoginPass(e.target.value)}/></label><button className="primary">تسجيل الدخول</button></form></div>;

  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-mark"><img src="https://beta.psu.edu.eg/wp-content/uploads/2025/08/psu-logo.png" alt="شعار جامعة بورسعيد" /></div><div><b>نظام التصحيح الذكي</b><small>جامعة بورسعيد</small></div></div>
      <div className="nav-label">القائمة الرئيسية</div>
      <nav>{menu.map(([id, label, Icon]) => <button key={id} className={active === id ? 'nav-item selected' : 'nav-item'} onClick={() => setActive(id)}><Icon size={18}/><span>{label}</span></button>)}</nav>
      <div className="sidebar-foot"><ShieldCheck size={17}/><span>بيئة تطوير أولية</span></div>
    </aside>
    <main className="main-area">
      <header className="topbar"><div className="topbar-heading"><img src="https://beta.psu.edu.eg/wp-content/uploads/2025/08/psu-logo.png" alt="شعار جامعة بورسعيد" /><div><span className="eyebrow">جامعة بورسعيد · بوابة الإدارة المركزية</span><h1>{title}</h1></div></div><div className="top-actions"><span className={health === 'online' ? 'connection online' : 'connection'}>{health === 'online' ? <Wifi size={15}/> : <WifiOff size={15}/>} {health === 'online' ? 'الخادم متصل' : health === 'checking' ? 'جارٍ الفحص' : 'الخادم غير متصل'}</span><button className="icon-button" type="button" onClick={refresh} title="تحديث" aria-label="تحديث بيانات النظام" disabled={loading}><RefreshCw size={18} className={loading ? 'spin' : ''}/></button><button className="logout-button" type="button" onClick={logout}>تسجيل الخروج</button></div></header>
      <div className="content">
        {notice && <div className="notice" role="status" aria-live="polite" aria-atomic="true">{notice}</div>}
        {active === 'overview' && <><section className="welcome"><div><span>نظام إدارة الامتحانات والتصحيح الإلكتروني</span><h2>مرحبًا بك في منصة جامعة بورسعيد</h2><p>إدارة بيانات الكليات والطلاب والامتحانات من واجهة موحدة.</p></div><div className="welcome-icon"><img src="https://beta.psu.edu.eg/wp-content/uploads/2025/08/psu-logo.png" alt="شعار جامعة بورسعيد" /></div></section>
          <section className="stats"><Stat icon={Building2} label="الكليات المسجلة" value={faculties.length}/><Stat icon={Users} label="الطلاب المسجلون" value={students.length}/><Stat icon={ClipboardList} label="الامتحانات" value={exams.length}/><Stat icon={FileSpreadsheet} label="دفعات المسح" value="—"/></section>
          <section className="panel"><div className="panel-head"><div><h3>آخر الامتحانات</h3><p>الامتحانات المسجلة بالنظام</p></div><button className="text-button" onClick={() => setActive('exams')}>عرض الإدارة</button></div><ExamTable exams={exams.slice(0,5)}/></section>
          <div className="security-note"><ShieldCheck size={20}/><div><b>تنبيه أمني وتشغيلي</b><p>هذه نسخة تطوير. لا تستخدم بيانات طلاب حقيقية أو تعتمد درجات فعلية قبل استكمال تسجيل الدخول والصلاحيات والتدقيق الأمني والتحقق من محرك OMR.</p></div></div>
        </>}
        {active === 'faculties' && <section className="panel"><div className="panel-head"><div><h3>إدارة الكليات</h3><p>إضافة الكليات وعرض المسجل منها</p></div></div><form className="form-grid" onSubmit={addFaculty}><Field label="كود الكلية"><input required value={facultyCode} onChange={e=>setFacultyCode(e.target.value)} placeholder="مثال: FOS"/></Field><Field label="اسم الكلية"><input required value={facultyName} onChange={e=>setFacultyName(e.target.value)} placeholder="اسم الكلية"/></Field><button className="primary">إضافة كلية</button></form><DataTable headers={['الكود','اسم الكلية','الحالة']} rows={faculties.map(f=>[f.code,f.name_ar,f.is_active?'نشطة':'موقوفة'])}/></section>}
        {active === 'students' && <section className="panel"><div className="panel-head"><div><h3>إدارة الطلاب</h3><p>تسجيل طالب جديد واستيراد ملف CSV</p></div></div><form className="form-grid" onSubmit={addStudent}><Field label="الرقم الجامعي"><input required value={studentCode} onChange={e=>setStudentCode(e.target.value)}/></Field><Field label="اسم الطالب"><input required value={studentName} onChange={e=>setStudentName(e.target.value)}/></Field><Field label="الكلية"><select required value={studentFaculty} onChange={e=>setStudentFaculty(e.target.value)}><option value="">اختر الكلية</option>{faculties.map(f=><option key={f.id} value={f.id}>{f.name_ar}</option>)}</select></Field><button className="primary">تسجيل الطالب</button></form><form className="form-grid" onSubmit={importStudents}><Field label="كلية السجلات"><select required value={studentImportFaculty} onChange={e=>setStudentImportFaculty(e.target.value)}><option value="">اختر الكلية</option>{faculties.map(f=><option key={f.id} value={f.id}>{f.name_ar}</option>)}</select></Field><Field label="ملف CSV"><input required type="file" accept=".csv,text/csv" onChange={e=>setStudentImportFile(e.target.files?.[0] || null)}/></Field><div className="field"><span>الأعمدة المطلوبة</span><small dir="ltr">student_code,full_name,academic_year (optional)</small></div><button className="primary">استيراد الطلاب</button></form><div className="student-directory-tools"><label className="search-field"><Search size={17}/><input type="search" value={studentQuery} onChange={e=>setStudentQuery(e.target.value)} placeholder="ابحث بالاسم أو الرقم الجامعي..." aria-label="البحث في سجل الطلاب"/></label><span className="directory-count">عرض {students.filter(s=>`${s.student_code || ''} ${s.full_name || ''}`.toLocaleLowerCase('ar').includes(studentQuery.trim().toLocaleLowerCase('ar'))).length} من {students.length} طالب</span></div><DataTable headers={['الرقم الجامعي','اسم الطالب','الكلية']} rows={students.filter(s=>`${s.student_code || ''} ${s.full_name || ''}`.toLocaleLowerCase('ar').includes(studentQuery.trim().toLocaleLowerCase('ar'))).map(s=>[s.student_code,s.full_name,faculties.find(f=>f.id===s.faculty_id)?.name_ar || '—'])}/></section>}
        {active === 'seat-assignments' && <section className="panel"><div className="panel-head"><div><h3>ربط أرقام الجلوس بسجلات الطلاب</h3><p>توزيع رقم جلوس مستقل لكل طالب داخل كل امتحان، بالاعتماد على الرقم الجامعي المسجل.</p></div></div><div className="security-note"><ShieldCheck size={20}/><div><b>ضابط سلامة الهوية</b><p>لا يتم ربط ورقة الطالب تلقائيًا لمجرد قراءة رقم الجلوس. يجب أن يكون الطالب مسجلًا في الامتحان، وتُستخدم المطابقة كقرينة تحتاج تحققًا قبل اعتماد هوية الورقة. يظل رمز QR المعتمد هو مرجع هوية الورقة الحالي.</p></div></div><form className="form-grid" onSubmit={importSeatAssignments}><Field label="الامتحان"><select required value={seatMapExam} onChange={e=>setSeatMapExam(e.target.value)}><option value="">اختر امتحانًا معتمدًا أو مفتوحًا</option>{exams.filter(exam=>['approved','open'].includes(exam.status)).map(exam=><option key={exam.id} value={exam.id}>{exam.exam_title} · {exam.course_name}</option>)}</select></Field><Field label="ملف CSV لتوزيع أرقام الجلوس"><input required type="file" accept=".csv,text/csv" onChange={e=>setSeatMapFile(e.target.files?.[0] || null)}/></Field><div className="field"><span>صيغة الملف المطلوبة</span><small dir="ltr">seat_number,student_code</small><small>مثال: 0123,20260001</small></div><button className="primary" disabled={seatMapBusy || !seatMapExam || !seatMapFile}>{seatMapBusy ? 'جارٍ ربط أرقام الجلوس...' : 'استيراد وربط الأرقام'}</button></form><div className="panel-head"><div><h3>كشف توزيع أرقام الجلوس</h3><p>{seatAssignmentsLoading?'جارٍ تحميل التوزيع...':`عدد الطلاب المرتبطين: ${seatAssignments.length}`}</p></div></div><DataTable headers={['رقم الجلوس','الرقم الجامعي','اسم الطالب','تاريخ الربط']} rows={seatAssignments.map(item=>[item.seat_number,item.student_code,item.full_name,item.assigned_at ? new Date(item.assigned_at).toLocaleDateString('ar-EG') : '—'])}/></section>}
        {active === 'code-reader' && <section className="panel"><LiveCodeCamera onDetected={(items)=>{setCodeReadResult({status:items.length?'decoded':'no_code_found',count:items.length,items,notice:'تمت القراءة محليًا من كاميرا الجهاز. محتوى الرمز غير موثوق ولا يثبت هوية الطالب.'});setCodeResolveResults({});}} /><div className="panel-head"><div><h3>قارئ QR والباركود</h3><p>قراءة الرموز من صورة ماسح مكتبي أو كاميرا الهاتف.</p></div></div><div className="security-note"><ShieldCheck size={20}/><div><b>تنبيه سلامة الهوية</b><p>النص المقروء بيانات غير موثوقة؛ لا يعتمد هوية الطالب ولا يحل محل QR الأمني المخصص لورقة الإجابة.</p></div></div><div className="field"><span>الامتحان (اختياري لمطابقة رقم الجلوس)</span><select value={codeResolveExam} onChange={e=>{setCodeResolveExam(e.target.value);setCodeResolveResults({});}}><option value="">بحث بالرقم الجامعي فقط</option>{exams.map(exam=><option key={exam.id} value={exam.id}>{exam.exam_title} · {exam.course_name}</option>)}</select></div><form className="form-grid" onSubmit={decodeCodes}><Field label="صورة الرمز"><input required type="file" accept="image/jpeg,image/png,image/tiff" capture="environment" onChange={e=>{setCodeImage(e.target.files?.[0] || null);setCodeReadResult(null);}}/></Field><div className="field"><span>الصيغ المدعومة</span><small>JPEG · PNG · TIFF (صفحة واحدة)</small><small>QR Code · Code 128/39 · EAN/UPC · Data Matrix · PDF417 · Aztec وغيرها مما يدعمه محرك ZXing.</small></div><button className="primary" disabled={codeReadBusy || !codeImage}>{codeReadBusy ? 'جارٍ تحليل الصورة...' : 'قراءة الرموز'}</button></form>{codeReadResult && <div className="code-reader-results"><div className="panel-head"><div><h3>نتيجة القراءة</h3><p>عدد الرموز: {codeReadResult.count} · حالة الصورة: {codeReadResult.status === 'decoded' ? 'تمت القراءة' : 'لم يُعثر على رمز'}</p></div></div>{codeReadResult.items.map((item,index)=><article className="code-reader-item" key={`${item.format}-${index}`}><b>{item.format}</b><code dir="auto">{item.text}</code><small>{item.position ? 'تم تحديد موضع الرمز في الصورة' : 'موضع الرمز غير متاح'}</small><button type="button" className="text-button" onClick={()=>resolveDecodedCode(item.text,index)}>مطابقة مع سجل الطلاب</button></article>)}<div className="code-history"><div className="panel-head"><div><h3>سجل عمليات القراءة</h3><p>آخر العمليات التي نفذتها، دون حفظ محتوى الأكواد المقروءة.</p></div><button type="button" className="text-button" onClick={loadCodeHistory}>تحديث السجل</button></div>{codeHistory.length ? codeHistory.map(entry=><div className="code-history-row" key={entry.id}><b>{new Date(entry.created_at).toLocaleString('ar-EG')}</b><span>{entry.symbol_count} رمز · {entry.formats.join('، ') || 'لا توجد رموز'}</span><small>{entry.status === 'decoded' ? 'تمت القراءة' : 'لم يُعثر على رمز'} · {entry.image_format || '—'}</small></div>) : <small>لا توجد عمليات قراءة مسجلة بعد. سيظهر السجل بعد أول عملية ناجحة في قراءة الصورة.</small>}</div>{codeReadResult.items.map((item,index)=>codeResolveResults[index] && <div className="code-reader-match" key={`match-${index}`}><b>{codeResolveResults[index].match_status === 'matched' ? 'تم العثور على سجل مطابق' : codeResolveResults[index].match_status === 'ambiguous' ? 'توجد أكثر من مطابقة' : 'لا يوجد سجل مطابق'}</b>{codeResolveResults[index].candidates.map(candidate=><p key={candidate.id}>{candidate.full_name} · {candidate.student_code}{candidate.seat_number ? ` · رقم الجلوس ${candidate.seat_number}` : ''}</p>)}<small>{codeResolveResults[index].notice}</small></div>)}<small>{codeReadResult.notice}</small></div>}</section>}
        {active === 'exams' && <section className="panel"><div className="panel-head"><div><h3>إدارة الامتحانات</h3><p>إنشاء المسودات وتجهيز المفتاح ومتابعة الحالة</p></div></div><form className="form-grid" onSubmit={addExam}><Field label="اسم الامتحان"><input required value={examTitle} onChange={e=>setExamTitle(e.target.value)}/></Field><Field label="المقرر"><input required value={examCourse} onChange={e=>setExamCourse(e.target.value)}/></Field><Field label="الكلية"><select required value={examFaculty} onChange={e=>setExamFaculty(e.target.value)}><option value="">اختر الكلية</option>{faculties.map(f=><option key={f.id} value={f.id}>{f.name_ar}</option>)}</select></Field><Field label="تاريخ الامتحان"><input required type="date" value={examDate} onChange={e=>setExamDate(e.target.value)}/></Field><Field label="عدد الأسئلة"><input type="number" min="1" max="500" required value={examQuestions} onChange={e=>setExamQuestions(e.target.value)}/></Field><Field label="الدرجة النهائية"><input type="number" min="1" required value={examMarks} onChange={e=>setExamMarks(e.target.value)}/></Field><button className="primary">إنشاء مسودة امتحان</button></form><ExamTable exams={exams}/><form className="form-grid answer-key-form" onSubmit={saveAnswerKey}><Field label="مسودة الامتحان"><select required value={answerKeyExam} onChange={e=>loadAnswerKey(e.target.value)}><option value="">اختر مسودة</option>{exams.filter(exam=>exam.status==='draft').map(exam=><option key={exam.id} value={exam.id}>{exam.exam_title}</option>)}</select></Field><Field label="مفتاح الإجابة (JSON: رقم السؤال ثم الإجابة)"><textarea required rows="7" dir="ltr" value={answerKeyText} onChange={e=>setAnswerKeyText(e.target.value)} placeholder={'{\n  \"1\": \"A\",\n  \"2\": \"B\"\n}'}/></Field><Field label="درجة كل سؤال (يجب أن يساوي المجموع الدرجة النهائية)"><textarea required rows="7" dir="ltr" value={questionMarksText} onChange={e=>setQuestionMarksText(e.target.value)} placeholder={'{\n  \"1\": 5,\n  \"2\": 5\n}'}/></Field><button className="primary" disabled={!answerKeyExam}>حفظ المفتاح والأوزان</button></form><form className="form-grid" onSubmit={advanceExamStatus}><Field label="تغيير حالة الامتحان"><select required value={statusExam} onChange={e=>setStatusExam(e.target.value)}><option value="">اختر الامتحان</option>{exams.filter(exam=>['draft','approved','open'].includes(exam.status)).map(exam=><option key={exam.id} value={exam.id}>{exam.exam_title} · {exam.status}</option>)}</select></Field><button className="primary" disabled={!statusExam}>تأكيد الانتقال للحالة التالية</button></form></section>}
        {active === 'reports' && <section className="panel"><div className="panel-head"><div><h3>التصحيح اليدوي</h3><p>إدخال الإجابات بعد إغلاق الامتحان؛ الخاطئة والفارغة بصفر</p></div></div>
          <section className="security-note"><ShieldCheck size={20}/><div><b>التسجيل الإداري المتأخر</b><p>يُستخدم فقط عند الحاجة لتصحيح يدوي لطلاب لم يُسجلوا قبل إغلاق الامتحان. يتطلب صلاحية إدارية وسببًا موثقًا، ولا يعيد فتح الامتحان أو يغيّر مفتاح الإجابة.</p></div></section>
          <form className="form-grid" onSubmit={lateEnrollStudent}>
            <Field label="الامتحان المغلق"><select required value={lateEnrollmentExam} onChange={e=>{setLateEnrollmentExam(e.target.value);setLateEnrollmentStudent('');}}><option value="">اختر الامتحان</option>{exams.filter(exam=>exam.status==='closed').map(exam=><option key={exam.id} value={exam.id}>{exam.exam_title} · {exam.question_count} سؤال</option>)}</select></Field>
            <Field label="الطالب المراد تسجيله"><select required value={lateEnrollmentStudent} onChange={e=>setLateEnrollmentStudent(e.target.value)}><option value="">اختر الطالب</option>{students.filter(student=>student.faculty_id===exams.find(exam=>exam.id===lateEnrollmentExam)?.faculty_id).map(student=><option key={student.id} value={student.id}>{student.student_code} · {student.full_name}</option>)}</select></Field>
            <Field label="سبب التسجيل المتأخر"><textarea required minLength="10" maxLength="1000" rows="3" value={lateEnrollmentReason} onChange={e=>setLateEnrollmentReason(e.target.value)} placeholder="اكتب سببًا إداريًا واضحًا للتسجيل المتأخر"/></Field>
            <button className="primary" disabled={lateEnrollmentBusy || !lateEnrollmentExam || !lateEnrollmentStudent || lateEnrollmentReason.trim().length<10}>{lateEnrollmentBusy ? 'جارٍ التسجيل...' : 'تسجيل إداري لأغراض التصحيح اليدوي'}</button>
          </form>
          <div className="divider"></div>
          <form className="form-grid" onSubmit={manuallyGrade}><Field label="الامتحان المغلق"><select required value={manualGradeExam} onChange={e=>{setManualGradeExam(e.target.value);setManualGradeResult(null);const exam=exams.find(item=>item.id===e.target.value);setManualAnswersText(exam?JSON.stringify(Object.fromEntries(Array.from({length:exam.question_count},(_,i)=>[String(i+1),null])),null,2):'');}}><option value="">اختر الامتحان</option>{exams.filter(exam=>exam.status==='closed').map(exam=><option key={exam.id} value={exam.id}>{exam.exam_title} · {exam.question_count} سؤال</option>)}</select></Field><Field label="الطالب"><select required value={manualGradeStudent} onChange={e=>setManualGradeStudent(e.target.value)}><option value="">اختر الطالب</option>{students.filter(student=>student.faculty_id===exams.find(exam=>exam.id===manualGradeExam)?.faculty_id).map(student=><option key={student.id} value={student.id}>{student.student_code} · {student.full_name}</option>)}</select></Field><Field label="إجابات الأسئلة بصيغة JSON (استخدم null للإجابة الفارغة)"><textarea required rows="8" dir="ltr" value={manualAnswersText} onChange={e=>setManualAnswersText(e.target.value)} placeholder={'{\n  \"1\": \"A\",\n  \"2\": null\n}'}/></Field><button className="primary" disabled={!manualGradeExam || !manualGradeStudent}>احتساب الدرجة</button></form>{manualGradeResult && <section className="security-note"><ShieldCheck size={20}/><div><b>النتيجة غير منشورة</b><p>الدرجة: {manualGradeResult.score} من {manualGradeResult.max_score} · الإجابات الصحيحة: {manualGradeResult.correct_count}</p></div></section>}</section>}
        {active === 'results-workflow' && <section className="panel">
          <div className="panel-head">
            <div><h3>إدارة النتائج واعتمادها ونشرها</h3><p>ربط نتائج OMR بالتصحيح الموزون، ثم المراجعة والاعتماد والنشر وفق فصل الصلاحيات.</p></div>
            <span className="tag">مسار اعتماد مستقل</span>
          </div>
          <div className="form-grid">
            <Field label="الامتحان المغلق">
              <select value={resultsExam} onChange={e=>loadExamResults(e.target.value)}>
                <option value="">اختر الامتحان</option>
                {exams.filter(exam=>['closed','published'].includes(exam.status)).map(exam=><option key={exam.id} value={exam.id}>{exam.exam_title} · {exam.status}</option>)}
              </select>
            </Field>
            <div className="field"><span>إجمالي النتائج</span><strong>{examResults.length}</strong></div>
            <div className="field"><span>مسودات</span><strong>{examResults.filter(x=>x.workflow_status==='draft').length}</strong></div>
            <div className="field"><span>بانتظار الاعتماد</span><strong>{examResults.filter(x=>x.workflow_status==='reviewed').length}</strong></div>
            <div className="field"><span>معتمدة</span><strong>{examResults.filter(x=>x.workflow_status==='approved').length}</strong></div>
            <div className="field"><span>منشورة</span><strong>{examResults.filter(x=>x.workflow_status==='published').length}</strong></div>
          </div>
          <div className="row-actions results-actions">
            <button className="primary" disabled={!resultsExam || resultsBusy || exams.find(x=>x.id===resultsExam)?.status!=='closed'} onClick={prepareOmrGrades}>إعداد المسودات من نتائج OMR</button>
            <button className="text-button" disabled={!resultsExam || resultsBusy} onClick={()=>loadExamResults(resultsExam)}>تحديث النتائج</button>
            <button className="text-button" disabled={!resultsExam || resultsBusy || exams.find(x=>x.id===resultsExam)?.status!=='published'} onClick={exportPublishedResultsCsv}>تصدير النتائج المنشورة CSV</button>
            <button className="text-button" disabled={!resultsExam || resultsBusy || exams.find(x=>x.id===resultsExam)?.status!=='published' || !examResults.some(x=>x.workflow_status==='published')} onClick={exportPublishedGradedSheetsZip}>تنزيل جميع الأوراق بالدرجات ZIP</button>
            <button className="primary" disabled={!resultsExam || resultsBusy || exams.find(x=>x.id===resultsExam)?.status!=='closed' || !examResults.length || examResults.some(x=>x.workflow_status!=='approved')} onClick={publishExamResults}>نشر النتائج المعتمدة</button>
          </div>
          {resultsBusy && <div className="notice">جارٍ تنفيذ العملية...</div>}
          <div className="results-directory-tools">
            <label className="search-field"><Search size={17}/><input type="search" value={resultsQuery} onChange={e=>setResultsQuery(e.target.value)} placeholder="ابحث بالاسم أو الرقم الجامعي..." aria-label="البحث في نتائج الطلاب"/></label>
            <label className="exam-status-filter"><span>حالة النتيجة</span><select value={resultsStatusFilter} onChange={e=>setResultsStatusFilter(e.target.value)} aria-label="تصفية النتائج حسب الحالة">
              <option value="all">كل الحالات</option><option value="draft">مسودة</option><option value="reviewed">تمت المراجعة</option><option value="approved">معتمدة</option><option value="published">منشورة</option>
            </select></label>
            <span className="directory-count">عرض {filteredExamResults.length} من {examResults.length} نتيجة</span>
          </div>
          <DataTable headers={['الرقم الجامعي','اسم الطالب','الدرجة','الحالة','إصدار التصحيح','التفاصيل']} rows={filteredExamResults.map(result=>[
            result.student_code, result.full_name, `${result.score} / ${result.max_score}`,
            workflowStatusLabel(result.workflow_status), result.grading_version,
            <button className="text-button" onClick={()=>inspectExamResult(result.id)}>عرض النتيجة</button>
          ])}/>
          {selectedResult && <section className="omr-quality-panel student-result-detail-panel">
            <div className="panel-head">
              <div><h3>تفاصيل نتيجة الطالب</h3><p>{selectedResult.student_code} · {selectedResult.student_name}</p></div>
              <div className="row-actions results-actions">
                <button className="text-button" onClick={()=>window.print()}>طباعة تقرير التفاصيل</button>
                <button className="text-button" onClick={()=>setSelectedResult(null)}>إغلاق التفاصيل</button>
              </div>
            </div>
            <div className="print-report-meta">
              <strong>جامعة بورسعيد</strong>
              <span>نظام التصحيح الإلكتروني — تقرير تفصيلي لنتيجة الطالب</span>
              <span>تاريخ إعداد التقرير: {new Date().toLocaleString('ar-EG')}</span>
            </div>
            <div className="omr-quality-grid">
              <div className="quality-metric"><small>الدرجة</small><strong>{selectedResult.score} / {selectedResult.max_score}</strong></div>
              <div className="quality-metric"><small>الحالة</small><strong>{workflowStatusLabel(selectedResult.workflow_status)}</strong></div>
              <div className="quality-metric"><small>الإجابات المتغيرة</small><strong>{(selectedResult.answers || []).filter(answer=>answer.answer_changed).length} ({(selectedResult.answers || []).length ? (((selectedResult.answers || []).filter(answer=>answer.answer_changed).length / (selectedResult.answers || []).length) * 100).toFixed(1) : "0.0"}%)</strong></div>
              <div className="quality-metric"><small>المراجعة والاعتماد</small><strong>{selectedResult.reviewed_by && selectedResult.approved_by ? 'مكتملان' : 'غير مكتمل'}</strong></div>
            </div>
            <div className="result-change-legend">
              <span className="change-badge">إجابة تغيرت بعد المراجعة</span>
              <span className="unchanged-badge">تمت مراجعتها دون تغيير</span>
            </div>
            <DataTable headers={['السؤال','قراءة OMR','إجابة المراجع','الإجابة المحتسبة','الإجابة النموذجية','صحيح؟','الدرجة','مؤشر الفارق الاسترشادي','حالة المراجعة','حالة التغيير']} rows={(selectedResult.answers || []).map(answer=>[
              answer.question_number, answer.detected_answer || 'فارغ',
              answer.reviewed_at ? (answer.reviewed_answer || 'فارغ') : 'لم تتم مراجعة الإجابة',
              answer.answer === '' || answer.answer === null ? 'فارغ' : (answer.answer || '—'),
              answer.correct_answer || '—', answer.is_correct ? 'نعم' : 'لا',
              `${answer.marks_awarded ?? 0} / ${answer.max_marks ?? 0}`,
              answer.confidence == null ? 'غير متاح' : `${(Number(answer.confidence) * 100).toFixed(1)}%`,
              answer.reviewed_at ? <span className="unchanged-badge">تمت المراجعة</span> : (answer.is_ambiguous ? <span className="change-badge">تحتاج مراجعة</span> : 'لا توجد إشارة غموض'),
              answer.answer_changed ? <span className="change-badge">تغيرت</span> : (answer.reviewed_at ? <span className="unchanged-badge">دون تغيير</span> : '—')
            ])}/>
            <p className="print-report-note">ملاحظة فنية: مؤشر الفارق الاسترشادي ناتج عن الفرق بين أعلى درجتين في قراءة العلامات، ولا يمثل احتمالًا إحصائيًا معايرًا لصحة القراءة.</p>
            <div className="workflow-timeline">
              <div className="panel-head"><div><h4>سجل المراجعة والاعتماد</h4><p>تسلسل الإجراءات المسجلة على هذه النتيجة</p></div></div>
              {(selectedResult.workflow_events || []).length > 0 ? <ol className="workflow-event-list">
                {(selectedResult.workflow_events || []).map((event,index)=><li key={`${event.action}-${index}`}>
                  <div className="workflow-event-marker"/>
                  <div className="workflow-event-content">
                    <strong>{event.label}</strong>
                    <span>{event.actor_name || 'اسم المستخدم غير متاح'}</span>
                    <time>{event.created_at ? new Date(event.created_at).toLocaleString('ar-EG') : 'التوقيت غير متاح'}</time>
                    {event.note && <p>{event.note}</p>}
                  </div>
                </li>)}
              </ol> : <p className="timeline-empty">لا توجد أحداث تدقيق متاحة لهذه النتيجة.</p>}
            </div>
            {selectedResult.workflow_status !== 'published' && <Field label="ملاحظة المراجع أو المعتمد">
              <textarea rows="2" value={resultNote} onChange={e=>setResultNote(e.target.value)} placeholder="ملاحظة إدارية اختيارية"/>
            </Field>}
            <div className="row-actions results-actions">
              {selectedResult.workflow_status==='draft' && <button className="primary" disabled={resultsBusy} onClick={()=>transitionExamResult('review')}>تسجيل المراجعة المستقلة</button>}
              {selectedResult.workflow_status==='reviewed' && <button className="primary" disabled={resultsBusy} onClick={()=>transitionExamResult('approve')}>اعتماد النتيجة</button>}
              {selectedResult.workflow_status==='published' && <button className="primary" disabled={resultsBusy} onClick={()=>exportPublishedGradedSheet(selectedResult.result_id)}>تنزيل الورقة الضوئية بالدرجة PDF</button>}
            </div>
            <p className="quality-caveat">لا يتم النشر من شاشة التفاصيل. النشر إجراء مستقل على مستوى الامتحان، ويتطلب اعتماد جميع نتائج الطلاب المسجلين.</p>
          </section>}
          {!resultsExam && <div className="empty-state compact"><p>اختر امتحانًا مغلقًا لعرض النتائج وتجهيز مسودات الدرجات.</p></div>}
          <div className="security-note"><ShieldCheck size={20}/><div><b>فصل المسؤوليات</b><p>إعداد الدرجة لا يعني اعتمادها. يجب أن يراجع شخص مستقل النتيجة، ثم يعتمدها مسؤول مختلف، ثم ينفذ مسؤول نشر مختلف عن المعتمد عملية النشر. يمنع الخادم النشر عند نقص نتيجة لأي طالب مسجل.</p></div></div>
        </section>}
        {active === 'scanning' && <>
          <section className="panel">
            <div className="panel-head"><div><h3>إصدار هوية ورقة الإجابة</h3><p>رمز QR عشوائي مرتبط بطالب وامتحان دون تضمين بياناته في الرمز</p></div></div>
            <form className="form-grid" onSubmit={issueAnswerSheetIdentity}>
              <Field label="الامتحان المفتوح"><select required value={identityExam} onChange={event=>{setIdentityExam(event.target.value);setIdentityStudent('');setIdentityTicket(null);}}><option value="">اختر الامتحان</option>{exams.filter(exam=>exam.status==='open').map(exam=><option key={exam.id} value={exam.id}>{exam.exam_title}</option>)}</select></Field>
              <Field label="الطالب"><select required value={identityStudent} onChange={event=>{setIdentityStudent(event.target.value);setIdentityTicket(null);}}><option value="">اختر الطالب</option>{students.filter(student=>student.is_active && student.faculty_id===exams.find(exam=>exam.id===identityExam)?.faculty_id).map(student=><option key={student.id} value={student.id}>{student.student_code} · {student.full_name}</option>)}</select></Field>
              <button className="primary" disabled={!identityExam || !identityStudent}>إصدار QR</button>
            </form>
            {identityTicket && <div className="identity-ticket"><img alt="رمز هوية ورقة الإجابة" src={`data:image/png;base64,${identityTicket.qrCodePngBase64}`}/><div><b>معرّف الورقة</b><small dir="ltr">{identityTicket.answerSheetId}</small><a className="text-button" download={`answer-sheet-${identityTicket.answerSheetId}.png`} href={`data:image/png;base64,${identityTicket.qrCodePngBase64}`}>تنزيل رمز QR</a></div></div>}
          </section>
          <section className="panel">
            <div className="panel-head"><div><h3>استقبال صورة الورقة</h3><p>التقاط مباشر بالكاميرا الخلفية لهواتف Android وiPhone، أو اختيار صورة من الجهاز</p></div></div>
            <form className="form-grid" onSubmit={receiveAnswerSheet}>
              <Field label="الامتحان"><select required value={intakeExam} onChange={event=>{setIntakeExam(event.target.value);setIntakeResult(null);setIntakeScanBatchId('');loadScannerSessions(event.target.value);}}><option value="">اختر الامتحان</option>{exams.filter(exam=>['open','closed'].includes(exam.status)).map(exam=><option key={exam.id} value={exam.id}>{exam.exam_title} · {exam.status}</option>)}</select></Field>
              <Field label="جلسة المسح (اختياري)"><select value={intakeScanBatchId} onChange={event=>setIntakeScanBatchId(event.target.value)} disabled={!intakeExam}><option value="">استقبال دون ربط بجلسة</option>{scannerSessions.filter(session=>session.status==='active').map(session=><option key={session.id} value={session.id}>{session.scanner_code} · {session.scanner_model}</option>)}</select></Field>
              <Field label="تصوير الورقة أو اختيار صورة (JPEG أو PNG)"><input required type="file" accept="image/jpeg,image/png" capture="environment" onChange={event=>setScanFile(event.target.files?.[0] || null)}/></Field>
              <button className="primary" disabled={!intakeExam || !scanFile}>رفع والتحقق</button>
            </form>
            {intakeResult && <div className="security-note"><ShieldCheck size={20}/><div><b>تم التحقق من التذكرة</b><p dir="ltr">{intakeResult.answer_sheet_id}</p></div></div>}
            <div className="security-note"><ShieldCheck size={20}/><div><b>حدود المسار</b><p>التحقق يربط رمز الورقة بالطالب والامتحان فقط؛ لا يثبت هوية حاملها ولا يقرأ الإجابات أو يصححها. لا تستخدم صورًا أو سجلات طلاب حقيقية.</p></div></div>
          </section>
        </>}


        {active === 'scanner-sessions' && <section className="panel">
          <div className="panel-head"><div><h3>إدارة جلسات المسح الضوئي</h3><p>فتح جلسة مرتبطة بامتحان وماسح ومشغل، ومتابعة الصفحات المقبولة والمرفوضة والفاشلة.</p></div><span className="tag">تشغيل وتتبع</span></div>
          <div className="form-grid">
            <Field label="الامتحان"><select value={sessionExam} onChange={event=>{setScannerSessionQuery('');setScannerSessionStatus('all');loadScannerSessions(event.target.value);}}><option value="">اختر الامتحان</option>{exams.filter(exam=>['open','closed'].includes(exam.status)).map(exam=><option key={exam.id} value={exam.id}>{exam.exam_title} · {exam.status}</option>)}</select></Field>
            <div className="field"><span>إجمالي الجلسات المسجلة</span><strong>{scannerSessionTotal}</strong></div>
            <div className="field"><span>جلسات نشطة (ضمن المحمّل)</span><strong>{scannerSessions.filter(session=>session.status==='active').length}</strong></div>
          </div>
          <section className="omr-quality-panel scanner-operations-panel">
            <div className="panel-head"><div><h3>مؤشرات تشغيل المسح</h3><p>تجميع وصفي للجلسات الظاهرة حاليًا، وليس قياسًا لدقة قراءة OMR.</p></div><span className="tag">بيانات تشغيلية</span></div>
            <div className="omr-quality-grid">
              <div className="quality-metric"><small>محاولات استقبال الصفحات</small><strong>{scannerSessionMetrics.attempts}</strong></div>
              <div className="quality-metric"><small>مقبولة · {scannerPercent(scannerSessionMetrics.accepted)}</small><strong>{scannerSessionMetrics.accepted}</strong></div>
              <div className="quality-metric"><small>مرفوضة · {scannerPercent(scannerSessionMetrics.rejected)}</small><strong>{scannerSessionMetrics.rejected}</strong></div>
              <div className="quality-metric"><small>فاشلة · {scannerPercent(scannerSessionMetrics.failed)}</small><strong>{scannerSessionMetrics.failed}</strong></div>
              <div className="quality-metric"><small>جلسات نشطة ضمن المحمّل</small><strong>{scannerSessionMetrics.active}</strong></div>
              <div className="quality-metric"><small>جلسات مكتملة ضمن المحمّل</small><strong>{scannerSessionMetrics.completed}</strong></div>
              <div className="quality-metric"><small>جلسات بها رفض أو فشل</small><strong>{scannerSessionMetrics.needsReview}</strong></div>
              <div className="quality-metric"><small>محاولات غير مصنفة حسابيًا</small><strong>{scannerUnclassified}</strong></div>
            </div>
            <p className="quality-caveat">النسب محسوبة من إجمالي محاولات استقبال الصفحات في الجلسات المحمّلة لهذا الامتحان فقط (حتى 100 جلسة حاليًا). قبول الصفحة يعني نجاح خطوة الاستقبال والتحقق الأولي، ولا يثبت جودة الصورة أو صحة قراءة الإجابات أو دقة التصحيح.</p>
          </section>
          {scannerAggregate && <section className="omr-quality-panel">
            <div className="panel-head"><div><h3>التقرير التجميعي للامتحان</h3><p>جميع جلسات هذا الامتحان، وليس أول 100 جلسة فقط.</p></div><div className="row-actions"><button className="text-button" disabled={sessionBusy} onClick={()=>loadScannerAggregate(sessionExam)}>تحديث التحليل</button><button className="text-button" disabled={sessionBusy} onClick={()=>exportScannerAggregate(sessionExam)}>تصدير CSV</button></div></div>
            <div className="omr-quality-grid">
              <div className="quality-metric"><small>إجمالي الجلسات</small><strong>{scannerAggregate.summary.sessions}</strong></div>
              <div className="quality-metric"><small>إجمالي المحاولات</small><strong>{scannerAggregate.summary.attempts}</strong></div>
              <div className="quality-metric"><small>مقبولة · {scannerAggregate.percentages_of_attempts.accepted}%</small><strong>{scannerAggregate.summary.accepted}</strong></div>
              <div className="quality-metric"><small>مرفوضة · {scannerAggregate.percentages_of_attempts.rejected}%</small><strong>{scannerAggregate.summary.rejected}</strong></div>
              <div className="quality-metric"><small>فاشلة · {scannerAggregate.percentages_of_attempts.failed}%</small><strong>{scannerAggregate.summary.failed}</strong></div>
              <div className="quality-metric"><small>غير مصنفة · {scannerAggregate.percentages_of_attempts.unclassified}%</small><strong>{scannerAggregate.summary.unclassified}</strong></div>
              <div className="quality-metric"><small>جلسات بها عدم اتساق في العدادات</small><strong>{scannerAggregate.summary.counter_mismatch_sessions}</strong></div>
            </div>
            <h4 className="subheading">حالة الجلسات</h4>
            <DataTable headers={['الحالة','عدد الجلسات']} rows={Object.entries(scannerAggregate.session_status_counts).map(([status,count])=>[status==='active'?'نشطة':status==='completed'?'مكتملة':status,count])}/>
            <h4 className="subheading">أسباب الرفض والفشل المسجلة</h4>
            <DataTable headers={['نوع الحدث','السبب','عدد الأحداث']} rows={scannerAggregate.reason_distribution.map(item=>[item.type,item.reason_code,item.count])}/>
            <h4 className="subheading">مقارنة الماسحات</h4>
            <DataTable headers={['كود الماسح','الطراز','الجلسات','المحاولات','مقبولة','مرفوضة','فاشلة','أحداث مدققة','تغطية التدقيق']} rows={scannerAggregate.scanner_comparison.map(item=>[item.scanner_code,item.scanner_model,item.sessions,item.attempts,item.accepted,item.rejected,item.failed,item.audited_reject_fail_events,item.audit_coverage])}/>
            <p className="quality-caveat">{scannerAggregate.interpretation_note} وتُعرض تغطية أسباب الرفض والفشل منفصلة؛ غياب حدث مدقق لا يعني عدم وقوع مشكلة.</p>
          </section>}
          <div className="scanner-session-tools">
            <label className="search-field"><Search size={17}/><input type="search" value={scannerSessionQuery} onChange={event=>setScannerSessionQuery(event.target.value)} placeholder="ابحث بكود الماسح أو الطراز أو المشغل أو الموقع..." aria-label="البحث في جلسات المسح"/></label>
            <label className="exam-status-filter"><span>حالة الجلسة</span><select value={scannerSessionStatus} onChange={event=>setScannerSessionStatus(event.target.value)} aria-label="تصفية جلسات المسح حسب الحالة"><option value="all">كل الحالات</option><option value="active">نشطة</option><option value="completed">مكتملة</option></select></label>
            <span className="directory-count">عرض {filteredScannerSessions.length} من {scannerSessions.length} جلسة محمّلة</span>
          </div>
          <form className="form-grid" onSubmit={createScannerSession}>
            <Field label="كود الماسح"><input required minLength="2" maxLength="60" value={scannerCode} onChange={event=>setScannerCode(event.target.value)} placeholder="SCN-01"/></Field>
            <Field label="طراز الماسح أو الهاتف"><input required minLength="2" maxLength="160" value={scannerModel} onChange={event=>setScannerModel(event.target.value)} placeholder="مثال: Toshiba e-STUDIO 3008A أو iPhone camera"/></Field>
            <Field label="مصدر الجهاز أو موقعه (اختياري)"><input maxLength="150" value={scannerSourceDevice} onChange={event=>setScannerSourceDevice(event.target.value)} placeholder="مثال: iPhone / Android · لجنة 1"/></Field>
            <button className="primary" disabled={!sessionExam || sessionBusy}>بدء جلسة المسح</button>
          </form>
          {sessionBusy && <div className="notice">جارٍ تنفيذ الطلب...</div>}
          <DataTable headers={['كود الماسح','الطراز','المشغل','الحالة','إجمالي المحاولات','مقبولة','مرفوضة','فاشلة','بدء الجلسة','الإجراءات']} rows={filteredScannerSessions.map(session=>[
            session.scanner_code || '—', session.scanner_model || '—', session.operator_name || session.source_device || '—',
            session.status==='active'?'نشطة':session.status==='completed'?'مكتملة':session.status,
            session.total_pages, session.accepted_pages, session.rejected_pages, session.failed_pages,
            session.started_at ? new Date(session.started_at).toLocaleString('ar-EG') : '—',
            <div className="row-actions"><button className="text-button" onClick={()=>inspectScannerSession(session.id)}>التفاصيل</button>{session.status==='active' && <button className="primary small-button" disabled={sessionBusy} onClick={()=>completeScannerSession(session.id)}>إنهاء</button>}</div>
          ])}/>
          {selectedSessionDetail && <section className="omr-quality-panel">
            <div className="panel-head"><div><h3>تفاصيل الجلسة</h3><p dir="ltr">{selectedSessionDetail.session.id}</p></div><div className="row-actions"><button className="text-button" disabled={sessionBusy} onClick={()=>exportScannerSessionReport(selectedSessionDetail.session.id)}>تصدير التقرير CSV</button><button className="text-button" onClick={()=>{setSelectedSessionDetail(null);setSessionSheetQuery('');}}>إغلاق</button></div></div>
            <div className="omr-quality-grid">
              <div className="quality-metric"><small>كود الماسح</small><strong>{selectedSessionDetail.session.scanner_code || '—'}</strong></div>
              <div className="quality-metric"><small>طراز الماسح</small><strong>{selectedSessionDetail.session.scanner_model || '—'}</strong></div>
              <div className="quality-metric"><small>المشغل</small><strong>{selectedSessionDetail.session.operator_name || '—'}</strong></div>
              <div className="quality-metric"><small>مصدر الجهاز / الموقع</small><strong>{selectedSessionDetail.session.source_device || '—'}</strong></div>
              <div className="quality-metric"><small>حالة الجلسة</small><strong>{selectedSessionDetail.session.status || '—'}</strong></div>
              <div className="quality-metric"><small>بدء الجلسة</small><strong>{selectedSessionDetail.session.started_at ? new Date(selectedSessionDetail.session.started_at).toLocaleString('ar-EG') : '—'}</strong></div>
              <div className="quality-metric"><small>انتهاء الجلسة</small><strong>{selectedSessionDetail.session.completed_at ? new Date(selectedSessionDetail.session.completed_at).toLocaleString('ar-EG') : '—'}</strong></div>
              <div className="quality-metric"><small>إجمالي الصفحات</small><strong>{selectedSessionDetail.session.total_pages}</strong></div>
              <div className="quality-metric"><small>مقبولة</small><strong>{selectedSessionDetail.session.accepted_pages}</strong></div>
              <div className="quality-metric"><small>مرفوضة</small><strong>{selectedSessionDetail.session.rejected_pages}</strong></div>
              <div className="quality-metric"><small>فاشلة</small><strong>{selectedSessionDetail.session.failed_pages}</strong></div>
              <div className="quality-metric"><small>عدد الأوراق المرتبطة</small><strong>{selectedSessionDetail.sheet_count}</strong></div>
            </div>
            <div className="scanner-session-tools">
              <label className="search-field"><Search size={17}/><input type="search" value={sessionSheetQuery} onChange={event=>setSessionSheetQuery(event.target.value)} placeholder="ابحث بمعرّف الورقة أو الرقم التسلسلي أو الحالة..." aria-label="البحث في أوراق جلسة المسح"/></label>
              <span className="directory-count">عرض {filteredSessionSheets.length} من {selectedSessionDetail.sheet_count} ورقة</span>
            </div>
            <DataTable headers={['معرّف الورقة','الرقم التسلسلي','الحالة','وقت الاستلام']} rows={filteredSessionSheets.map(sheet=>[sheet.answer_sheet_id,sheet.form_serial,sheet.status,sheet.received_at?new Date(sheet.received_at).toLocaleString('ar-EG'):'—'])}/>
            <h4 className="subheading">السجل الزمني وأحداث التدقيق</h4>
            {(selectedSessionDetail.events || []).length > 0 ? <>
              <DataTable headers={['الحدث','المستخدم','سبب الرفض / الفشل','التوقيت']} rows={(selectedSessionDetail.events || []).map(event=>[
                ({
                  'scanner_session.started':'بدء جلسة المسح',
                  'scanner_session.completed':'إنهاء جلسة المسح',
                  'answer_sheet.received':'استلام ورقة إجابة',
                  'scanner_page.rejected':'رفض صفحة',
                  'scanner_page.failed':'فشل معالجة صفحة'
                })[event.action] || event.action,
                event.actor_name || '—',
                event.reason_code || '—',
                event.created_at ? new Date(event.created_at).toLocaleString('ar-EG') : '—'
              ])}/>
              {selectedSessionDetail.events_truncated && <p className="quality-caveat">تم عرض أحدث 200 حدث فقط من سجل هذه الجلسة.</p>}
            </> : <div className="empty-state compact"><p>لا توجد أحداث تدقيق مرتبطة بهذه الجلسة؛ قد تكون جلسة قديمة سبقت تفعيل تسجيل هذه الأحداث.</p></div>}
            <p className="quality-caveat">السجل يعرض الأحداث المسجلة فعليًا فقط. استلام الورقة لا يعني اجتياز قراءة OMR أو اعتماد صحة الإجابات.</p>
          </section>}
          <div className="security-note"><ShieldCheck size={20}/><div><b>تنبيه تشغيلي</b><p>كود الماسح والطراز يُدخلان بواسطة المشغل حاليًا ولا يتم التحقق منهما تلقائيًا من تعريف Windows. العدادات تصف محاولات استقبال الصفحات وليست اعتمادًا لجودة الماسح.</p></div></div>
        </section>}
        {active === 'omr-review' && <section className="panel">
          <div className="panel-head"><div><h3>تشغيل OMR والمراجعة البشرية</h3><p>اختر امتحانًا لعرض الأوراق المستلمة، وتشغيل القراءة، ومراجعة الحالات غير الواضحة.</p></div><button className="text-button" onClick={() => loadOmrWorkspace(omrExam)} disabled={!omrExam || omrBusy}>تحديث البيانات</button></div>
          <div className="form-grid">
            <Field label="الامتحان"><select value={omrExam} onChange={e=>loadOmrWorkspace(e.target.value)}><option value="">اختر الامتحان</option>{exams.filter(exam=>['open','closed'].includes(exam.status)).map(exam=><option key={exam.id} value={exam.id}>{exam.exam_title} · {exam.status}</option>)}</select></Field>
            <div className="field"><span>الأوراق المستلمة</span><strong>{receivedSheets.length}</strong></div>
            <div className="field"><span>بانتظار المراجعة</span><strong>{pendingReviewQueue.length}</strong></div><div className="field"><span>تمت مراجعتها</span><strong>{reviewedHistory.length}</strong></div>
          </div>
          {omrMetrics && <section className="omr-quality-panel">
            <div className="panel-head"><div><h3>مؤشرات جودة سير التصحيح</h3><p>ملخص أحدث تشغيل لكل ورقة مستلمة، مع فصل القراءة الآلية عن قرارات المراجعين.</p></div><span className="tag">مؤشرات وصفية</span></div>
            <div className="omr-quality-grid">
              <div className="quality-metric"><small>إجمالي الأسئلة المعالجة</small><strong>{omrMetrics.total_questions}</strong></div>
              <div className="quality-metric"><small>قراءة آلية واضحة</small><strong>{omrMetrics.machine_answer_count}</strong></div>
              <div className="quality-metric"><small>بانتظار المراجعة</small><strong>{omrMetrics.pending_review_count}</strong></div>
              <div className="quality-metric"><small>تمت مراجعتها</small><strong>{omrMetrics.reviewed_count}</strong></div>
              <div className="quality-metric"><small>تصحيح يدوي</small><strong>{omrMetrics.corrected_count}</strong></div>
              <div className="quality-metric"><small>تأكيد إجابة فارغة</small><strong>{omrMetrics.marked_blank_count}</strong></div>
              <div className="quality-metric"><small>تغيرت عن قراءة المحرك</small><strong>{omrMetrics.changed_count}</strong></div>
              <div className="quality-metric"><small>لم تتغير بعد المراجعة</small><strong>{omrMetrics.unchanged_count}</strong></div>
              <div className="quality-metric"><small>فارغ آليًا</small><strong>{omrMetrics.blank_count}</strong></div>
              <div className="quality-metric"><small>اختيارات متعددة آليًا</small><strong>{omrMetrics.multiple_count}</strong></div>
              <div className="quality-metric"><small>مراجعة إضافية آلية</small><strong>{omrMetrics.review_count}</strong></div>
              <div className="quality-metric"><small>اتفاق القراءة بعد المراجعة</small><strong>{omrMetrics.reviewed_agreement_rate===null?'—':(Number(omrMetrics.reviewed_agreement_rate)*100).toFixed(1)+'%'}</strong></div>
            </div>
            <p className="quality-caveat">{omrMetrics.interpretation_note} متوسط الثقة المعروض من المحرك: {omrMetrics.mean_engine_confidence===null?'غير متاح':Number(omrMetrics.mean_engine_confidence).toFixed(3)}، وهو غير معاير ميدانيًا.</p>
          </section>}
          {omrBusy && <div className="notice">جارٍ تنفيذ الطلب...</div>}
          <h3 className="subheading">الأوراق المتاحة للتشغيل</h3>
          <DataTable headers={['الطالب المسجل','الرقم الجامعي','رقم الجلوس المقروء','الطالب حسب رقم الجلوس','مطابقة الهوية','نموذج الإجابة','حالة قراءة الهوية','آخر تشغيل','الإجراء']} rows={receivedSheets.map(sheet=>[
            sheet.full_name, sheet.student_code, sheet.detected_seat_number || '—',
            sheet.seat_mapped_student_code ? `${sheet.seat_mapped_student_name} · ${sheet.seat_mapped_student_code}` : 'غير مربوط',
            sheet.seat_identity_match_status==='MATCH'?'متطابق':sheet.seat_identity_match_status==='MISMATCH'?'تعارض مع الطالب المسجل':sheet.seat_identity_match_status==='UNMAPPED'?'رقم غير موزع':'لم يُقرأ',
            sheet.detected_form_number || '—',
            sheet.identity_status==='OK'?'مقروءة':sheet.identity_status==='REVIEW'?'تحتاج فحصًا': 'غير مهيأة',
            sheet.latest_run_status || 'لم تُعالج',
            <div className="row-actions"><button className="text-button" onClick={()=>setSelectedScan(sheet.answer_sheet_id)}>عرض الصورة</button><button className="primary small-button" disabled={omrBusy || ['running','review_required'].includes(sheet.latest_run_status)} onClick={()=>runOmr(sheet.answer_sheet_id)}>{sheet.latest_run_status==='review_required'?'بانتظار المراجعة':sheet.latest_run_status==='running'?'جارٍ التشغيل':'تشغيل OMR'}</button></div>
          ])}/>
          {selectedScan && <div className="scan-preview"><div className="panel-head"><div><h3>المراجعة البصرية للصورة بعد تصحيح المنظور</h3><p dir="ltr">{selectedScan}</p>{selectedReviewItem && <p>السؤال {selectedReviewItem.question_number} · القراءة الآلية: {selectedReviewItem.predicted_answer || 'غير واضحة'} · الثقة: {(Number(selectedReviewItem.confidence || 0)*100).toFixed(1)}%</p>}</div><button className="text-button" onClick={()=>{setSelectedScan('');setSelectedReviewItem(null);setScanZoom(1);}}>إغلاق</button></div>{scanPreviewUrl ? <><div className="scan-zoom-toolbar"><span>تكبير موضع السؤال</span><button type="button" className="text-button" onClick={()=>setScanZoom(v=>Math.max(1,Number((v-0.5).toFixed(1))))} disabled={scanZoom<=1}>−</button><strong>{scanZoom.toFixed(1)}×</strong><button type="button" className="text-button" onClick={()=>setScanZoom(v=>Math.min(5,Number((v+0.5).toFixed(1))))} disabled={scanZoom>=5}>+</button><button type="button" className="text-button" onClick={()=>setScanZoom(1)}>عرض كامل</button><input aria-label="مستوى تكبير الصورة" type="range" min="1" max="5" step="0.5" value={scanZoom} onChange={e=>setScanZoom(Number(e.target.value))}/></div><div className="scan-image-stage">{(()=>{const q=(selectedReviewItem?.template_layout?.questions || []).find(x=>Number(x.question_no)===Number(selectedReviewItem?.question_number));const rois=Object.values(q?.options || {});const center=rois.length?[(Math.min(...rois.map(r=>r[0]))+Math.max(...rois.map(r=>r[0]+r[2])))/2,(Math.min(...rois.map(r=>r[1]))+Math.max(...rois.map(r=>r[1]+r[3])))/2]:[0.5,0.5];return <div className="scan-zoom-layer" style={{'--scan-zoom':scanZoom,'--scan-origin':(center[0]*100)+'% '+(center[1]*100)+'%'}}><img src={scanPreviewUrl} alt="صورة ورقة الإجابة الممسوحة"/>{selectedReviewItem && (q ? <div className="roi-overlay" aria-label="مناطق اختيارات السؤال">{Object.entries(q.options || {}).map(([option,roi])=><div key={option} className={'roi-marker '+(option===selectedReviewItem.predicted_answer?'roi-predicted':'')} style={{left:(roi[0]*100)+'%',top:(roi[1]*100)+'%',width:(roi[2]*100)+'%',height:(roi[3]*100)+'%'}}><span>{option}</span></div>)}</div> : <p className="roi-warning">لم تتوفر إحداثيات السؤال في القالب لهذه النتيجة.</p>)}</div>;})()}</div></> : <p>جارٍ تحميل الصورة...</p>}<p className="scan-legend"><span className="legend-box"/> مناطق الاختيارات المحددة من القالب <span className="legend-box predicted"/> الاختيار الذي قرأه المحرك</p></div>}
          <h3 className="subheading">الأسئلة التي تحتاج مراجعة بشرية ({pendingReviewQueue.length})</h3>
          {pendingReviewQueue.length===0 ? <div className="empty-state compact"><p>لا توجد أسئلة معلقة للمراجعة في هذا الامتحان.</p></div> : <div className="review-list">{pendingReviewQueue.map(item=>{
            const choice=reviewChoices[item.question_result_id] || {decision:'',answer:'',note:''};
            return <article className="review-card" key={item.question_result_id}>
              <div className="review-meta"><b>السؤال {item.question_number}</b><span className={'status-pill '+item.result_status.toLowerCase()}>{item.result_status}</span><small>درجة ثقة المحرك: {Number(item.confidence).toFixed(3)}</small></div>
              <p>قراءة المحرك: <b>{item.predicted_answer || 'لا توجد قراءة واضحة'}</b></p>
              <p>رقم الجلوس المقروء: <b>{item.detected_seat_number || 'غير متاح'}</b> · نموذج الإجابة: <b>{item.detected_form_number || 'غير متاح'}</b> · حالة قراءة الهوية: <b>{item.identity_status==='OK'?'مقروءة':item.identity_status==='REVIEW'?'تحتاج فحصًا':'غير مهيأة'}</b></p>
              {item.review_reason && <p className="review-reason">{item.review_reason}</p>}
              <button className="text-button visual-inspect" onClick={()=>{setSelectedScan(item.answer_sheet_id);setSelectedReviewItem(item);setScanZoom(3);}}>فحص موضع الإجابة على الصورة</button>
              <div className="review-controls">
                <label className="field"><span>قرار المراجع</span><select required value={choice.decision} onChange={e=>setReviewChoices(prev=>({...prev,[item.question_result_id]:{...choice,decision:e.target.value}}))}><option value="" disabled>اختر قرار المراجعة</option><option value="accepted" disabled={item.result_status!=='ANSWER'}>اعتماد القراءة الآلية</option><option value="corrected">تصحيح الإجابة</option><option value="marked_blank">اعتبار السؤال فارغًا</option></select></label>
                {choice.decision==='corrected' && <label className="field"><span>الإجابة بعد المراجعة</span><input value={choice.answer} onChange={e=>setReviewChoices(prev=>({...prev,[item.question_result_id]:{...choice,answer:e.target.value.toUpperCase()}}))} placeholder="A / B / C / D"/></label>}
                <label className="field"><span>ملاحظة (اختياري)</span><input value={choice.note || ''} onChange={e=>setReviewChoices(prev=>({...prev,[item.question_result_id]:{...choice,note:e.target.value}}))}/></label>
                <button className="primary" disabled={!choice.decision || (choice.decision==='corrected' && !String(choice.answer || '').trim()) || (choice.decision==='accepted' && item.result_status!=='ANSWER')} onClick={()=>submitOmrReview(item)}>حفظ قرار المراجعة</button>
              </div>
            </article>;
          })}</div>}
          <h3 className="subheading">سجل المراجعة والمقارنة ({reviewedHistory.length})</h3>
          {reviewedHistory.length===0 ? <div className="empty-state compact"><p>ستظهر هنا الأسئلة بعد حفظ قرارات المراجعين.</p></div> : <div className="review-history-list">{reviewedHistory.map(item=>{
            const before=item.predicted_answer || 'لا توجد قراءة';
            const after=item.reviewed_answer === '' ? 'فارغ' : (item.reviewed_answer || 'غير مسجل');
            const changed=(item.predicted_answer || '') !== (item.reviewed_answer || '');
            const decisionLabel={accepted:'اعتماد القراءة',corrected:'تصحيح يدوي',marked_blank:'تأكيد الفراغ'}[item.last_review_decision] || 'مراجعة مسجلة';
            return <article className="review-history-card" key={item.question_result_id}>
              <div className="review-history-head"><b>السؤال {item.question_number}</b><span className={changed?'history-changed':'history-same'}>{changed?'تغيرت القراءة':'مطابقة لقراءة المحرك'}</span></div>
              <div className="review-comparison"><div><small>قراءة OMR</small><strong>{before}</strong></div><span className="comparison-arrow">←</span><div><small>قرار المراجع</small><strong>{after}</strong></div></div>
              <p className="history-decision">{decisionLabel} · {item.last_reviewer_name || 'مراجع مسجل'} · {item.last_review_event_at ? new Date(item.last_review_event_at).toLocaleString('ar-EG') : new Date(item.reviewed_at).toLocaleString('ar-EG')}</p>
              {item.review_note && <p className="history-note">ملاحظة: {item.review_note}</p>}
              <button className="text-button visual-inspect" onClick={()=>{setSelectedScan(item.answer_sheet_id);setSelectedReviewItem(item);setScanZoom(3);}}>عرض الورقة ومراجعة الموضع</button>
            </article>;
          })}</div>}
          <div className="security-note"><ShieldCheck size={20}/><div><b>تنبيه مهم</b><p>هذه الشاشة تحفظ نتائج OMR وقرارات المراجعين فقط. لا تنشئ درجات نهائية ولا تنشر نتائج للطلاب. يلزم التحقق من صورة المسح ومطابقة القراءة يدويًا قبل أي إجراء لاحق.</p></div></div>
        </section>}
        {active === 'scanner-comparison' && <section className="panel">
          <div className="panel-head"><div><h3>مقارنة أداء ماسحات OMR</h3><p>حمّل ملف field_omr_scanner_comparison.json الناتج من أداة التقرير الموحد. تتم القراءة داخل المتصفح ولا تُرفع الصورة أو البيانات إلى الخادم.</p></div></div>
          <div className="scanner-report-import">
            <label className="field"><span>ملف تقرير المقارنة (JSON)</span><input type="file" accept="application/json,.json" onChange={importScannerComparison}/></label>
            {scannerReport && <button type="button" className="text-button" onClick={()=>{setScannerReport(null);setScannerReportName('');}}>مسح التقرير المحمّل</button>}
          </div>
          {scannerReport && <>
            <div className="scanner-report-meta">
              <span><b>الملف:</b> {scannerReportName}</span>
              <span><b>نوع البيانات:</b> FIELD</span>
              <span><b>حالة الدليل:</b> {scannerReport.evidence_status === 'FIELD_EVIDENCE_PRESENT' ? 'توجد سجلات ميدانية' : 'لا توجد سجلات ميدانية'}</span>
            </div>
            <div className="omr-quality-grid scanner-coverage">
              <div className="quality-metric"><small>أوراق manifest</small><strong>{scannerReport.coverage.manifest_sheet_count ?? 0}</strong></div>
              <div className="quality-metric"><small>أوراق لها سجلات تشغيل</small><strong>{scannerReport.coverage.metrics_sheet_count ?? 0}</strong></div>
              <div className="quality-metric"><small>سجلات تشغيل مفقودة</small><strong>{scannerReport.coverage.missing_metrics_sheet_count ?? 0}</strong></div>
              <div className="quality-metric"><small>مجموعات ماسح × split</small><strong>{scannerReport.coverage.scanner_split_group_count ?? 0}</strong></div>
            </div>
            {scannerReport.evidence_status === 'FIELD_EVIDENCE_PRESENT' ? <>
              <h3 className="subheading">مقارنة الماسحات حسب مجموعة الاختبار</h3>
              <DataTable headers={['كود الماسح','الطراز','المجموعة','أوراق العينة','سجلات التشغيل','المفقود','نجاح التسجيل','تطابق السؤال','أخطاء صامتة','إحالة للمراجعة','P95 ms']} rows={scannerReport.scanner_comparison.map(row=>[
                row.scanner_code, row.scanner_model, row.split, row.manifest_sheet_count ?? 0,
                row.metrics_sheet_count ?? 0, row.missing_metrics_sheet_count ?? 0,
                row.registration_success_rate == null ? '—' : (Number(row.registration_success_rate)*100).toFixed(1)+'%',
                row.exact_match_rate == null ? '—' : (Number(row.exact_match_rate)*100).toFixed(1)+'%',
                row.silent_misread_count ?? '—',
                row.review_or_nonanswer_rate == null ? '—' : (Number(row.review_or_nonanswer_rate)*100).toFixed(1)+'%',
                row.processing_p95_ms ?? '—'
              ])}/>
              <div className="scanner-report-note"><b>أبعاد ظروف المسح المسجلة:</b> {(scannerReport.condition_dimensions || []).join('، ') || 'غير محددة'}.</div>
            </> : <div className="empty-state compact"><p>التقرير لا يحتوي على سجلات FIELD قابلة للمقارنة. لن تُعرض بيانات SYNTHETIC على أنها أداء ميداني.</p></div>}
            <div className="security-note"><ShieldCheck size={20}/><div><b>ضوابط قراءة التقرير</b><p>تُعرض CALIBRATION وTEST كمجموعتين منفصلتين. لا تُستخدم النتائج الإجمالية الوصفية لترتيب الماسحات أو اختيار العتبات. وجود بيانات ميدانية لا يعني اعتماد الماسح أو التصريح باستخدامه في امتحان رسمي.</p></div></div>
          </>}
          {!scannerReport && <div className="empty-state compact"><p>لم يتم تحميل تقرير بعد. أنشئ التقرير الموحد من ملفات نتائج التحقق الميداني ثم اختر ملف JSON هنا.</p></div>}
        </section>}
        {active === 'settings' && <section className="panel empty-state"><div className="empty-icon"><Settings size={30}/></div><h3>{title}</h3><p>هذه الوحدة ضمن مراحل التطوير التالية. لن يتم تفعيل المسح أو اعتماد النتائج قبل إتمام المعايرة والاختبارات والصلاحيات.</p><span className="tag">قيد التطوير</span></section>}
        <footer>جامعة بورسعيد · نظام التصحيح الإلكتروني الذكي <span>نسخة التطوير 0.1</span></footer>
      </div>
    </main>
  </div>;
}


function LiveCodeCamera({onDetected}) {
  const [cameraState,setCameraState] = useState('idle');
  const [cameraMessage,setCameraMessage] = useState('');
  const videoRef = React.useRef(null);
  const streamRef = React.useRef(null);
  const frameRef = React.useRef(0);
  const detectorRef = React.useRef(null);
  const stoppedRef = React.useRef(false);

  function stopCamera() {
    stoppedRef.current = true;
    if (frameRef.current) cancelAnimationFrame(frameRef.current);
    if (streamRef.current) streamRef.current.getTracks().forEach(track=>track.stop());
    streamRef.current = null;
    if (videoRef.current) videoRef.current.srcObject = null;
    setCameraState('idle');
  }

  async function startCamera() {
    setCameraMessage('');
    if (!navigator.mediaDevices?.getUserMedia) {
      setCameraMessage('المتصفح لا يتيح الكاميرا. افتح الموقع عبر HTTPS أو استخدم رفع صورة.');
      return;
    }
    if (!('BarcodeDetector' in window)) {
      setCameraMessage('ميزة القراءة المباشرة غير مدعومة في هذا المتصفح حاليًا. استخدم التقاط صورة من الهاتف أو رفع صورة.');
      return;
    }
    try {
      const supported = await window.BarcodeDetector.getSupportedFormats();
      const formats = ['qr_code','code_128','code_39','ean_13','ean_8','upc_a','upc_e','data_matrix','pdf417','aztec','codabar','itf'].filter(format=>supported.includes(format));
      if (!formats.length) throw new Error('لا توجد صيغ باركود مدعومة في المتصفح.');
      detectorRef.current = new window.BarcodeDetector({formats});
      const stream = await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'}},audio:false});
      streamRef.current = stream;
      stoppedRef.current = false;
      setCameraState('running');
      if (!videoRef.current) throw new Error('تعذر تهيئة نافذة الكاميرا.');
      videoRef.current.srcObject = stream;
      await videoRef.current.play();
      const scanFrame = async () => {
        if (stoppedRef.current || !videoRef.current || !detectorRef.current) return;
        try {
          if (videoRef.current.readyState >= 2) {
            const codes = await detectorRef.current.detect(videoRef.current);
            if (codes.length) {
              const items = codes.slice(0,20).map(code=>({
                format:String(code.format || 'UNKNOWN').toUpperCase(),
                text:code.rawValue || '',
                position:code.boundingBox ? {x:Math.round(code.boundingBox.x),y:Math.round(code.boundingBox.y),width:Math.round(code.boundingBox.width),height:Math.round(code.boundingBox.height)} : null
              })).filter(item=>item.text);
              if (items.length) {
                stopCamera();
                onDetected(items);
                return;
              }
            }
          }
        } catch (error) {
          setCameraMessage('حدث خطأ أثناء تحليل إطار الكاميرا. يمكنك استخدام رفع صورة بدلًا من ذلك.');
          stopCamera();
          return;
        }
        frameRef.current = requestAnimationFrame(scanFrame);
      };
      frameRef.current = requestAnimationFrame(scanFrame);
    } catch (error) {
      stopCamera();
      setCameraMessage(error?.message || 'تعذر تشغيل الكاميرا. تحقق من صلاحية الوصول.');
    }
  }

  useEffect(()=>()=>stopCamera(),[]);
  return <div className="live-code-camera">
    <div className="panel-head"><div><h3>المسح المباشر بكاميرا الهاتف</h3><p>تُحلل الإطارات داخل المتصفح دون رفع الفيديو إلى الخادم.</p></div></div>
    <div className="scanner-camera-actions">
      {cameraState==='running' ? <button type="button" className="text-button" onClick={stopCamera}>إيقاف الكاميرا</button> : <button type="button" className="primary" onClick={startCamera}>تشغيل الكاميرا الخلفية</button>}
      {cameraState==='running' && <span className="tag">الكاميرا تعمل · وجّه الرمز داخل الإطار</span>}
    </div>
    <video ref={videoRef} className="scanner-camera-preview" playsInline muted aria-label="معاينة كاميرا قراءة الباركود"/>
    {cameraMessage && <p className="form-notice" role="status">{cameraMessage}</p>}
    <small>يتطلب HTTPS وموافقة المستخدم. يعتمد المسح المباشر على دعم BarcodeDetector في المتصفح؛ عند عدم دعمه استخدم التقاط صورة أو رفع ملف.</small>
  </div>;
}

function Stat({icon:Icon,label,value}) { return <div className="stat-card"><div className="stat-icon"><Icon size={21}/></div><div><small>{label}</small><strong>{value}</strong></div></div>; }
function Field({label,children}) { return <label className="field"><span>{label}</span>{children}</label>; }
function DataTable({headers,rows}) { return <div className="table-wrap"><table><thead><tr>{headers.map(h=><th key={h}>{h}</th>)}</tr></thead><tbody>{rows.length ? rows.map((r,i)=><tr key={i}>{r.map((v,j)=><td key={j}>{v}</td>)}</tr>) : <tr><td colSpan={headers.length} className="no-data">لا توجد سجلات حتى الآن</td></tr>}</tbody></table></div>; }
function ExamTable({exams}) {
  const [query,setQuery] = useState('');
  const [status,setStatus] = useState('all');
  const statusLabels = {draft:'مسودة',approved:'معتمد',open:'مفتوح',closed:'مغلق',published:'منشور',archived:'مؤرشف'};
  const filtered = exams.filter(exam => {
    const text = [exam.exam_title,exam.course_name,exam.exam_date].filter(Boolean).join(' ').toLocaleLowerCase('ar');
    return text.includes(query.trim().toLocaleLowerCase('ar')) && (status==='all' || exam.status===status);
  });
  return <div className="exam-directory">
    <div className="exam-directory-tools">
      <label className="search-field"><Search size={17}/><input type="search" value={query} onChange={e=>setQuery(e.target.value)} placeholder="ابحث باسم الامتحان أو المقرر أو التاريخ..." aria-label="البحث في الامتحانات"/></label>
      <label className="exam-status-filter"><span>الحالة</span><select value={status} onChange={e=>setStatus(e.target.value)} aria-label="تصفية الامتحانات حسب الحالة">
        <option value="all">كل الحالات</option>{Object.entries(statusLabels).map(([key,label])=><option key={key} value={key}>{label}</option>)}
      </select></label>
      <span className="directory-count">عرض {filtered.length} من {exams.length} امتحان</span>
    </div>
    <DataTable headers={['اسم الامتحان','المقرر','التاريخ','الحالة']} rows={filtered.map(e=>[e.exam_title,e.course_name,e.exam_date,statusLabels[e.status] || e.status || '—'])}/>
  </div>;
}

createRoot(document.getElementById('root')).render(<App/>);