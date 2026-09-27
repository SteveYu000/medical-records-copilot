import { useEffect, useRef, useState } from 'react';
import { Alert, Badge, Button, Card, Divider, Input, Select, Space, Tag, Typography, message } from 'antd';
import { EditorContent, useEditor, type Editor } from '@tiptap/react';
import StarterKit from '@tiptap/starter-kit';
import {
  addManualEvent, addTranscript, confirmDraft, createEncounter, editDraft, getDrafts,
  getEvents, getHealth, getQuality, getTask, getTranscripts, reviewEvent, startDraft,
  startExtraction, uploadAudio,
  type Draft, type Encounter, type Event, type Health, type Quality, type Task, type Transcript,
} from './api';

const eventTypes = [
  ['chief_complaint', '主诉'], ['symptom', '症状'], ['history', '既往史'], ['allergy', '过敏史'],
  ['physical_exam', '查体'], ['test', '检查'], ['diagnosis', '诊断'], ['medication', '用药'],
  ['treatment', '治疗'], ['plan', '计划'], ['follow_up', '随访'],
];
const reviewedTerms = [
  { prefix: '神志', suffix: '清楚', label: '神志清楚' },
  { prefix: '神志', suffix: '不清', label: '神志不清' },
];
type Candidate = (typeof reviewedTerms)[number];

function initialDocument(text: string) {
  return {
    type: 'doc',
    content: text.split('\n').map((line) => ({
      type: 'paragraph',
      ...(line ? { content: [{ type: 'text', text: line }] } : {}),
    })),
  };
}

function App() {
  const [toast, toastContext] = message.useMessage();
  const [health, setHealth] = useState<Health | null>(null);
  const [encounter, setEncounter] = useState<Encounter | null>(null);
  const [patientRef, setPatientRef] = useState('DEMO-001');
  const [department, setDepartment] = useState('全科门诊');
  const [transcriptInput, setTranscriptInput] = useState('');
  const [transcripts, setTranscripts] = useState<Transcript[]>([]);
  const [events, setEvents] = useState<Event[]>([]);
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [quality, setQuality] = useState<Quality[]>([]);
  const [busy, setBusy] = useState(false);
  const [recording, setRecording] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [manualType, setManualType] = useState('chief_complaint');
  const [manualText, setManualText] = useState('');
  const [manualQuote, setManualQuote] = useState('');
  const [manualStatus, setManualStatus] = useState<string | null>(null);
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [candidateIndex, setCandidateIndex] = useState(0);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const candidateRef = useRef<Candidate[]>([]);
  const indexRef = useRef(0);
  const composingRef = useRef(false);
  const editorWrapRef = useRef<HTMLDivElement | null>(null);
  const [candidatePosition, setCandidatePosition] = useState({ left: 24, top: 48 });
  const currentDraft = drafts[0] ?? null;

  function updateCandidates(active: Editor) {
    if (composingRef.current || !active.state.selection.empty) {
      candidateRef.current = [];
      setCandidates([]);
      return;
    }
    const cursor = active.state.selection.$from;
    const before = cursor.parent.textBetween(0, cursor.parentOffset);
    const found = reviewedTerms.filter((term) => before.endsWith(term.prefix));
    candidateRef.current = found;
    indexRef.current = 0;
    setCandidateIndex(0);
    setCandidates(found);
    if (found.length && editorWrapRef.current) {
      const caret = active.view.coordsAtPos(active.state.selection.from);
      const box = editorWrapRef.current.getBoundingClientRect();
      setCandidatePosition({ left: Math.max(8, caret.left - box.left), top: caret.bottom - box.top + 5 });
    }
  }

  const editor = useEditor({
    extensions: [StarterKit],
    content: '',
    onUpdate: ({ editor: active }) => {
      setDirty(true);
      updateCandidates(active);
    },
  });

  useEffect(() => { getHealth().then(setHealth).catch(() => setHealth(null)); }, []);
  useEffect(() => {
    if (!editor || !currentDraft) return;
    editor.commands.setContent(initialDocument(currentDraft.content), { emitUpdate: false });
    setDirty(false);
    setCandidates([]);
  }, [editor, currentDraft?.id]);
  useEffect(() => {
    if (!encounter || !currentDraft) { setQuality([]); return; }
    getQuality(encounter.id, currentDraft.id).then(setQuality).catch(() => setQuality([]));
  }, [encounter?.id, currentDraft?.id]);

  async function guarded(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    try { await action(); }
    catch (error) { toast.error(error instanceof Error ? error.message : '操作失败'); }
    finally { setBusy(false); }
  }

  async function refresh(id: string) {
    const [nextTranscripts, nextEvents, nextDrafts] = await Promise.all([
      getTranscripts(id), getEvents(id), getDrafts(id),
    ]);
    setTranscripts(nextTranscripts);
    setEvents(nextEvents);
    setDrafts(nextDrafts);
  }

  async function awaitTask(task: Task) {
    let current = task;
    for (let attempts = 0; attempts < 90 && !['completed', 'failed'].includes(current.status); attempts++) {
      await new Promise((resolve) => setTimeout(resolve, 1000));
      current = await getTask(task.id);
    }
    if (current.status === 'failed') throw new Error(current.error ?? '任务失败');
    if (current.status !== 'completed') throw new Error('任务仍在运行，请稍后刷新');
  }

  async function createVisit() {
    await guarded(async () => {
      const next = await createEncounter(patientRef.trim(), department.trim());
      setEncounter(next);
      setTranscripts([]); setEvents([]); setDrafts([]); setQuality([]); setTranscriptInput('');
      toast.success('已建立演示就诊');
    });
  }

  async function saveTranscript() {
    if (!encounter || !transcriptInput.trim()) return;
    await guarded(async () => {
      await addTranscript(encounter.id, transcriptInput.trim());
      await refresh(encounter.id);
      setTranscriptInput('');
      toast.success('口述文本已保存');
    });
  }

  async function recordAudio() {
    if (!encounter) return;
    if (recording) { recorderRef.current?.stop(); setRecording(false); return; }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const preferred = ['audio/webm', 'audio/ogg', 'audio/mp4'].find((mime) => MediaRecorder.isTypeSupported(mime));
      const recorder = new MediaRecorder(stream, preferred ? { mimeType: preferred } : undefined);
      chunksRef.current = [];
      recorder.ondataavailable = (event) => { if (event.data.size) chunksRef.current.push(event.data); };
      recorder.onstop = () => {
        stream.getTracks().forEach((track) => track.stop());
        const extension = recorder.mimeType.includes('ogg') ? 'ogg' : recorder.mimeType.includes('mp4') ? 'm4a' : 'webm';
        const file = new File(chunksRef.current, `dictation.${extension}`, { type: recorder.mimeType });
        void guarded(async () => {
          const task = await uploadAudio(encounter.id, file);
          await awaitTask(task);
          await refresh(encounter.id);
          toast.success('录音已转写，请核对文本');
        });
      };
      recorderRef.current = recorder;
      recorder.start();
      setRecording(true);
    } catch (error) { toast.error(error instanceof Error ? error.message : '无法使用麦克风'); }
  }

  async function extract() {
    if (!encounter) return;
    await guarded(async () => {
      await awaitTask(await startExtraction(encounter.id));
      await refresh(encounter.id);
      toast.success('临床事件已抽取，请逐条确认');
    });
  }

  async function addEvent() {
    if (!encounter || !transcripts.length) return;
    await guarded(async () => {
      await addManualEvent(encounter.id, {
        transcript_id: transcripts[transcripts.length - 1].id,
        type: manualType, text: manualText.trim(), source_quote: manualQuote.trim(),
        status: manualType === 'test' ? manualStatus : null,
        polarity: 'unknown', certainty: 'confirmed',
      });
      await refresh(encounter.id);
      setManualText(''); setManualQuote('');
      toast.success('事件已加入待确认列表');
    });
  }

  async function review(event: Event, status: 'confirmed' | 'rejected') {
    if (!encounter) return;
    await guarded(async () => {
      await reviewEvent(encounter.id, event.id, status);
      await refresh(encounter.id);
    });
  }

  async function generate() {
    if (!encounter) return;
    await guarded(async () => {
      await awaitTask(await startDraft(encounter.id));
      await refresh(encounter.id);
      toast.success(health?.chat_configured ? '病历草稿已生成' : '已按医生确认事件生成演示草稿');
    });
  }

  async function saveDraft() {
    if (!encounter || !currentDraft || !editor) return;
    await guarded(async () => {
      const next = await editDraft(encounter.id, currentDraft.id, editor.getText({ blockSeparator: '\n' }), currentDraft.version);
      setDrafts([next, ...drafts]);
      setDirty(false);
      toast.success('修改已保存为新版本');
    });
  }

  async function confirm() {
    if (!encounter || !currentDraft) return;
    if (dirty) { toast.warning('请先保存编辑内容'); return; }
    await guarded(async () => {
      const next = await confirmDraft(encounter.id, currentDraft.id, currentDraft.version);
      setDrafts([next, ...drafts.slice(1)]);
      toast.success('草稿已由医生确认；尚未写入 EMR');
    });
  }

  function insertCandidate(candidate: Candidate) {
    editor?.chain().focus().insertContent(candidate.suffix).run();
    candidateRef.current = [];
    setCandidates([]);
  }

  function handleEditorKey(event: React.KeyboardEvent) {
    if (composingRef.current || !candidateRef.current.length) return;
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      const change = event.key === 'ArrowDown' ? 1 : -1;
      indexRef.current = (indexRef.current + change + candidateRef.current.length) % candidateRef.current.length;
      setCandidateIndex(indexRef.current);
    } else if (event.key === 'Enter') {
      event.preventDefault();
      insertCandidate(candidateRef.current[indexRef.current]);
    } else if (event.key === 'Escape') {
      event.preventDefault(); candidateRef.current = []; setCandidates([]);
    }
  }

  return (
    <main className="page">
      {toastContext}
      <header className="header">
        <div><div className="eyebrow">Clinical documentation workspace</div><h1>AI 门诊病历辅助书写</h1>
          <p>从口述到临床事件，再到有来源的病历草稿。</p></div>
        <div className="header-status"><Badge status={health ? 'success' : 'error'} text={health ? '服务已连接' : '服务未连接'} /><br />
          <span>模型 API：{health?.chat_configured ? '已配置' : '未配置'}</span></div>
      </header>

      {health?.demo_auth && <Alert className="demo-alert" type="warning" showIcon message="演示模式：请只使用虚构患者数据。正式身份认证和 EMR 写回尚未接入。" />}

      <div className="workspace">
        <section className="left-column">
          <Card title="01 · 本次就诊" className="panel">
            <Space direction="vertical" style={{ width: '100%' }}>
              <Input value={patientRef} onChange={(event) => setPatientRef(event.target.value)} placeholder="患者演示编号" disabled={!!encounter} />
              <Input value={department} onChange={(event) => setDepartment(event.target.value)} placeholder="科室" disabled={!!encounter} />
              <Button type="primary" onClick={() => void createVisit()} disabled={!!encounter || busy || !patientRef.trim() || !department.trim()}>建立就诊</Button>
              {encounter && <Typography.Text type="secondary">就诊 ID：{encounter.id.slice(0, 12)}…</Typography.Text>}
            </Space>
          </Card>

          <Card title="02 · 口述与转写" className="panel">
            <Space direction="vertical" style={{ width: '100%' }}>
              <div className="button-row">
                <Button onClick={() => void recordAudio()} disabled={!encounter || (!health?.asr_configured && !recording)} danger={recording}>{recording ? '停止录音并转写' : '开始录音'}</Button>
                {!health?.asr_configured && <Typography.Text type="secondary">配置 ASR API 后可录音转写</Typography.Text>}
              </div>
              <Input.TextArea rows={5} value={transcriptInput} onChange={(event) => setTranscriptInput(event.target.value)} placeholder="也可在这里粘贴医生口述文本，例如：患者咳嗽三天，神志清楚，计划查血常规。" />
              <Button onClick={() => void saveTranscript()} disabled={!encounter || !transcriptInput.trim() || busy}>保存口述文本</Button>
              {transcripts.map((item) => <div key={item.id} className="quote"><Tag>{item.source === 'asr' ? '语音转写' : '手工输入'}</Tag>{item.corrected_text}</div>)}
              {!!transcripts.length && <Button type="primary" ghost onClick={() => void extract()} disabled={!health?.chat_configured || busy}>AI 抽取临床事件</Button>}
            </Space>
          </Card>

          <Card title="03 · 临床事件" className="panel">
            <div className="hint">核对后确认。检查的“已下医嘱”只接受医嘱系统回执。</div>
            {events.length ? events.map((event) => <div key={event.id} className="event">
              <div className="event-head"><Tag color={event.review_status === 'confirmed' ? 'green' : event.review_status === 'rejected' ? 'red' : 'gold'}>{event.review_status === 'confirmed' ? '已确认' : event.review_status === 'rejected' ? '已否决' : '待确认'}</Tag><strong>{eventTypes.find(([key]) => key === event.type)?.[1] ?? event.type}</strong>{event.status && <Tag>{event.status}</Tag>}</div>
              <p>{event.text}</p><small>来源：“{event.source_quote}”</small>
              {event.review_status === 'pending' && <div className="event-actions"><Button size="small" onClick={() => void review(event, 'confirmed')}>确认</Button><Button size="small" onClick={() => void review(event, 'rejected')}>否决</Button></div>}
            </div>) : <div className="empty">还没有临床事件</div>}
            {!!transcripts.length && <><Divider>手工添加事件</Divider>
              <Space direction="vertical" style={{ width: '100%' }}>
                <Select value={manualType} onChange={(value) => { setManualType(value); setManualStatus(null); }} options={eventTypes.map(([value, label]) => ({ value, label }))} />
                <Input value={manualText} onChange={(event) => setManualText(event.target.value)} placeholder="临床事件内容" />
                <Input value={manualQuote} onChange={(event) => setManualQuote(event.target.value)} placeholder="从上方转写中复制对应原话" />
                {manualType === 'test' && <Select allowClear placeholder="检查状态" value={manualStatus} onChange={(value) => setManualStatus(value ?? null)} options={[
                  { value: 'discussed', label: '讨论' }, { value: 'planned', label: '计划' },
                  { value: 'completed', label: '已完成' }, { value: 'resulted', label: '已出结果' },
                ]} />}
                <Button onClick={() => void addEvent()} disabled={!manualText.trim() || !manualQuote.trim() || busy}>添加待确认事件</Button>
              </Space></>}
          </Card>
        </section>

        <section className="right-column">
          <Card title="04 · 病历草稿" className="panel draft-panel" extra={<Button type="primary" onClick={() => void generate()} disabled={!encounter || !events.some((event) => event.review_status === 'confirmed') || busy}>生成草稿</Button>}>
            {currentDraft ? <>
              <div className="draft-meta"><Tag color={currentDraft.confirmed ? 'green' : 'blue'}>{currentDraft.confirmed ? '医生已确认' : '待医生核对'}</Tag><span>版本 {currentDraft.version}</span><span>生成方式：{currentDraft.model_id === 'doctor-confirmed-demo' ? '演示事实整理' : currentDraft.model_id}</span></div>
              <div ref={editorWrapRef} className="editor-wrap" onKeyDownCapture={handleEditorKey} onCompositionStart={() => { composingRef.current = true; }} onCompositionEnd={() => { composingRef.current = false; if (editor) window.setTimeout(() => updateCandidates(editor), 0); }}>
                <EditorContent editor={editor} />
                {!!candidates.length && <div className="candidate-menu" role="listbox" aria-label="病历候选词" style={candidatePosition}>
                  {candidates.map((candidate, index) => <button type="button" role="option" aria-selected={index === candidateIndex} className={index === candidateIndex ? 'selected' : ''} key={candidate.label} onMouseDown={(event) => event.preventDefault()} onClick={() => insertCandidate(candidate)}>{candidate.label}</button>)}
                </div>}
              </div>
              <div className="editor-help">输入“神志”查看候选词，方向键选择，回车插入。输入法组词时不会触发。</div>
              <div className="button-row draft-actions"><Button onClick={() => void saveDraft()} disabled={!dirty || busy || currentDraft.confirmed}>保存修改</Button><Button type="primary" onClick={() => void confirm()} disabled={busy || currentDraft.confirmed || dirty}>医生确认草稿</Button></div>
              <Divider>事实来源</Divider>
              {currentDraft.evidence_map.length ? currentDraft.evidence_map.map((source, index) => <div className="source" key={`${source.section}-${index}`}><strong>{source.text}</strong><small>口述：“{source.source_quotes.join('；')}”</small></div>) : <div className="hint">医生修改后请对照转写核查全文。</div>}
              <Divider>质控提示</Divider>
              {quality.length ? quality.map((item) => <Alert key={item.id} type={item.severity === 'warning' ? 'warning' : 'info'} message={item.message} showIcon className="quality" />) : <div className="hint">暂无规则提示，仍需医生核对病历内容。</div>}
            </> : <div className="draft-empty"><div>病历草稿将在这里显示</div><p>先记录口述、确认临床事件，再生成草稿。</p></div>}
          </Card>
        </section>
      </div>
      <footer>当前版本用于功能开发和测试。正式使用前需完成身份认证、医院接口与临床验证。</footer>
    </main>
  );
}

export default App;
