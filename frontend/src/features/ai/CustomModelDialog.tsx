import { useEffect, useState } from 'react';
import { importCustomAiModel, listAiAdapters } from '../../api/ai';
import type { AdapterInfo, AiTaskType, CustomModelImportResult } from '../../api/ai';
import { ApiError } from '../../api/workspace';
import { Dialog } from '../../app/Dialog';
import { aiErrorText, aiMessages } from '../../locales/ai';
import type { Locale, Messages } from '../../locales/messages';

const TASKS: AiTaskType[] = [
  'object_detection',
  'polygon_segmentation',
  'image_classification',
  'text_classification',
  'span_annotation',
  'sentiment_analysis',
];

export function CustomModelDialog({ locale, text, onClose, onImported }: {
  locale: Locale;
  text: Messages;
  onClose: () => void;
  onImported: () => void;
}) {
  const t = aiMessages[locale];
  const [adapters, setAdapters] = useState<AdapterInfo[]>([]);
  const [id, setId] = useState('');
  const [name, setName] = useState('');
  const [version, setVersion] = useState('1.0.0');
  const [taskType, setTaskType] = useState<AiTaskType>('object_detection');
  const [adapter, setAdapter] = useState('yolo_det');
  const [license, setLicense] = useState('MIT');
  const [classesRaw, setClassesRaw] = useState('');
  const [inputWidth, setInputWidth] = useState('640');
  const [inputHeight, setInputHeight] = useState('640');
  const [inputDtype, setInputDtype] = useState<'float32' | 'uint8' | 'int64'>('float32');
  const [threshold, setThreshold] = useState('0.35');
  const [outputFormat, setOutputFormat] = useState('default');
  const [modelFile, setModelFile] = useState<File | null>(null);
  const [tokenizerFile, setTokenizerFile] = useState<File | null>(null);
  const [configFile, setConfigFile] = useState<File | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<CustomModelImportResult | null>(null);

  useEffect(() => {
    listAiAdapters().then(setAdapters).catch(() => {});
  }, []);

  const compatibleAdapters = adapters.filter((a) => a.supported_tasks.includes(taskType));

  useEffect(() => {
    if (compatibleAdapters.length > 0 && !compatibleAdapters.some((a) => a.id === adapter)) {
      setAdapter(compatibleAdapters[0].id);
    }
  }, [adapter, compatibleAdapters]);

  const activeAdapter = adapters.find((a) => a.id === adapter);
  const isText = taskType === 'text_classification' || taskType === 'span_annotation' || taskType === 'sentiment_analysis';

  async function handleManifestFile(file: File | null) {
    if (!file) return;
    setError(null);
    try {
      const parsed = JSON.parse(await file.text()) as Record<string, unknown>;
      if (typeof parsed.id === 'string') setId(parsed.id);
      if (typeof parsed.name === 'string') setName(parsed.name);
      if (typeof parsed.version === 'string') setVersion(parsed.version);
      if (typeof parsed.task_type === 'string' && TASKS.includes(parsed.task_type as AiTaskType)) {
        setTaskType(parsed.task_type as AiTaskType);
      }
      if (typeof parsed.adapter === 'string') setAdapter(parsed.adapter);
      if (typeof parsed.license === 'string') setLicense(parsed.license);
      if (Array.isArray(parsed.classes)) setClassesRaw(parsed.classes.map(String).join(', '));
      if (parsed.preprocessing && typeof parsed.preprocessing === 'object') {
        const pre = parsed.preprocessing as Record<string, unknown>;
        if (typeof pre.input_width === 'number') setInputWidth(String(pre.input_width));
        if (typeof pre.input_height === 'number') setInputHeight(String(pre.input_height));
        if (pre.input_dtype === 'float32' || pre.input_dtype === 'uint8' || pre.input_dtype === 'int64') {
          setInputDtype(pre.input_dtype);
        }
      }
      if (parsed.postprocessing && typeof parsed.postprocessing === 'object') {
        const post = parsed.postprocessing as Record<string, unknown>;
        if (typeof post.confidence_threshold === 'number') setThreshold(String(post.confidence_threshold));
        if (typeof post.output_format === 'string') setOutputFormat(post.output_format);
      }
    } catch {
      setError(t.errors.invalid_model_manifest);
    }
  }

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!modelFile) {
      setError(t.errors.invalid_onnx_file);
      return;
    }
    setSubmitting(true);
    setError(null);
    setResult(null);
    const classes = classesRaw.split(',').map((s) => s.trim()).filter(Boolean);
    const manifest: Record<string, unknown> = {
      schema_version: '1.0',
      id: id.trim().toLowerCase(),
      name: name.trim(),
      version: version.trim() || '1.0.0',
      task_type: taskType,
      supported_tasks: [taskType],
      adapter,
      license: license.trim() || 'Custom',
      source: 'local-custom-onnx',
      classes,
      fixed_classes: adapter !== 'zero_shot_nli',
      preprocessing: {
        input_width: isText ? null : (Number(inputWidth) || 640),
        input_height: isText ? null : (Number(inputHeight) || 640),
        input_dtype: isText ? 'int64' : inputDtype,
      },
      postprocessing: {
        output_format: outputFormat || 'default',
        confidence_threshold: Math.min(1, Math.max(0, Number(threshold) || 0.35)),
      },
    };
    try {
      const imported = await importCustomAiModel({
        manifest,
        modelFile,
        tokenizerFile,
        configFile,
      });
      setResult(imported);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(aiErrorText(locale, err.code) ?? text.errors[err.code as keyof Messages['errors']] ?? err.code);
      } else {
        setError(text.errors.request_failed);
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Dialog title={t.customTitle} close={onClose} closeText={text.close} wide>
      <p className="muted" style={{ marginTop: 0 }}>{t.customIntro}</p>

      <div className="ai-inline-row" style={{ marginBottom: '0.75rem' }}>
        <label className="ai-form-field">
          <span>{t.importManifestJson}</span>
          <input
            type="file"
            accept=".json,application/json"
            onChange={(e) => void handleManifestFile(e.target.files?.[0] ?? null)}
          />
        </label>
      </div>

      {error && <div role="alert" className="error-banner" style={{ marginBottom: '0.75rem' }}>{error}</div>}

      {result && (
        <div className="ai-progress-box" style={{ marginBottom: '0.75rem' }}>
          <strong>{t.validationPassed(result.validation.latency_ms, result.validation.provider)}</strong>
          <span>
            Inputs: {result.validation.inputs.map((i) => `${i.name} (${i.type})`).join(', ')}
            {' · '}
            Outputs: {result.validation.outputs.map((o) => `${o.name} (${o.type})`).join(', ')}
          </span>
          <div className="dialog-actions" style={{ marginTop: '0.5rem' }}>
            <button type="button" className="primary" onClick={onImported}>{text.close}</button>
          </div>
        </div>
      )}

      {!result && (
        <form onSubmit={handleSubmit}>
          <div className="ai-form-grid">
            <label className="ai-form-field">
              <span>{t.modelId}</span>
              <input required pattern="^[a-z0-9][a-z0-9._-]{1,63}$" placeholder="my-yolo-detector"
                value={id} onChange={(e) => setId(e.target.value)} />
            </label>
            <label className="ai-form-field">
              <span>{t.modelName}</span>
              <input required placeholder="My Custom Detector" value={name} onChange={(e) => setName(e.target.value)} />
            </label>
            <label className="ai-form-field">
              <span>{t.modelVersion}</span>
              <input required value={version} onChange={(e) => setVersion(e.target.value)} />
            </label>
            <label className="ai-form-field">
              <span>{t.licenseInput}</span>
              <input required value={license} onChange={(e) => setLicense(e.target.value)} />
            </label>
            <label className="ai-form-field">
              <span>{t.taskLabel}</span>
              <select value={taskType} onChange={(e) => setTaskType(e.target.value as AiTaskType)}>
                {TASKS.map((item) => <option key={item} value={item}>{item}</option>)}
              </select>
            </label>
            <label className="ai-form-field">
              <span>{t.adapterLabel}</span>
              <select value={adapter} onChange={(e) => setAdapter(e.target.value)}>
                {compatibleAdapters.map((a) => <option key={a.id} value={a.id}>{a.name} ({a.id})</option>)}
              </select>
            </label>
            <label className="ai-form-field full">
              <span>{t.classesInput}</span>
              <input placeholder="person, car, helmet" value={classesRaw} onChange={(e) => setClassesRaw(e.target.value)} />
            </label>
            {!isText && (
              <>
                <label className="ai-form-field">
                  <span>{t.inputWidth}</span>
                  <input type="number" min={16} max={4096} value={inputWidth} onChange={(e) => setInputWidth(e.target.value)} />
                </label>
                <label className="ai-form-field">
                  <span>{t.inputHeight}</span>
                  <input type="number" min={16} max={4096} value={inputHeight} onChange={(e) => setInputHeight(e.target.value)} />
                </label>
                <label className="ai-form-field">
                  <span>{t.inputDtype}</span>
                  <select value={inputDtype} onChange={(e) => setInputDtype(e.target.value as 'float32' | 'uint8')}>
                    <option value="float32">float32</option>
                    <option value="uint8">uint8</option>
                  </select>
                </label>
              </>
            )}
            <label className="ai-form-field">
              <span>{t.thresholdInput}</span>
              <input type="number" step="0.05" min={0} max={1} value={threshold} onChange={(e) => setThreshold(e.target.value)} />
            </label>
            <label className="ai-form-field full">
              <span>{t.modelFileLabel}</span>
              <input type="file" required accept=".onnx" onChange={(e) => setModelFile(e.target.files?.[0] ?? null)} />
            </label>
            {(isText || activeAdapter?.requires_tokenizer) && (
              <label className="ai-form-field full">
                <span>{t.tokenizerFileLabel}</span>
                <input type="file" required={Boolean(activeAdapter?.requires_tokenizer)} accept=".json,application/json"
                  onChange={(e) => setTokenizerFile(e.target.files?.[0] ?? null)} />
              </label>
            )}
            <label className="ai-form-field full">
              <span>{t.configFileLabel}</span>
              <input type="file" accept=".json,application/json"
                onChange={(e) => setConfigFile(e.target.files?.[0] ?? null)} />
            </label>
          </div>

          <div className="dialog-actions" style={{ marginTop: '1rem' }}>
            <button type="button" onClick={onClose} disabled={submitting}>{text.cancel}</button>
            <button type="submit" className="primary" disabled={submitting}>
              {submitting ? t.validatingModel : t.validateAndImport}
            </button>
          </div>
        </form>
      )}
    </Dialog>
  );
}
