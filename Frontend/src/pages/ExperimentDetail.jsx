import { useState, useEffect } from 'react';
import { fetchExperiment, createExperiment, updateExperiment, deleteExperiment } from '../lib/api';
import ConfirmModal from '../components/ConfirmModal';
import './ExperimentDetail.css';

function mapExperimentFromApi(data) {
  if (!data) return null;
  const rawHyperparams = Array.isArray(data.hyperparams) ? data.hyperparams : [];
  const noteEntry = rawHyperparams.find(hp => hp && hp.type === 'note');
  const hyperparams = rawHyperparams
    .filter(hp => hp && hp.type !== 'note')
    .map(hp => ({
      name: hp.name || hp.key || 'param',
      value: hp.value,
      type: hp.type || (typeof hp.value === 'boolean' ? 'bool' : 'string'),
    }));

  const toNum = (v) => (v !== null && v !== undefined && v !== '' && !isNaN(Number(v)) ? Number(v) : null);

  return {
    ...data,
    name: data.name || 'Untitled Experiment',
    project: data.project_name || data.project || 'Standalone',
    framework: data.framework || 'PyTorch',
    model: data.model || 'Unknown Model',
    modelFamily: data.model_family || data.modelFamily || 'Transformer',
    datasetId: data.dataset_id || data.datasetId,
    datasetName: data.dataset_name || data.datasetName || 'Dataset',
    datasetVersion: data.dataset_version || data.datasetVersion || 'V1',
    status: data.status || 'queued',
    accuracy: toNum(data.accuracy),
    precision: toNum(data.precision),
    recall: toNum(data.recall),
    f1: toNum(data.f1),
    loss: toNum(data.loss),
    auc: toNum(data.auc),
    epochs: data.epochs ?? 10,
    batchSize: data.batch_size ?? data.batchSize ?? 32,
    learningRate: toNum(data.learning_rate ?? data.learningRate),
    gpu: data.gpu || 'CPU',
    executionTime: data.execution_time || data.executionTime || '0s',
    createdBy: data.createdBy || data.created_by || 'You',
    notes: data.notes || (noteEntry ? String(noteEntry.value) : ''),
    hyperparams,
    epochMetrics: data.epochMetrics || data.metrics_history || [],
    rocPoints: data.rocPoints || data.roc_curve || [],
    confusionMatrix: data.confusionMatrix || data.confusion_matrix || [],
    confusionLabels: data.confusionLabels || data.confusion_labels || [],
  };
}

function formatGpuShort(gpu) {
  if (!gpu) return 'CPU';
  const parts = gpu.split(' ');
  return parts.length > 1 ? parts.slice(1, 3).join(' ') : gpu;
}

export default function ExperimentDetail({ experimentId, onBack, onViewDataset, onViewLineage, onClone }) {
  const [exp, setExp] = useState(null);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState('overview');
  const [cloning, setCloning] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [showDeleteModal, setShowDeleteModal] = useState(false);
  const [deleteError, setDeleteError] = useState('');
  const [showLogMetrics, setShowLogMetrics] = useState(false);
  const [savingMetrics, setSavingMetrics] = useState(false);
  const [actionError, setActionError] = useState('');
  const [metricForm, setMetricForm] = useState({
    status: 'completed',
    accuracy: '',
    precision: '',
    recall: '',
    f1: '',
    loss: '',
    execution_time: '',
  });

  useEffect(() => {
    let mounted = true;
    setLoading(true);
    setActionError('');
    fetchExperiment(experimentId).then(data => {
      if (mounted) {
        const mapped = mapExperimentFromApi(data);
        setExp(mapped);
        if (mapped) {
          setMetricForm({
            status: mapped.status || 'completed',
            accuracy: mapped.accuracy ?? '',
            precision: mapped.precision ?? '',
            recall: mapped.recall ?? '',
            f1: mapped.f1 ?? '',
            loss: mapped.loss ?? '',
            execution_time: mapped.executionTime || '0s',
          });
        }
        setLoading(false);
      }
    });
    return () => { mounted = false; };
  }, [experimentId]);

  async function handleDelete() {
    if (!exp || deleting) return;
    setDeleting(true);
    setDeleteError('');
    try {
      await deleteExperiment(exp.id);
      setShowDeleteModal(false);
      onBack();
    } catch (err) {
      setDeleteError(err.message || 'Failed to delete experiment.');
      setDeleting(false);
    }
  }

  async function handleClone() {
    if (!exp || cloning) return;
    setCloning(true);
    setActionError('');
    try {
      const cloned = await createExperiment({
        name: `${exp.name} (Clone)`,
        model: exp.model,
        model_family: exp.modelFamily,
        project_id: exp.project_id || null,
        dataset_id: exp.datasetId || null,
        dataset_version: exp.datasetVersion,
        framework: exp.framework,
        gpu: exp.gpu,
        epochs: exp.epochs,
        batch_size: exp.batchSize,
        learning_rate: exp.learningRate ?? 0.001,
        status: 'queued',
        hyperparams: exp.hyperparams,
        notes: exp.notes || null,
      });
      if (cloned?.id && onClone) {
        onClone(cloned.id);
      } else {
        onBack();
      }
    } catch (err) {
      setActionError(err.message || 'Failed to clone experiment.');
    } finally {
      setCloning(false);
    }
  }

  async function handleSaveMetrics(e) {
    e.preventDefault();
    if (!exp || savingMetrics) return;
    setSavingMetrics(true);
    setActionError('');
    try {
      const optFloat = (val) => (val === '' || val === null || val === undefined ? null : parseFloat(val));
      const updated = await updateExperiment(exp.id, {
        status: metricForm.status,
        accuracy: optFloat(metricForm.accuracy),
        precision: optFloat(metricForm.precision),
        recall: optFloat(metricForm.recall),
        f1: optFloat(metricForm.f1),
        loss: optFloat(metricForm.loss),
        execution_time: metricForm.execution_time || '0s',
      });
      setExp(mapExperimentFromApi(updated));
      setShowLogMetrics(false);
    } catch (err) {
      setActionError(err.message || 'Failed to update experiment metrics.');
    } finally {
      setSavingMetrics(false);
    }
  }

  if (loading) {
    return (
      <div style={{ padding: '60px', textAlign: 'center', color: '#64748B' }}>
        <p>Loading experiment details...</p>
      </div>
    );
  }

  if (!exp) {
    return (
      <div style={{ padding: '60px', textAlign: 'center', color: '#64748B' }}>
        <p style={{ fontSize: '16px', fontWeight: 600, color: '#0F172A' }}>Experiment not found</p>
        <button onClick={onBack} className="exp-detail-primary-btn" style={{ marginTop: '16px' }}>
          Back to Experiments
        </button>
      </div>
    );
  }

  const tabs = [
    { id: 'overview', label: 'Overview' },
    { id: 'metrics', label: 'Metrics' },
    { id: 'training', label: 'Training Curves' },
    { id: 'confusion', label: 'Confusion Matrix' },
    { id: 'roc', label: 'ROC Curve' },
  ];

  return (
    <div className="exp-detail-container">
      {/* Breadcrumb */}
      <div className="exp-detail-breadcrumb">
        <button onClick={onBack} className="exp-detail-breadcrumb-btn">Experiments</button>
        <svg width="12" height="12" fill="none" viewBox="0 0 12 12"><path d="M4.5 3L7.5 6L4.5 9" stroke="#A0AEBF" strokeWidth="1.3" strokeLinecap="round"/></svg>
        <span className="exp-detail-breadcrumb-current">{exp.name}</span>
      </div>

      {/* Title row */}
      <div className="exp-detail-title-row">
        <div className="exp-detail-title-left">
          <div>
            <div className="exp-detail-heading-row">
              <h1 className="exp-detail-title">{exp.name}</h1>
              <span className={`exp-detail-status-badge ${exp.status}`}>
                <span className={`exp-detail-status-dot ${exp.status} ${exp.status === 'running' ? 'animate-pulse' : ''}`} />
                {exp.status}
              </span>
            </div>
            <p className="exp-detail-subtitle">{exp.id} · {exp.project} · {exp.framework}</p>
          </div>
        </div>
        <div className="exp-detail-actions">
          {exp.datasetId && (
            <button onClick={() => onViewDataset?.(exp.datasetId)} className="exp-detail-action-btn">
              <svg width="13" height="13" fill="none" viewBox="0 0 13 13"><ellipse cx="6.5" cy="3.5" rx="4" ry="1.7" stroke="currentColor" strokeWidth="1.3"/><path d="M2.5 3.5v4c0 .94 1.79 1.7 4 1.7s4-.76 4-1.7v-4" stroke="currentColor" strokeWidth="1.3"/></svg>
              View Dataset
            </button>
          )}
          <button onClick={onViewLineage} className="exp-detail-action-btn">
            <svg width="13" height="13" fill="none" viewBox="0 0 13 13"><circle cx="2.5" cy="6.5" r="1.5" stroke="currentColor" strokeWidth="1.3"/><circle cx="6.5" cy="2.5" r="1.5" stroke="currentColor" strokeWidth="1.3"/><circle cx="10.5" cy="6.5" r="1.5" stroke="currentColor" strokeWidth="1.3"/><path d="M4 6.5h1M7.5 3l1.5 2.5" stroke="currentColor" strokeWidth="1.2"/></svg>
            View Lineage
          </button>
          <button onClick={() => setShowLogMetrics(v => !v)} className="exp-detail-action-btn">
            Log Metrics
          </button>
          <button onClick={handleClone} disabled={cloning} className="exp-detail-primary-btn">
            <svg width="13" height="13" fill="none" viewBox="0 0 13 13"><path d="M2 7l4.5-4.5 4.5 4.5M6.5 2.5V11" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round"/></svg>
            {cloning ? 'Cloning…' : 'Clone & Rerun'}
          </button>
          <button
            onClick={() => { setDeleteError(''); setShowDeleteModal(true); }}
            disabled={deleting}
            className="exp-detail-action-btn"
            style={{ color: '#DC2626', borderColor: '#FECACA', background: '#FEF2F2' }}
          >
            Delete
          </button>
        </div>
      </div>

      {actionError && (
        <div style={{ marginBottom: '16px', padding: '10px 14px', borderRadius: '8px', background: '#FEF2F2', border: '1px solid #FECACA', color: '#B91C1C', fontSize: '13px' }}>
          {actionError}
        </div>
      )}

      {showLogMetrics && (
        <form onSubmit={handleSaveMetrics} className="exp-detail-card card-shadow" style={{ marginBottom: '20px' }}>
          <h2 className="exp-detail-card-title">Update Status & Evaluation Metrics</h2>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: '12px', marginBottom: '14px' }}>
            <div>
              <label style={{ display: 'block', fontSize: '11.5px', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>Status</label>
              <select
                value={metricForm.status}
                onChange={e => setMetricForm(f => ({ ...f, status: e.target.value }))}
                style={{ width: '100%', padding: '7px 10px', borderRadius: '7px', border: '1px solid #CBD5E1', fontSize: '13px' }}
              >
                <option value="queued">queued</option>
                <option value="running">running</option>
                <option value="completed">completed</option>
                <option value="failed">failed</option>
              </select>
            </div>
            {[
              { key: 'accuracy', label: 'Accuracy (%)', placeholder: '94.2' },
              { key: 'precision', label: 'Precision (%)', placeholder: '93.8' },
              { key: 'recall', label: 'Recall (%)', placeholder: '94.5' },
              { key: 'f1', label: 'F1 Score (%)', placeholder: '94.1' },
              { key: 'loss', label: 'Loss', placeholder: '0.142' },
              { key: 'execution_time', label: 'Exec Time', placeholder: '12m 30s', text: true },
            ].map(field => (
              <div key={field.key}>
                <label style={{ display: 'block', fontSize: '11.5px', fontWeight: 600, color: '#475569', marginBottom: '4px' }}>{field.label}</label>
                <input
                  type={field.text ? 'text' : 'number'}
                  step="any"
                  value={metricForm[field.key]}
                  onChange={e => setMetricForm(f => ({ ...f, [field.key]: e.target.value }))}
                  placeholder={field.placeholder}
                  style={{ width: '100%', padding: '7px 10px', borderRadius: '7px', border: '1px solid #CBD5E1', fontSize: '13px' }}
                />
              </div>
            ))}
          </div>
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px' }}>
            <button type="button" onClick={() => setShowLogMetrics(false)} className="exp-detail-action-btn">
              Cancel
            </button>
            <button type="submit" disabled={savingMetrics} className="exp-detail-primary-btn">
              {savingMetrics ? 'Saving…' : 'Save Metrics'}
            </button>
          </div>
        </form>
      )}

      {/* Stats strip */}
      <div className="exp-detail-strip">
        {[
          { label: 'Accuracy', val: exp.accuracy != null ? `${exp.accuracy}%` : '—', hi: exp.accuracy != null && exp.accuracy >= 92 },
          { label: 'Precision', val: exp.precision != null ? `${exp.precision}%` : '—', hi: false },
          { label: 'Recall', val: exp.recall != null ? `${exp.recall}%` : '—', hi: false },
          { label: 'F1 Score', val: exp.f1 != null ? `${exp.f1}%` : '—', hi: false },
          { label: 'AUC-ROC', val: exp.auc != null ? exp.auc.toFixed(3) : '—', hi: false },
          { label: 'Exec Time', val: exp.executionTime, hi: false },
          { label: 'GPU', val: formatGpuShort(exp.gpu), hi: false },
          { label: 'Dataset Ver.', val: exp.datasetVersion, hi: false },
        ].map(s => (
          <div key={s.label} className={`exp-detail-strip-item ${s.hi ? 'highlighted' : ''}`}>
            <p className="exp-detail-strip-lbl">{s.label}</p>
            <p className={`exp-detail-strip-val ${s.hi ? 'highlighted' : ''}`}>{s.val}</p>
          </div>
        ))}
      </div>

      {/* Tabs */}
      <div className="exp-detail-tabs">
        {tabs.map(t => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={`exp-detail-tab-btn ${tab === t.id ? 'active' : ''}`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === 'overview' && <OverviewTab exp={exp} />}
      {tab === 'metrics' && <MetricsTab exp={exp} />}
      {tab === 'training' && <TrainingTab exp={exp} />}
      {tab === 'confusion' && <ConfusionTab exp={exp} />}
      {tab === 'roc' && <RocTab exp={exp} />}

      <ConfirmModal
        open={showDeleteModal}
        title="Delete Experiment"
        itemName={exp.name}
        message="This will permanently remove the experiment run, its metrics, and any linked lineage nodes. This action cannot be undone."
        confirmLabel="Delete Experiment"
        loading={deleting}
        error={deleteError}
        onConfirm={handleDelete}
        onCancel={() => !deleting && setShowDeleteModal(false)}
      />
    </div>
  );
}

function OverviewTab({ exp }) {
  return (
    <div className="exp-detail-grid-3">
      <div className="exp-detail-col-span-2 exp-detail-space-y-5">
        {/* Model info */}
        <div className="exp-detail-card card-shadow">
          <h2 className="exp-detail-card-title">Model Information</h2>
          <div className="exp-detail-info-grid">
            {[
              { label: 'Model Name', val: exp.model },
              { label: 'Model Family', val: exp.modelFamily },
              { label: 'Framework', val: exp.framework },
              { label: 'GPU', val: exp.gpu },
              { label: 'Batch Size', val: String(exp.batchSize) },
              { label: 'Epochs', val: String(exp.epochs) },
              { label: 'Learning Rate', val: exp.learningRate != null ? exp.learningRate.toExponential(0) : '—' },
              { label: 'Created By', val: exp.createdBy },
            ].map(r => (
              <div key={r.label} className="exp-detail-info-row">
                <span className="exp-detail-info-lbl">{r.label}</span>
                <span className="exp-detail-info-val">{r.val}</span>
              </div>
            ))}
          </div>
        </div>

        {/* Dataset */}
        <div className="exp-detail-card card-shadow">
          <h2 className="exp-detail-card-title">Dataset Version</h2>
          <div className="exp-detail-ds-box">
            <div className="exp-detail-ds-icon">
              <svg width="16" height="16" fill="none" viewBox="0 0 16 16"><ellipse cx="8" cy="4.5" rx="4.5" ry="1.8" stroke="#0F9D8A" strokeWidth="1.4"/><path d="M3.5 4.5v3c0 1 2.02 1.8 4.5 1.8S12.5 8.5 12.5 7.5v-3" stroke="#0F9D8A" strokeWidth="1.4"/><path d="M3.5 7.5v3c0 1 2.02 1.8 4.5 1.8S12.5 11.5 12.5 10.5v-3" stroke="#0F9D8A" strokeWidth="1.4"/></svg>
            </div>
            <div className="exp-detail-ds-text">
              <p className="exp-detail-ds-name">{exp.datasetName}</p>
              <p className="exp-detail-ds-sub">Version {exp.datasetVersion} · Used for training and evaluation</p>
            </div>
            <span className="exp-detail-ds-badge">{exp.datasetVersion}</span>
          </div>
        </div>

        {/* Notes */}
        {exp.notes && (
          <div className="exp-detail-notes-card">
            <h2 className="exp-detail-notes-title">
              <svg width="13" height="13" fill="none" viewBox="0 0 13 13"><path d="M6.5 1a5.5 5.5 0 1 1 0 11A5.5 5.5 0 0 1 6.5 1z" stroke="currentColor" strokeWidth="1.3"/><path d="M6.5 5v4M6.5 4.5h.01" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round"/></svg>
              Researcher Notes
            </h2>
            <p className="exp-detail-notes-body">{exp.notes}</p>
          </div>
        )}
      </div>

      {/* Hyperparams */}
      <div className="exp-detail-card card-shadow">
        <h2 className="exp-detail-card-title">Hyperparameters</h2>
        <div className="exp-detail-hp-list">
          {exp.hyperparams && exp.hyperparams.length > 0 ? exp.hyperparams.map(hp => (
            <div key={hp.name} className="exp-detail-hp-row">
              <span className="exp-detail-hp-name">{hp.name}</span>
              <span className={`exp-detail-hp-val ${
                hp.type === 'bool' ? (hp.value ? 'bool-true' : 'bool-false') : 'default'
              }`}>
                {String(hp.value)}
              </span>
            </div>
          )) : (
            <p style={{ fontSize: '13px', color: '#94A3B8' }}>No hyperparameters recorded.</p>
          )}
        </div>
      </div>
    </div>
  );
}

function MetricsTab({ exp }) {
  const metrics = [
    { label: 'Accuracy', val: exp.accuracy, desc: 'Fraction of correct predictions', color: '#0F9D8A' },
    { label: 'Precision', val: exp.precision, desc: 'TP / (TP + FP)', color: '#22C7D6' },
    { label: 'Recall', val: exp.recall, desc: 'TP / (TP + FN)', color: '#8B5CF6' },
    { label: 'F1 Score', val: exp.f1, desc: 'Harmonic mean of precision & recall', color: '#F59E0B' },
  ];

  return (
    <div className="exp-detail-grid-3" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))' }}>
      <div className="exp-detail-card card-shadow">
        <h2 className="exp-detail-card-title">Evaluation Metrics</h2>
        {exp.accuracy == null ? (
          <div style={{ textAlign: 'center', padding: '32px 0' }}>
            <p style={{ fontSize: '13px', color: '#6B7C93' }}>No metrics available — experiment {exp.status === 'failed' ? 'failed before completion' : 'has no logged metrics yet'}.</p>
          </div>
        ) : (
          <div>
            {metrics.map(m => (
              <div key={m.label} className="exp-detail-metric-bar-group">
                <div className="exp-detail-metric-bar-top">
                  <div>
                    <span className="exp-detail-metric-bar-lbl">{m.label}</span>
                    <span className="exp-detail-metric-bar-desc">{m.desc}</span>
                  </div>
                  <span className="exp-detail-metric-bar-val" style={{ color: m.color }}>
                    {m.val != null ? `${m.val.toFixed(1)}%` : '—'}
                  </span>
                </div>
                <div className="exp-detail-metric-track">
                  <div className="exp-detail-metric-fill" style={{ width: `${m.val || 0}%`, backgroundColor: m.color }} />
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="exp-detail-card card-shadow">
        <h2 className="exp-detail-card-title">Performance Summary</h2>
        {exp.accuracy == null ? (
          <p style={{ fontSize: '13px', color: '#6B7C93' }}>No data available.</p>
        ) : (
          <>
            <div className="exp-detail-perf-grid">
              {[
                { label: 'AUC-ROC', val: exp.auc != null ? exp.auc.toFixed(3) : '—', colorClass: 'teal' },
                { label: 'Exec Time', val: exp.executionTime, colorClass: 'dark' },
                { label: 'GPU', val: formatGpuShort(exp.gpu), colorClass: 'dark' },
                { label: 'Framework', val: exp.framework.split(' ')[0], colorClass: 'dark' },
              ].map(s => (
                <div key={s.label} className="exp-detail-perf-cell">
                  <p className="exp-detail-perf-lbl">{s.label}</p>
                  <p className={`exp-detail-perf-val ${s.colorClass}`}>{s.val}</p>
                </div>
              ))}
            </div>
            <div className="exp-detail-assessment-box">
              <p className="exp-detail-assessment-title">Assessment</p>
              <p className="exp-detail-assessment-desc">
                {exp.accuracy >= 92
                  ? `Excellent performance. This run ranks in the top experiments for ${exp.datasetName}.`
                  : exp.accuracy >= 85
                  ? `Good performance. Consider tuning learning rate or architecture for further gains.`
                  : `Below threshold. Review hyperparameters and data preprocessing.`}
              </p>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

function TrainingTab({ exp }) {
  if (!exp.epochMetrics || exp.epochMetrics.length === 0) {
    return (
      <div className="exp-detail-empty-card card-shadow">
        <p className="exp-detail-empty-title">No training data available</p>
        <p className="exp-detail-empty-sub">No epoch-by-epoch metrics logged for this experiment yet.</p>
      </div>
    );
  }

  const data = exp.epochMetrics.map((d, idx) => {
    const scalePct = (v) => (v != null && !isNaN(Number(v)) ? (Number(v) <= 1 ? Number(v) * 100 : Number(v)) : null);
    const toNumOrNull = (v) => (v != null && !isNaN(Number(v)) ? Number(v) : null);
    const trainAcc = scalePct(d.trainAcc ?? d.accuracy ?? d.acc);
    const valAcc = scalePct(d.valAcc ?? d.val_accuracy ?? d.val_acc);
    const trainLoss = toNumOrNull(d.trainLoss ?? d.loss);
    const valLoss = toNumOrNull(d.valLoss ?? d.val_loss);
    return {
      epoch: d.epoch ?? idx + 1,
      trainAcc,
      valAcc,
      trainLoss,
      valLoss,
    };
  });

  const W = 520, H = 180, PAD = { t: 12, r: 12, b: 32, l: 44 };
  const iW = W - PAD.l - PAD.r;
  const iH = H - PAD.t - PAD.b;

  function toX(i) { return PAD.l + (i / (data.length - 1 || 1)) * iW; }
  function toY(val, min, max) { return PAD.t + (1 - (val - min) / ((max - min) || 1)) * iH; }

  function polyline(vals, min, max) {
    return vals
      .map((v, i) => (v != null ? `${toX(i)},${toY(v, min, max)}` : null))
      .filter(Boolean)
      .join(' ');
  }

  const accVals = data.flatMap(d => [d.trainAcc, d.valAcc]).filter(v => v != null);
  const lossVals = data.flatMap(d => [d.trainLoss, d.valLoss]).filter(v => v != null);
  const accMin = accVals.length ? Math.max(0, Math.min(...accVals) - 5) : 0;
  const accMax = accVals.length ? Math.min(100, Math.max(...accVals) + 2) : 100;
  const lossMin = 0;
  const lossMax = lossVals.length ? Math.max(...lossVals, 0.01) * 1.1 : 1;

  function yTicks(min, max, n = 4) {
    return Array.from({ length: n }, (_, i) => min + (i / (n - 1)) * (max - min));
  }

  function Chart({ title, trainVals, valVals, min, max, unit }) {
    const trainPts = polyline(trainVals, min, max);
    const valPts = polyline(valVals, min, max);
    if (!trainPts && !valPts) return null;
    const lastTrain = [...trainVals].reverse().find(v => v != null);
    const lastVal = [...valVals].reverse().find(v => v != null);
    const lastTrainIdx = trainVals.map(v => v != null).lastIndexOf(true);
    const lastValIdx = valVals.map(v => v != null).lastIndexOf(true);
    return (
      <div className="exp-detail-card card-shadow" style={{ marginBottom: '20px' }}>
        <div className="exp-detail-chart-header">
          <h3 className="exp-detail-card-title-sm">{title}</h3>
          <div className="exp-detail-legend">
            {trainPts && (
              <div className="exp-detail-legend-item">
                <div className="exp-detail-legend-line-train" />
                <span className="exp-detail-legend-lbl">Train</span>
              </div>
            )}
            {valPts && (
              <div className="exp-detail-legend-item">
                <div className="exp-detail-legend-line-val" />
                <span className="exp-detail-legend-lbl">Val</span>
              </div>
            )}
          </div>
        </div>
        <svg width="100%" viewBox={`0 0 ${W} ${H}`} style={{ overflow: 'visible' }}>
          {/* Grid lines */}
          {yTicks(min, max).map((v, i) => (
            <g key={i}>
              <line x1={PAD.l} y1={toY(v, min, max)} x2={W - PAD.r} y2={toY(v, min, max)} stroke="#F0F4F8" strokeWidth="1" />
              <text x={PAD.l - 4} y={toY(v, min, max) + 4} textAnchor="end" fill="#A0AEBF" fontSize="9" fontFamily="DM Mono">{v.toFixed(unit === '%' ? 0 : 2)}{unit}</text>
            </g>
          ))}
          {/* X labels */}
          {data.filter((_, i) => i === 0 || i === Math.floor(data.length / 2) || i === data.length - 1).map(d => (
            <text key={d.epoch} x={toX(data.indexOf(d))} y={H - 6} textAnchor="middle" fill="#A0AEBF" fontSize="9" fontFamily="DM Mono">E{d.epoch}</text>
          ))}
          {/* Val line (dashed) */}
          {valPts && (
            <polyline points={valPts} fill="none" stroke="#22C7D6" strokeWidth="1.5" strokeDasharray="4,3" strokeLinecap="round" strokeLinejoin="round" />
          )}
          {/* Train line */}
          {trainPts && (
            <polyline points={trainPts} fill="none" stroke="#0F9D8A" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
          )}
          {/* Last point dot */}
          {lastTrain != null && lastTrainIdx >= 0 && (
            <circle cx={toX(lastTrainIdx)} cy={toY(lastTrain, min, max)} r="3" fill="#0F9D8A" />
          )}
          {lastVal != null && lastValIdx >= 0 && (
            <circle cx={toX(lastValIdx)} cy={toY(lastVal, min, max)} r="3" fill="#22C7D6" />
          )}
        </svg>
      </div>
    );
  }

  return (
    <div className="exp-detail-space-y-5">
      <Chart title="Accuracy over Epochs" trainVals={data.map(d => d.trainAcc)} valVals={data.map(d => d.valAcc)} min={accMin} max={accMax} unit="%" />
      <Chart title="Loss over Epochs" trainVals={data.map(d => d.trainLoss)} valVals={data.map(d => d.valLoss)} min={lossMin} max={lossMax} unit="" />

      {/* Epoch table */}
      <div className="exp-detail-card card-shadow" style={{ padding: 0, overflow: 'hidden' }}>
        <div className="exp-detail-epoch-table-header">
          <h3 className="exp-detail-card-title-sm">Epoch Log</h3>
        </div>
        <div className="exp-detail-epoch-table-cols">
          {['Epoch', 'Train Acc', 'Val Acc', 'Train Loss', 'Val Loss'].map(h => (
            <p key={h} className="exp-detail-epoch-th">{h}</p>
          ))}
        </div>
        <div className="exp-detail-epoch-body">
          {[...data].reverse().map(d => (
            <div key={d.epoch} className="exp-detail-epoch-row">
              <span style={{ color: '#6B7C93' }}>{d.epoch}</span>
              <span style={{ color: '#059669' }}>{d.trainAcc != null ? `${d.trainAcc.toFixed(2)}%` : '—'}</span>
              <span style={{ color: '#22C7D6' }}>{d.valAcc != null ? `${d.valAcc.toFixed(2)}%` : '—'}</span>
              <span style={{ color: '#0B1220' }}>{d.trainLoss != null ? d.trainLoss.toFixed(4) : '—'}</span>
              <span style={{ color: '#0B1220' }}>{d.valLoss != null ? d.valLoss.toFixed(4) : '—'}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function ConfusionTab({ exp }) {
  if (!exp.confusionMatrix || exp.confusionMatrix.length === 0) {
    return (
      <div className="exp-detail-empty-card card-shadow">
        <p className="exp-detail-empty-title">No confusion matrix available</p>
        <p className="exp-detail-empty-sub">Experiment {exp.status === 'failed' ? 'did not complete' : 'has no confusion matrix logged yet'}.</p>
      </div>
    );
  }

  const mat = exp.confusionMatrix;
  const labels = (exp.confusionLabels && exp.confusionLabels.length === mat.length)
    ? exp.confusionLabels
    : mat.map((_, idx) => `Class ${idx}`);
  const totals = mat.map(row => row.reduce((a, b) => a + b, 0));
  const maxVal = Math.max(...mat.flat());

  return (
    <div className="exp-detail-grid-3">
      <div className="exp-detail-col-span-2 exp-detail-card card-shadow">
        <h2 className="exp-detail-card-title">Confusion Matrix</h2>
        <div style={{ overflowX: 'auto' }}>
          <table className="exp-detail-confusion-table">
            <thead>
              <tr>
                <td style={{ paddingRight: '12px', paddingBottom: '8px', fontSize: '10px', color: '#A0AEBF', textAlign: 'right', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.05em' }}>Actual ↓ Pred →</td>
                {labels.map(l => <th key={l} style={{ padding: '0 4px 8px 4px', fontSize: '11px', fontWeight: 600, color: '#3A4A5C', minWidth: '80px' }}>{l}</th>)}
                <th style={{ padding: '0 4px 8px 4px', fontSize: '11px', fontWeight: 600, color: '#A0AEBF' }}>Total</th>
              </tr>
            </thead>
            <tbody>
              {mat.map((row, ri) => (
                <tr key={ri}>
                  <td style={{ paddingRight: '12px', padding: '4px 12px 4px 0', fontSize: '11.5px', fontWeight: 600, color: '#3A4A5C', textAlign: 'right' }}>{labels[ri]}</td>
                  {row.map((val, ci) => {
                    const isDiag = ri === ci;
                    const intensity = val / (maxVal || 1);
                    const bg = isDiag
                      ? `rgba(15,157,138,${0.12 + intensity * 0.55})`
                      : val > 0 ? `rgba(239,68,68,${Math.min(0.5, intensity * 1.2)})` : '#F7F9FC';
                    return (
                      <td key={ci} style={{ padding: '4px' }}>
                        <div className="exp-detail-confusion-cell" style={{ backgroundColor: bg }}>
                          <span className={`exp-detail-confusion-cell-num ${isDiag ? '' : val > 20 ? 'misclass' : ''}`} style={{ color: isDiag ? '#0F9D8A' : val > 20 ? '#DC2626' : '#6B7C93' }}>{val}</span>
                          <span className="exp-detail-confusion-cell-pct" style={{ color: isDiag ? '#0F9D8A' : '#6B7C93' }}>{((val / (totals[ri] || 1)) * 100).toFixed(0)}%</span>
                        </div>
                      </td>
                    );
                  })}
                  <td style={{ paddingLeft: '4px', fontSize: '12px', fontFamily: 'monospace', color: '#A0AEBF' }}>{totals[ri].toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div style={{ marginTop: '12px', display: 'flex', alignItems: 'center', gap: '16px', fontSize: '11px', color: '#A0AEBF' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
            <div style={{ width: '12px', height: '12px', borderRadius: '4px', background: 'rgba(15,157,138,0.5)' }} />
            <span>Correct prediction</span>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
            <div style={{ width: '12px', height: '12px', borderRadius: '4px', background: 'rgba(252,165,165,0.5)' }} />
            <span>Misclassification</span>
          </div>
        </div>
      </div>

      <div className="exp-detail-card card-shadow">
        <h2 className="exp-detail-card-title">Per-Class Stats</h2>
        <div>
          {labels.map((label, ri) => {
            const tp = mat[ri][ri];
            const sumCol = mat.map(row => row[ri]).reduce((a, b) => a + b, 0);
            const prec = sumCol > 0 ? tp / sumCol : 0;
            const rec = totals[ri] > 0 ? tp / totals[ri] : 0;
            const f1 = (prec + rec > 0) ? (2 * prec * rec) / (prec + rec) : 0;
            return (
              <div key={label} className="exp-detail-class-stat-box">
                <p className="exp-detail-class-stat-name">{label}</p>
                <div className="exp-detail-class-stat-grid">
                  {[{ label: 'Prec', val: prec }, { label: 'Rec', val: rec }, { label: 'F1', val: f1 }].map(m => (
                    <div key={m.label}>
                      <p className="exp-detail-class-stat-lbl">{m.label}</p>
                      <p className="exp-detail-class-stat-val">{(m.val * 100).toFixed(1)}%</p>
                    </div>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

function RocTab({ exp }) {
  if (!exp.rocPoints || exp.rocPoints.length === 0) {
    return (
      <div className="exp-detail-empty-card card-shadow">
        <p className="exp-detail-empty-title">No ROC curve data available</p>
        <p className="exp-detail-empty-sub">No ROC curve points logged for this experiment yet.</p>
      </div>
    );
  }

  const W = 420, H = 380, PAD = 50;
  const iW = W - PAD * 2, iH = H - PAD * 2;
  const pts = exp.rocPoints;

  function toX(fpr) { return PAD + fpr * iW; }
  function toY(tpr) { return PAD + (1 - tpr) * iH; }

  const polyPts = pts.map(p => `${toX(p.fpr)},${toY(p.tpr)}`).join(' ');
  const fillPts = `${toX(0)},${toY(0)} ` + polyPts + ` ${toX(1)},${toY(0)}`;

  return (
    <div className="exp-detail-grid-3">
      <div className="exp-detail-col-span-2 exp-detail-card card-shadow">
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '12px' }}>
          <h2 className="exp-detail-card-title" style={{ margin: 0 }}>ROC Curve</h2>
          <div className="exp-detail-auc-badge">
            <span className="exp-detail-auc-badge-text">AUC = {exp.auc != null ? exp.auc.toFixed(3) : '—'}</span>
          </div>
        </div>
        <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', maxWidth: '420px', margin: '0 auto', display: 'block' }}>
          {/* Grid */}
          {[0, 0.25, 0.5, 0.75, 1].map(v => (
            <g key={v}>
              <line x1={toX(v)} y1={PAD} x2={toX(v)} y2={H - PAD} stroke="#F0F4F8" strokeWidth="1" />
              <line x1={PAD} y1={toY(v)} x2={W - PAD} y2={toY(v)} stroke="#F0F4F8" strokeWidth="1" />
              <text x={toX(v)} y={H - PAD + 14} textAnchor="middle" fill="#A0AEBF" fontSize="9" fontFamily="DM Mono">{v.toFixed(2)}</text>
              <text x={PAD - 8} y={toY(v) + 3} textAnchor="end" fill="#A0AEBF" fontSize="9" fontFamily="DM Mono">{v.toFixed(2)}</text>
            </g>
          ))}
          {/* Diagonal reference */}
          <line x1={toX(0)} y1={toY(0)} x2={toX(1)} y2={toY(1)} stroke="#D1D9E4" strokeWidth="1.5" strokeDasharray="5,4" />
          {/* Fill under curve */}
          <polygon points={fillPts} fill="url(#rocGrad)" opacity="0.25" />
          <defs>
            <linearGradient id="rocGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#0F9D8A" />
              <stop offset="100%" stopColor="#22C7D6" stopOpacity="0.2" />
            </linearGradient>
          </defs>
          {/* ROC curve */}
          <polyline points={polyPts} fill="none" stroke="#0F9D8A" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
          {/* Axis labels */}
          <text x={W / 2} y={H - 6} textAnchor="middle" fill="#6B7C93" fontSize="11" fontFamily="Inter">False Positive Rate</text>
          <text x={14} y={H / 2} textAnchor="middle" fill="#6B7C93" fontSize="11" fontFamily="Inter" transform={`rotate(-90 14 ${H / 2})`}>True Positive Rate</text>
        </svg>
      </div>

      <div className="exp-detail-space-y-4">
        <div className="exp-detail-card card-shadow">
          <h2 className="exp-detail-card-title-sm" style={{ marginBottom: '12px' }}>Classifier Quality</h2>
          <div style={{ textAlign: 'center', marginBottom: '16px' }}>
            <p className="exp-detail-auc-big">{exp.auc != null ? exp.auc.toFixed(3) : '—'}</p>
            <p className="exp-detail-auc-sub">Area Under Curve</p>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
            {[
              { range: '1.0', label: 'Perfect', color: '#10B981' },
              { range: '0.9–1.0', label: 'Excellent', color: '#0F9D8A' },
              { range: '0.8–0.9', label: 'Good', color: '#22C7D6' },
              { range: '0.7–0.8', label: 'Fair', color: '#F59E0B' },
              { range: '< 0.7', label: 'Poor', color: '#EF4444' },
            ].map(r => {
              const active = exp.auc != null && (
                (r.range === '1.0' && exp.auc === 1) ||
                (r.range === '0.9–1.0' && exp.auc >= 0.9 && exp.auc < 1) ||
                (r.range === '0.8–0.9' && exp.auc >= 0.8 && exp.auc < 0.9) ||
                (r.range === '0.7–0.8' && exp.auc >= 0.7 && exp.auc < 0.8) ||
                (r.range === '< 0.7' && exp.auc < 0.7)
              );
              return (
                <div key={r.range} className={`exp-detail-roc-bracket ${active ? 'active' : ''}`}>
                  <div className="exp-detail-roc-bracket-dot" style={{ backgroundColor: r.color }} />
                  <span className="exp-detail-roc-bracket-rng">{r.range}</span>
                  <span className={`exp-detail-roc-bracket-lbl ${active ? 'active' : ''}`}>{r.label}</span>
                  {active && <span className="exp-detail-roc-bracket-current">← This run</span>}
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}
