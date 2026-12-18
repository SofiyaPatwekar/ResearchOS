import { useState, useEffect, useRef, useCallback } from 'react';
import {
  fetchDataset,
  uploadNewVersion,
  deleteDataset,
  updateDataset,
  restoreDatasetVersion,
  downloadDatasetFile,
  exportDatasetProfileJson,
} from '../lib/api';
import { downloadDatasetReportPdf } from '../lib/pdfReport';
import ConfirmModal from '../components/ConfirmModal';
import './DatasetDetail.css';

function fmt(n) {
  if (n === null || n === undefined) return '0';
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(0)}K`;
  return n.toString();
}

function getScoreMeta(score) {
  const s = Number(score ?? 0);
  if (s >= 90) {
    return {
      tier: 'high',
      label: 'Excellent Quality',
      start: '#10B981',
      end: '#0F9D8A',
      glow: 'rgba(16, 185, 129, 0.16)',
      summary: 'Dataset meets production-grade completeness, uniqueness, and schema standards.',
    };
  }
  if (s >= 75) {
    return {
      tier: 'med',
      label: 'Good Quality',
      start: '#F59E0B',
      end: '#D97706',
      glow: 'rgba(245, 158, 11, 0.16)',
      summary: 'Minor missing values or anomalies detected — review dimensions below.',
    };
  }
  return {
    tier: 'low',
    label: 'Needs Attention',
    start: '#EF4444',
    end: '#DC2626',
    glow: 'rgba(239, 68, 68, 0.16)',
    summary: 'Significant missingness, duplicates, or schema inconsistencies detected.',
  };
}

function ScoreArc({ score, size = 128 }) {
  const safeScore = Math.max(0, Math.min(100, Number(score ?? 0)));
  const r = 42;
  const circ = 2 * Math.PI * r;
  const arcLen = circ * 0.75;
  const dash = (safeScore / 100) * arcLen;
  const gap = circ - dash;
  const meta = getScoreMeta(safeScore);
  const gradId = `scoreGrad-${meta.tier}-${size}`;

  return (
    <div style={{ position: 'relative', width: size, height: size, margin: '0 auto' }}>
      <svg width={size} height={size} viewBox="0 0 110 110">
        <defs>
          <linearGradient id={gradId} x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" stopColor={meta.start} />
            <stop offset="100%" stopColor={meta.end} />
          </linearGradient>
        </defs>
        <circle cx="55" cy="55" r="34" fill={meta.glow} opacity="0.35" />
        <circle
          cx="55"
          cy="55"
          r={r}
          fill="none"
          stroke="#E2E8F0"
          strokeWidth="9"
          strokeDasharray={`${arcLen} ${circ * 0.25}`}
          strokeLinecap="round"
          transform="rotate(135 55 55)"
        />
        <circle
          cx="55"
          cy="55"
          r={r}
          fill="none"
          stroke={`url(#${gradId})`}
          strokeWidth="9"
          strokeDasharray={`${dash} ${gap + circ * 0.25}`}
          strokeLinecap="round"
          transform="rotate(135 55 55)"
          style={{ transition: 'stroke-dasharray 0.8s ease' }}
        />
        <text
          x="55"
          y="53"
          textAnchor="middle"
          fill="#0B1220"
          fontSize="22"
          fontWeight="700"
          fontFamily="DM Mono, monospace"
        >
          {safeScore}
        </text>
        <text
          x="55"
          y="69"
          textAnchor="middle"
          fill="#64748B"
          fontSize="10"
          fontWeight="500"
          fontFamily="Inter, sans-serif"
        >
          out of 100
        </text>
      </svg>
    </div>
  );
}

function CheckCircleIcon({ size = 14, color = '#059669' }) {
  return (
    <svg width={size} height={size} fill="none" viewBox="0 0 16 16" style={{ flexShrink: 0 }}>
      <circle cx="8" cy="8" r="6.5" stroke={color} strokeWidth="1.4" />
      <path d="M5 8.2l2 2 4-4.2" stroke={color} strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function AlertTriangleIcon({ size = 14, color = '#D97706' }) {
  return (
    <svg width={size} height={size} fill="none" viewBox="0 0 16 16" style={{ flexShrink: 0 }}>
      <path d="M8 2L14.5 13.5H1.5L8 2z" stroke={color} strokeWidth="1.4" strokeLinejoin="round" />
      <path d="M8 6.5v3" stroke={color} strokeWidth="1.4" strokeLinecap="round" />
      <circle cx="8" cy="11.5" r="0.7" fill={color} />
    </svg>
  );
}

function FolderIcon({ size = 13 }) {
  return (
    <svg width={size} height={size} fill="none" viewBox="0 0 16 16" style={{ flexShrink: 0 }}>
      <path d="M2 4.5A1.5 1.5 0 0 1 3.5 3h3l1.3 1.5h4.7A1.5 1.5 0 0 1 14 6v6a1.5 1.5 0 0 1-1.5 1.5h-9A1.5 1.5 0 0 1 2 12V4.5z" stroke="currentColor" strokeWidth="1.35" strokeLinejoin="round" />
    </svg>
  );
}

function DriftTab({ ds: dataset, onUploadVersion }) {
  const versionsCount = dataset.versions?.length || 0;

  if (versionsCount < 2) {
    return (
      <div className="datasetdetail-card" style={{ padding: '48px 24px', textAlign: 'center' }}>
        <div style={{ width: '48px', height: '48px', borderRadius: '12px', background: '#F1F5F9', color: '#0F9D8A', display: 'flex', alignItems: 'center', justifyContent: 'center', margin: '0 auto 14px' }}>
          <svg width="24" height="24" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.7">
            <path strokeLinecap="round" strokeLinejoin="round" d="M3 17l5-5 4 4 8-8M14 8h6v6" />
          </svg>
        </div>
        <p style={{ fontSize: '15px', fontWeight: 600, color: '#0B1220', margin: 0 }}>
          Insufficient versions for drift analysis
        </p>
        <p style={{ fontSize: '13px', color: '#64748B', marginTop: '6px', marginBottom: '16px' }}>
          PCA drift compares distributions between at least 2 versions. Upload a new version to detect statistical shifts.
        </p>
        <button onClick={onUploadVersion} className="datasetdetail-btn-primary" style={{ margin: '0 auto' }}>
          <svg width="13" height="13" fill="none" viewBox="0 0 14 14"><path d="M7 1v12M1 7h12" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" /></svg>
          Upload New Version
        </button>
      </div>
    );
  }

  const driftList = dataset.pcaDrift || [];
  const driftMeta = dataset.drift_metadata || {};

  if (driftList.length === 0) {
    return (
      <div className="datasetdetail-card" style={{ padding: '48px 24px', textAlign: 'center' }}>
        <div style={{ width: '48px', height: '48px', borderRadius: '12px', background: '#FFFBEB', color: '#D97706', display: 'flex', alignItems: 'center', justifyContent: 'center', margin: '0 auto 14px' }}>
          <AlertTriangleIcon size={24} color="#D97706" />
        </div>
        <p style={{ fontSize: '15px', fontWeight: 600, color: '#0B1220', margin: 0 }}>
          PCA Drift Unavailable
        </p>
        <p style={{ fontSize: '13px', color: '#64748B', marginTop: '6px', maxWidth: '480px', marginInline: 'auto' }}>
          {driftMeta.message || 'PCA drift requires at least 2 common numeric columns, more than 5 rows, and stored files for both compared versions.'}
        </p>
      </div>
    );
  }

  const maxShift = driftMeta.max_shift ?? Math.max(...driftList.map(p => Number(p.shift) || 0));
  const reconstructionMse = driftMeta.reconstruction_mse;
  const isDrifted = driftMeta.drift_detected ?? (maxShift > 0.3 || (reconstructionMse != null && reconstructionMse > 0.5));

  // Backend orders versions newest-first ([curr, prev, ...])
  const currVerLabel = dataset.versions[0]?.label ?? dataset.versions[0]?.version ?? 'HEAD';
  const prevVerLabel = dataset.versions[1]?.label ?? dataset.versions[1]?.version ?? 'Previous';

  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: '20px' }}>
      <div className="datasetdetail-card">
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '16px' }}>
          <div>
            <h2 className="datasetdetail-card-title" style={{ margin: 0 }}>PCA Data Drift</h2>
            <p style={{ fontSize: '12px', color: '#6B7C93', marginTop: '2px', margin: 0 }}>
              Principal component shift between {prevVerLabel} and {currVerLabel}
            </p>
          </div>
          <div
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '6px',
              padding: '5px 10px',
              borderRadius: '8px',
              fontSize: '11.5px',
              fontWeight: 600,
              backgroundColor: isDrifted ? '#FEF3C7' : '#ECFDF5',
              color: isDrifted ? '#D97706' : '#059669',
            }}
          >
            {isDrifted ? <AlertTriangleIcon size={13} color="#D97706" /> : <CheckCircleIcon size={13} color="#059669" />}
            <span>{isDrifted ? 'Significant drift' : 'Low drift'}</span>
          </div>
        </div>

        {/* Statistical Engine Overview Badges */}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px', marginBottom: '18px' }}>
          <div style={{ padding: '10px 14px', borderRadius: '8px', background: '#F8FAFC', border: '1px solid #E2E8F0' }}>
            <span style={{ fontSize: '11px', color: '#64748B', textTransform: 'uppercase', fontWeight: 600 }}>Max Component Shift</span>
            <p style={{ fontSize: '16px', fontWeight: 700, margin: '4px 0 0', color: maxShift > 0.3 ? '#D97706' : '#059669', fontFamily: 'DM Mono, monospace' }}>
              Δ {Number(maxShift).toFixed(3)}
            </p>
          </div>
          <div style={{ padding: '10px 14px', borderRadius: '8px', background: '#F8FAFC', border: '1px solid #E2E8F0' }}>
            <span style={{ fontSize: '11px', color: '#64748B', textTransform: 'uppercase', fontWeight: 600 }}>Reconstruction MSE</span>
            <p style={{ fontSize: '16px', fontWeight: 700, margin: '4px 0 0', color: '#0F172A', fontFamily: 'DM Mono, monospace' }}>
              {reconstructionMse != null ? Number(reconstructionMse).toFixed(4) : '—'}
            </p>
          </div>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
          {driftList.map(pc => {
            const shiftVal = Number(pc.shift) || 0;
            const pct = Math.min((shiftVal / Math.max(0.5, maxShift, 0.35)) * 100, 100);
            const color = shiftVal > 0.3 ? '#EF4444' : shiftVal > 0.15 ? '#F59E0B' : '#10B981';
            return (
              <div key={pc.component}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '6px' }}>
                  <span style={{ fontSize: '12.5px', fontWeight: 500, color: '#0B1220' }}>{pc.component}</span>
                  <span style={{ fontSize: '12px', fontWeight: 600, fontFamily: 'DM Mono, monospace', fontVariantNumeric: 'tabular-nums', color }}>
                    Δ {shiftVal.toFixed(3)} {pc.explainedVar != null ? `(${(pc.explainedVar * 100).toFixed(0)}% var)` : ''}
                  </span>
                </div>
                <div style={{ width: '100%', height: '8px', backgroundColor: '#F0F4F8', borderRadius: '9999px', overflow: 'hidden' }}>
                  <div style={{ height: '100%', borderRadius: '9999px', transition: 'all 0.5s ease', width: `${pct}%`, backgroundColor: color }} />
                </div>
              </div>
            );
          })}
        </div>
      </div>

      <div className="datasetdetail-card">
        <h2 className="datasetdetail-card-title">Drift Summary</h2>
        <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
          {driftList.map(pc => {
            const shiftVal = Number(pc.shift) || 0;
            const high = shiftVal > 0.3;
            const mod = shiftVal > 0.15 && !high;
            return (
              <div key={pc.component} style={{ display: 'flex', alignItems: 'center', gap: '12px', padding: '12px', borderRadius: '8px', backgroundColor: '#F7F9FC', border: '1px solid #E2E8F0' }}>
                <div style={{
                  width: '32px', height: '32px', borderRadius: '8px', display: 'flex', alignItems: 'center', justifyContent: 'center',
                  backgroundColor: high ? '#FEF2F2' : mod ? '#FEF3C7' : '#ECFDF5',
                }}>
                  {high || mod ? <AlertTriangleIcon size={15} color={high ? '#DC2626' : '#D97706'} /> : <CheckCircleIcon size={15} color="#059669" />}
                </div>
                <div style={{ flex: 1 }}>
                  <p style={{ fontSize: '12.5px', fontWeight: 500, color: '#0B1220', margin: 0 }}>{pc.component}</p>
                  <p style={{ fontSize: '11.5px', color: '#6B7C93', margin: 0 }}>
                    {high ? 'Significant distributional shift detected in feature subspace' : mod ? 'Moderate shift — monitor closely' : 'Minimal drift — stable distribution'}
                  </p>
                </div>
              </div>
            );
          })}
        </div>

        <div className="datasetdetail-note-card">
          <p style={{ fontSize: '12px', fontWeight: 600, color: '#0F9D8A', margin: '0 0 4px 0' }}>Statistical Analysis Note</p>
          <p style={{ fontSize: '12px', color: '#3A4A5C', lineHeight: 1.5, margin: 0 }}>
            Comparing {prevVerLabel} → {currVerLabel}.
            {isDrifted
              ? ' High drift detected across primary eigenvectors. Feature re-normalization or model retraining is recommended.'
              : ' Distribution is stable across principal components. Existing models should remain valid.'}
          </p>
        </div>
      </div>
    </div>
  );
}

export default function DatasetDetail({ datasetId, onBack, onCompare }) {
  const [ds, setDs] = useState(null);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState('overview');
  const [toastMsg, setToastMsg] = useState('');
  const [toastType, setToastType] = useState('ok');
  const [deleting, setDeleting] = useState(false);
  const [restoringVer, setRestoringVer] = useState('');
  const [exporting, setExporting] = useState(false);
  const [showDeleteModal, setShowDeleteModal] = useState(false);
  const [deleteError, setDeleteError] = useState('');

  // Tag editing
  const [newTag, setNewTag] = useState('');
  const [savingTag, setSavingTag] = useState(false);

  // Modal State for New Version
  const [showModal, setShowModal] = useState(false);
  const [versionLabel, setVersionLabel] = useState('');
  const [versionNote, setVersionNote] = useState('');
  const [versionFile, setVersionFile] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState('');
  const [dragOver, setDragOver] = useState(false);
  const fileInputRef = useRef(null);

  const showNotice = (msg, type = 'ok') => {
    setToastMsg(msg);
    setToastType(type);
    setTimeout(() => setToastMsg(''), 4000);
  };

  const loadData = useCallback(async () => {
    try {
      const data = await fetchDataset(datasetId);
      if (data) {
        let rawSchema = data.columnSchema || data.column_schema || [];
        if (typeof rawSchema === 'string') {
          try { rawSchema = JSON.parse(rawSchema); } catch { rawSchema = []; }
        }

        let rawPcaDrift = data.pcaDrift || data.pca_drift || [];
        if (typeof rawPcaDrift === 'string') {
          try { rawPcaDrift = JSON.parse(rawPcaDrift); } catch { rawPcaDrift = []; }
        }

        let rawQuality = data.quality || data.quality_breakdown || [];
        if (typeof rawQuality === 'string') {
          try { rawQuality = JSON.parse(rawQuality); } catch { rawQuality = []; }
        }

        const normalizedQuality = (Array.isArray(rawQuality) ? rawQuality : []).map(q => ({
          label: q.label || q.metric || 'Dimension',
          score: Number(q.score ?? 100),
          status: q.status || (Number(q.score ?? 100) >= 90 ? 'Good' : 'Review'),
          issues: Number(q.issues ?? 0),
          detail: q.detail || (q.status ? `Status: ${q.status}` : ''),
        }));

        const versionsList = data.versions || [];

        setDs({
          ...data,
          name: data.name || 'Untitled Dataset',
          desc: data.description || data.desc || 'No description provided.',
          type: data.type || 'Tabular',
          currentVersion: data.current_version || data.currentVersion || 'V1',
          rows: data.rows_count ?? data.rows ?? 0,
          columns: data.columns_count ?? data.columns ?? 0,
          size: data.size_str || data.size || '0 B',
          owner: data.owner || 'You',
          updated: data.updated_at
            ? new Date(data.updated_at).toLocaleDateString()
            : (data.created_at ? new Date(data.created_at).toLocaleDateString() : 'Recently'),
          qualityScore: data.quality_score ?? data.qualityScore ?? 100,
          projectName: data.project_name || null,
          tags: Array.isArray(data.tags) ? data.tags : [],
          versions: versionsList,
          quality: normalizedQuality,
          pcaDrift: Array.isArray(rawPcaDrift) ? rawPcaDrift : [],
          drift_metadata: data.drift_metadata || {},
          columnSchema: Array.isArray(rawSchema) ? rawSchema : [],
        });
      }
    } catch (err) {
      console.error('Failed to load dataset:', err);
    } finally {
      setLoading(false);
    }
  }, [datasetId]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  function openUploadModal() {
    const nextNum = (ds?.versions?.length || 0) + 1;
    setVersionLabel(`V${nextNum}`);
    setVersionNote('');
    setVersionFile(null);
    setUploadError('');
    setShowModal(true);
  }

  async function handleUploadVersion(e) {
    e.preventDefault();
    if (!versionFile) {
      setUploadError('Please choose a file to upload as the new version.');
      return;
    }
    if (!versionLabel.trim()) {
      setUploadError('Please provide a version label (e.g. V2).');
      return;
    }

    setUploading(true);
    setUploadError('');

    try {
      const formData = new FormData();
      formData.append('file', versionFile);
      formData.append('version_label', versionLabel.trim());
      formData.append('version_note', versionNote.trim());

      await uploadNewVersion(datasetId, formData);
      setShowModal(false);
      await loadData();
      showNotice(`Version ${versionLabel.trim()} uploaded and profiled successfully.`);
    } catch (err) {
      console.error('New version upload error:', err);
      setUploadError(err.message || 'Failed to upload new version.');
    } finally {
      setUploading(false);
    }
  }

  async function handleDeleteDataset() {
    if (!ds || deleting) return;
    setDeleting(true);
    setDeleteError('');
    try {
      await deleteDataset(datasetId);
      setShowDeleteModal(false);
      onBack();
    } catch (err) {
      setDeleteError(err.message || 'Failed to delete dataset.');
      setDeleting(false);
    }
  }

  async function handleRestore(ver) {
    const targetRef = ver?.version || ver;
    if (!targetRef || restoringVer) return;
    setRestoringVer(targetRef);
    try {
      await restoreDatasetVersion(datasetId, targetRef);
      await loadData();
      showNotice(`Version ${targetRef} restored as active.`);
    } catch (err) {
      showNotice(err.message || `Could not restore version ${targetRef}.`, 'err');
    } finally {
      setRestoringVer('');
    }
  }

  async function handleDownload(ver) {
    try {
      const v = ver || ds?.currentVersion;
      const filename = await downloadDatasetFile(datasetId, v, ds?.name || 'dataset');
      showNotice(`Downloaded ${filename}`);
    } catch (err) {
      showNotice(err.message || 'Unable to download dataset file.', 'err');
    }
  }

  async function handleExportPdf() {
    if (!ds) return;
    try {
      downloadDatasetReportPdf(ds);
      showNotice(`Exported PDF report for ${ds.name}`);
    } catch (err) {
      showNotice(err.message || 'Failed to generate PDF report.', 'err');
    }
  }

  async function handleExportJson() {
    if (!ds || exporting) return;
    setExporting(true);
    try {
      await exportDatasetProfileJson(datasetId, ds.name);
      showNotice(`Exported JSON profile for ${ds.name}`);
    } catch (err) {
      showNotice(err.message || 'Failed to export JSON profile.', 'err');
    } finally {
      setExporting(false);
    }
  }

  async function handleAddTag(e) {
    e.preventDefault();
    const trimmed = newTag.trim();
    if (!trimmed || savingTag) return;
    if ((ds?.tags || []).some(t => t.toLowerCase() === trimmed.toLowerCase())) {
      setNewTag('');
      return;
    }
    setSavingTag(true);
    try {
      const updatedTags = [...(ds?.tags || []), trimmed];
      await updateDataset(datasetId, { tags: updatedTags });
      setDs(prev => prev ? { ...prev, tags: updatedTags } : prev);
      setNewTag('');
    } catch (err) {
      showNotice(err.message || 'Failed to save tag.', 'err');
    } finally {
      setSavingTag(false);
    }
  }

  async function handleRemoveTag(tagToRemove) {
    if (savingTag) return;
    setSavingTag(true);
    try {
      const updatedTags = (ds?.tags || []).filter(t => t !== tagToRemove);
      await updateDataset(datasetId, { tags: updatedTags });
      setDs(prev => prev ? { ...prev, tags: updatedTags } : prev);
    } catch (err) {
      showNotice(err.message || 'Failed to remove tag.', 'err');
    } finally {
      setSavingTag(false);
    }
  }

  if (loading) {
    return (
      <div style={{ padding: '60px', textAlign: 'center', color: '#64748B' }}>
        <p>Loading dataset details…</p>
      </div>
    );
  }

  if (!ds) {
    return (
      <div style={{ padding: '60px', textAlign: 'center', color: '#64748B' }}>
        <p style={{ fontSize: '16px', fontWeight: 600, color: '#0F172A' }}>Dataset not found</p>
        <button onClick={onBack} className="datasetdetail-btn-primary" style={{ marginTop: '16px', marginInline: 'auto' }}>
          Back to Datasets
        </button>
      </div>
    );
  }

  const tabs = [
    { id: 'overview', label: 'Overview' },
    { id: 'versions', label: `Versions (${(ds.versions || []).length})` },
    { id: 'quality', label: 'Quality Score' },
    { id: 'drift', label: 'Data Drift' },
    { id: 'schema', label: 'Schema' },
  ];

  const scoreMeta = getScoreMeta(ds.qualityScore);
  const topIssues = (ds.quality || []).filter(q => q.score < 95 || q.issues > 0);

  return (
    <div className="datasetdetail-container">
      {/* Breadcrumb */}
      <div className="datasetdetail-breadcrumb">
        <button onClick={onBack} className="datasetdetail-crumb-link">Datasets</button>
        <svg width="12" height="12" fill="none" viewBox="0 0 12 12"><path d="M4.5 3L7.5 6L4.5 9" stroke="#A0AEBF" strokeWidth="1.3" strokeLinecap="round" /></svg>
        <span className="datasetdetail-crumb-current">{ds.name}</span>
        <span className={`datasetdetail-type-pill ${ds.type}`}>{ds.type}</span>
        {ds.projectName && (
          <span style={{ fontSize: '11px', background: '#F1F5F9', color: '#475569', padding: '3px 9px', borderRadius: '6px', fontWeight: 500, display: 'inline-flex', alignItems: 'center', gap: '5px' }}>
            <FolderIcon size={12} />
            {ds.projectName}
          </span>
        )}
      </div>

      {/* Title row */}
      <div className="datasetdetail-header">
        <div>
          <h1 className="datasetdetail-title">{ds.name}</h1>
          <p className="datasetdetail-desc">{ds.desc}</p>
        </div>
        <div className="datasetdetail-actions" style={{ flexWrap: 'wrap' }}>
          {ds.versions.length >= 2 && (
            <button onClick={() => onCompare(ds.id)} className="datasetdetail-btn-outline">
              <svg width="14" height="14" fill="none" viewBox="0 0 14 14"><path d="M2 7h10M2 4h5M2 10h5M9 4l3 3-3 3" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" /></svg>
              Compare Versions
            </button>
          )}
          <button onClick={handleExportPdf} className="datasetdetail-btn-outline">
            <svg width="14" height="14" fill="none" viewBox="0 0 16 16"><path d="M4 2h5.5L13 5.5V14H4V2z" stroke="currentColor" strokeWidth="1.35" strokeLinejoin="round" /><path d="M9.5 2v3.5H13M6 9h4M6 11.5h2.5" stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" /></svg>
            Export Report
          </button>
          <button onClick={handleExportJson} disabled={exporting} className="datasetdetail-btn-outline">
            <svg width="14" height="14" fill="none" viewBox="0 0 16 16"><path d="M6 3.5c-1 0-1.5.5-1.5 1.5v1.8c0 .7-.4 1.2-1 1.2.6 0 1 .5 1 1.2V11c0 1 .5 1.5 1.5 1.5M10 3.5c1 0 1.5.5 1.5 1.5v1.8c0 .7.4 1.2 1 1.2-.6 0-1 .5-1 1.2V11c0 1-.5 1.5-1.5 1.5" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" /></svg>
            {exporting ? 'Exporting…' : 'Export JSON'}
          </button>
          <button onClick={() => handleDownload()} className="datasetdetail-btn-outline">
            <svg width="14" height="14" fill="none" viewBox="0 0 14 14"><path d="M7 1v8M4 6l3 3 3-3M2 11h10" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" /></svg>
            Download
          </button>
          <button onClick={openUploadModal} className="datasetdetail-btn-primary">
            <svg width="14" height="14" fill="none" viewBox="0 0 14 14"><path d="M7 1v12M1 7h12" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" /></svg>
            New Version
          </button>
          <button
            onClick={() => { setDeleteError(''); setShowDeleteModal(true); }}
            disabled={deleting}
            className="datasetdetail-btn-outline"
            style={{ color: '#DC2626', borderColor: '#FECACA', backgroundColor: '#FEF2F2' }}
          >
            Delete
          </button>
        </div>
      </div>

      {/* Stats strip */}
      <div className="datasetdetail-stats-grid">
        {[
          { label: 'Current Version', val: ds.currentVersion, mono: true },
          { label: 'Total Rows', val: fmt(ds.rows), mono: true },
          { label: 'Columns', val: String(ds.columns), mono: true },
          { label: 'File Size', val: ds.size, mono: true },
          { label: 'Owner', val: ds.owner, mono: false },
          { label: 'Last Updated', val: ds.updated, mono: false },
        ].map(s => (
          <div key={s.label} className="datasetdetail-stat-card">
            <p className="datasetdetail-stat-label">{s.label}</p>
            <p className={`datasetdetail-stat-val ${s.mono ? 'mono' : ''}`}>{s.val}</p>
          </div>
        ))}
      </div>

      {/* Toast */}
      {toastMsg && (
        <div
          className="datasetdetail-toast"
          style={toastType === 'err' ? { backgroundColor: '#FEF2F2', borderColor: '#FECACA', color: '#B91C1C' } : undefined}
        >
          {toastType === 'err' ? <AlertTriangleIcon size={14} color="#DC2626" /> : <CheckCircleIcon size={14} color="#059669" />}
          <span>{toastMsg}</span>
        </div>
      )}

      {/* Tabs */}
      <div className="datasetdetail-tabs-pill">
        {tabs.map(t => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={`datasetdetail-tab-btn ${tab === t.id ? 'active' : ''}`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* Tab panels */}
      {tab === 'overview' && (
        <div className="datasetdetail-overview-grid">
          <div style={{ display: 'flex', flexDirection: 'column', gap: '20px', minWidth: 0 }}>
            {/* Version timeline */}
            <div className="datasetdetail-card">
              <h2 className="datasetdetail-card-title">Version Timeline</h2>
              {ds.versions.length === 0 ? (
                <div className="datasetdetail-empty-box">
                  <svg width="16" height="16" fill="none" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6" stroke="currentColor" strokeWidth="1.3" /><path d="M8 5v3.5l2 1.5" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" /></svg>
                  <span>No version snapshots recorded yet. Click &ldquo;New Version&rdquo; to upload one.</span>
                </div>
              ) : (
                <div className="datasetdetail-timeline-wrap">
                  <div className="datasetdetail-timeline-line" />
                  <div className="datasetdetail-timeline-items">
                    {ds.versions.map(v => (
                      <div key={v.id} className="datasetdetail-timeline-item">
                        <div className={`datasetdetail-timeline-badge ${v.status === 'active' ? 'active' : 'inactive'}`}>
                          {v.version}
                        </div>
                        <div className="datasetdetail-timeline-card">
                          <div className="datasetdetail-timeline-header">
                            <span className="datasetdetail-timeline-label">{v.label}</span>
                            {v.status === 'active' && <span className="datasetdetail-timeline-active-tag">Active</span>}
                          </div>
                          <p className="datasetdetail-timeline-note">{v.note || 'No version notes recorded.'}</p>
                          <div className="datasetdetail-timeline-meta">
                            <span style={{ fontFamily: 'DM Mono, monospace' }}>{fmt(v.rows)} rows</span>
                            <span style={{ fontFamily: 'DM Mono, monospace' }}>{v.columns} cols</span>
                            <span style={{ fontFamily: 'DM Mono, monospace' }}>{v.size}</span>
                            <span>{v.date} · {v.author}</span>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* Tags */}
            <div className="datasetdetail-card">
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '12px', gap: '12px', flexWrap: 'wrap' }}>
                <h2 className="datasetdetail-card-title" style={{ margin: 0 }}>Tags</h2>
                <form onSubmit={handleAddTag} style={{ display: 'flex', gap: '6px', alignItems: 'center' }}>
                  <input
                    type="text"
                    value={newTag}
                    onChange={e => setNewTag(e.target.value)}
                    placeholder="Add tag (e.g. genomics)"
                    style={{
                      padding: '5px 10px',
                      fontSize: '12px',
                      border: '1px solid #CBD5E1',
                      borderRadius: '6px',
                      outline: 'none',
                      color: '#0B1220',
                    }}
                  />
                  <button
                    type="submit"
                    disabled={savingTag || !newTag.trim()}
                    className="datasetdetail-btn-outline"
                    style={{ padding: '5px 10px', fontSize: '12px' }}
                  >
                    + Add
                  </button>
                </form>
              </div>
              {ds.tags.length === 0 ? (
                <div className="datasetdetail-empty-box">
                  <svg width="15" height="15" fill="none" viewBox="0 0 16 16"><path d="M2.5 8.5V3a.5.5 0 0 1 .5-.5h5.5L14 8l-5.5 5.5L2.5 8.5z" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" /><circle cx="5.5" cy="5.5" r="0.9" fill="currentColor" /></svg>
                  <span>No tags added yet. Add tags above to organize and filter this dataset.</span>
                </div>
              ) : (
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>
                  {ds.tags.map(t => (
                    <span key={t} className="datasetdetail-tag-pill">
                      <span>{t}</span>
                      <button
                        type="button"
                        onClick={() => handleRemoveTag(t)}
                        className="datasetdetail-tag-remove"
                        aria-label={`Remove tag ${t}`}
                      >
                        <svg width="11" height="11" fill="none" viewBox="0 0 12 12"><path d="M3 3l6 6M9 3l-6 6" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" /></svg>
                      </button>
                    </span>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* Quality summary column */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: '20px', minWidth: 0 }}>
            <div className="datasetdetail-quality-card">
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '12px' }}>
                <h2 className="datasetdetail-card-title" style={{ margin: 0 }}>Quality Score</h2>
                <button
                  type="button"
                  onClick={() => setTab('quality')}
                  style={{ background: 'none', border: 'none', fontSize: '11.5px', fontWeight: 600, color: '#0F9D8A', cursor: 'pointer', padding: 0 }}
                >
                  Details →
                </button>
              </div>
              <ScoreArc score={ds.qualityScore} size={136} />
              <div className={`datasetdetail-grade-pill ${scoreMeta.tier}`}>
                {scoreMeta.tier === 'high' ? <CheckCircleIcon size={12} color="#059669" /> : <AlertTriangleIcon size={12} color={scoreMeta.tier === 'med' ? '#D97706' : '#DC2626'} />}
                <span>{scoreMeta.label}</span>
              </div>
              <p style={{ fontSize: '12px', color: '#64748B', margin: '8px 0 0', lineHeight: 1.45 }}>
                {scoreMeta.summary}
              </p>

              {ds.quality.length > 0 && (
                <div className="datasetdetail-mini-dims">
                  {ds.quality.map(q => {
                    const c = q.score >= 90 ? '#10B981' : q.score >= 75 ? '#F59E0B' : '#EF4444';
                    return (
                      <div key={q.label}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '11.5px', marginBottom: '3px' }}>
                          <span style={{ color: '#334155', fontWeight: 500 }}>{q.label}</span>
                          <span style={{ fontFamily: 'DM Mono, monospace', fontWeight: 600, color: '#0B1220' }}>{q.score}%</span>
                        </div>
                        <div style={{ width: '100%', height: '5px', background: '#E2E8F0', borderRadius: '9999px', overflow: 'hidden' }}>
                          <div style={{ width: `${Math.min(100, q.score)}%`, height: '100%', background: c, borderRadius: '9999px' }} />
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            <div className="datasetdetail-card">
              <h2 className="datasetdetail-card-title">Top Issues</h2>
              {ds.quality.length === 0 ? (
                <div className="datasetdetail-empty-box">
                  <svg width="15" height="15" fill="none" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6.5" stroke="currentColor" strokeWidth="1.3" /><path d="M8 5v3.5M8 11h.01" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" /></svg>
                  <span>Quality dimension details unavailable. Upload a file version to run full profiling.</span>
                </div>
              ) : topIssues.length === 0 ? (
                <div className="datasetdetail-empty-box ok">
                  <CheckCircleIcon size={16} color="#059669" />
                  <span>No data quality issues detected — all profiled dimensions scored ≥ 95/100.</span>
                </div>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
                  {topIssues.slice(0, 4).map(q => (
                    <div key={q.label} style={{ padding: '10px 12px', borderRadius: '8px', background: '#F8FAFC', border: '1px solid #E2E8F0' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                        <div style={{ width: '8px', height: '8px', borderRadius: '9999px', flexShrink: 0, backgroundColor: q.score >= 90 ? '#10B981' : q.score >= 75 ? '#F59E0B' : '#EF4444' }} />
                        <span style={{ fontSize: '12.5px', fontWeight: 600, color: '#0B1220', flex: 1 }}>{q.label}</span>
                        <span style={{ fontSize: '12px', fontWeight: 700, fontFamily: 'DM Mono, monospace', color: '#0B1220' }}>{q.score}/100</span>
                      </div>
                      {q.detail && <p style={{ fontSize: '11.5px', color: '#64748B', margin: '4px 0 0 16px' }}>{q.detail}</p>}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {tab === 'versions' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <p style={{ margin: 0, fontSize: '13px', color: '#6B7C93' }}>
              Showing {ds.versions.length} {ds.versions.length === 1 ? 'version' : 'versions'} for this dataset
            </p>
            <button onClick={openUploadModal} className="datasetdetail-btn-primary" style={{ padding: '6px 14px', fontSize: '12px' }}>
              <svg width="12" height="12" fill="none" viewBox="0 0 12 12"><path d="M6 1v10M1 6h10" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" /></svg>
              Upload New Version
            </button>
          </div>
          {ds.versions.length === 0 ? (
            <div className="datasetdetail-card" style={{ padding: '42px', textAlign: 'center', color: '#64748B' }}>
              No versions recorded for this dataset yet.
            </div>
          ) : (
            <div className="datasetdetail-versions-table">
              <div className="datasetdetail-versions-header">
                {['Version', 'Rows', 'Columns', 'Size', 'Quality', 'Date · Author', 'Actions'].map((h, idx) => (
                  <p key={idx} style={{ fontSize: '11px', fontWeight: 600, color: '#6B7C93', textTransform: 'uppercase', letterSpacing: '0.05em', margin: 0 }}>{h}</p>
                ))}
              </div>
              <div>
                {ds.versions.map(v => (
                  <div key={v.id} className="datasetdetail-versions-row">
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                      <div className={`datasetdetail-timeline-badge ${v.status === 'active' ? 'active' : 'inactive'}`} style={{ position: 'static' }}>{v.version}</div>
                      <div>
                        <p style={{ fontSize: '12.5px', fontWeight: 500, color: '#0B1220', margin: 0 }}>{v.label}</p>
                        {v.status === 'active' && (
                          <span style={{ fontSize: '10px', fontWeight: 600, color: '#0F9D8A', display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                            <span style={{ width: '6px', height: '6px', borderRadius: '9999px', background: '#0F9D8A', display: 'inline-block' }} />
                            Active
                          </span>
                        )}
                      </div>
                    </div>
                    <span style={{ fontSize: '12.5px', fontFamily: 'DM Mono, monospace', fontVariantNumeric: 'tabular-nums', color: '#0B1220' }}>{fmt(v.rows)}</span>
                    <span style={{ fontSize: '12.5px', fontFamily: 'DM Mono, monospace', fontVariantNumeric: 'tabular-nums', color: '#0B1220' }}>{v.columns}</span>
                    <span style={{ fontSize: '12.5px', fontFamily: 'DM Mono, monospace', color: '#0B1220' }}>{v.size}</span>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                      <div style={{ width: '56px', height: '6px', backgroundColor: '#E2E8F0', borderRadius: '9999px', overflow: 'hidden' }}>
                        <div style={{ height: '100%', borderRadius: '9999px', width: `${v.qualityScore}%`, backgroundColor: v.qualityScore >= 90 ? '#10B981' : v.qualityScore >= 75 ? '#F59E0B' : '#EF4444' }} />
                      </div>
                      <span style={{ fontSize: '12px', fontWeight: 600, fontFamily: 'DM Mono, monospace', color: '#0B1220' }}>{v.qualityScore}</span>
                    </div>
                    <div>
                      <p style={{ fontSize: '12px', color: '#3A4A5C', margin: 0 }}>{v.date}</p>
                      <p style={{ fontSize: '11px', color: '#A0AEBF', margin: 0 }}>{v.author}</p>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                      <button
                        onClick={() => handleDownload(v.version)}
                        className="datasetdetail-btn-outline"
                        style={{ padding: '4px 10px', fontSize: '11.5px' }}
                        title={v.has_file ? 'Download version file' : 'Metadata-only SDK capture (no raw file stored)'}
                      >
                        <svg width="12" height="12" fill="none" viewBox="0 0 12 12"><path d="M6 1v7M3 5l3 3 3-3M2 10h8" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" /></svg>
                        Download
                      </button>
                      {v.status === 'archived' && (
                        <button
                          onClick={() => handleRestore(v)}
                          disabled={restoringVer === v.version}
                          className="datasetdetail-btn-outline"
                          style={{ padding: '4px 10px', fontSize: '11.5px', color: '#0F9D8A', backgroundColor: '#E6F7F5', border: '1px solid rgba(15,157,138,0.25)' }}
                        >
                          {restoringVer === v.version ? 'Restoring…' : 'Restore'}
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {tab === 'quality' && (
        <div className="datasetdetail-overview-grid" style={{ gridTemplateColumns: 'minmax(260px, 1fr) minmax(0, 2fr)' }}>
          <div className="datasetdetail-quality-card" style={{ display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
            <h2 className="datasetdetail-card-title" style={{ alignSelf: 'flex-start' }}>Overall Score</h2>
            <ScoreArc score={ds.qualityScore} size={148} />
            <div className={`datasetdetail-grade-pill ${scoreMeta.tier}`}>
              {scoreMeta.tier === 'high' ? <CheckCircleIcon size={12} color="#059669" /> : <AlertTriangleIcon size={12} color={scoreMeta.tier === 'med' ? '#D97706' : '#DC2626'} />}
              <span>{scoreMeta.label}</span>
            </div>
            <p style={{ fontSize: '12px', color: '#6B7C93', marginTop: '8px', textAlign: 'center', lineHeight: 1.5 }}>
              {scoreMeta.summary}
            </p>
            <div style={{ marginTop: '16px', width: '100%', display: 'flex', flexDirection: 'column', gap: '4px' }}>
              {[{ label: '90–100', color: '#10B981', text: 'Excellent' }, { label: '75–89', color: '#F59E0B', text: 'Good' }, { label: '0–74', color: '#EF4444', text: 'Needs work' }].map(r => (
                <div key={r.label} className="datasetdetail-legend-row">
                  <div style={{ width: '8px', height: '8px', borderRadius: '9999px', backgroundColor: r.color }} />
                  <span>{r.label}</span>
                  <span style={{ marginLeft: 'auto' }}>{r.text}</span>
                </div>
              ))}
            </div>
          </div>

          <div className="datasetdetail-card">
            <h2 className="datasetdetail-card-title">Quality Dimensions</h2>
            {ds.quality.length === 0 ? (
              <div className="datasetdetail-empty-box">
                <svg width="16" height="16" fill="none" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6.5" stroke="currentColor" strokeWidth="1.3" /><path d="M8 5v3.5M8 11h.01" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" /></svg>
                <span>No quality dimensions available yet. Upload a dataset file to compute completeness, uniqueness, consistency, and outlier metrics.</span>
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
                {ds.quality.map(q => {
                  const color = q.score >= 90 ? '#10B981' : q.score >= 75 ? '#F59E0B' : '#EF4444';
                  return (
                    <div key={q.label}>
                      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '6px' }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                          <div style={{ width: '8px', height: '8px', borderRadius: '9999px', backgroundColor: color }} />
                          <span style={{ fontSize: '13px', fontWeight: 600, color: '#0B1220' }}>{q.label}</span>
                        </div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                          {q.issues > 0 && (
                            <span style={{ fontSize: '11.5px', color: '#D97706', background: '#FFFBEB', padding: '2px 8px', borderRadius: '9999px', fontWeight: 500 }}>
                              {q.issues.toLocaleString()} {q.issues === 1 ? 'issue' : 'issues'}
                            </span>
                          )}
                          <span style={{ fontSize: '13px', fontWeight: 700, fontFamily: 'DM Mono, monospace', color: '#0B1220', width: '40px', textAlign: 'right' }}>
                            {q.score}%
                          </span>
                        </div>
                      </div>
                      <div style={{ width: '100%', height: '8px', backgroundColor: '#F0F4F8', borderRadius: '9999px', overflow: 'hidden' }}>
                        <div style={{ height: '100%', borderRadius: '9999px', transition: 'all 0.5s ease', width: `${Math.min(100, q.score)}%`, backgroundColor: color }} />
                      </div>
                      {q.detail && (
                        <p style={{ fontSize: '11.5px', color: '#64748B', margin: '5px 0 0 0' }}>{q.detail}</p>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}

      {tab === 'drift' && <DriftTab ds={ds} onUploadVersion={openUploadModal} />}

      {tab === 'schema' && (
        <div className="datasetdetail-card" style={{ padding: 0, overflow: 'hidden' }}>
          <div className="datasetdetail-schema-header">
            <h2 style={{ fontSize: '13.5px', fontWeight: 600, color: '#0B1220', margin: 0 }}>Column Schema — {ds.name} {ds.currentVersion}</h2>
          </div>
          <div className="datasetdetail-schema-cols-head">
            {['Column', 'Type', 'Missing %', 'Unique Values'].map((h, idx) => (
              <p key={idx} style={{ fontSize: '11px', fontWeight: 600, color: '#6B7C93', textTransform: 'uppercase', letterSpacing: '0.05em', margin: 0 }}>{h}</p>
            ))}
          </div>
          <div>
            {(!ds.columnSchema || ds.columnSchema.length === 0) ? (
              <div style={{ padding: '36px', textAlign: 'center', color: '#6B7C93' }}>
                <p style={{ margin: 0, fontSize: '13px', fontWeight: 500 }}>No column schema detected for this dataset.</p>
                <p style={{ margin: '4px 0 0', fontSize: '12px' }}>Schema is automatically generated upon file profiling.</p>
              </div>
            ) : (
              ds.columnSchema.map((col, idx) => {
                const colName = col.name || col.column || `col_${idx + 1}`;
                const colType = col.type || col.raw_type || 'String';
                const missingVal = typeof col.missing === 'number'
                  ? col.missing
                  : (typeof col.null_pct === 'number' ? col.null_pct : (typeof col.missing_pct === 'number' ? col.missing_pct : 0));
                const uniqueVal = typeof col.unique === 'number'
                  ? col.unique
                  : (typeof col.unique_count === 'number' ? col.unique_count : '—');

                return (
                  <div key={colName + idx} className="datasetdetail-schema-row">
                    <span style={{ fontSize: '13px', fontFamily: 'DM Mono, monospace', fontWeight: 500, color: '#0B1220' }}>{colName}</span>
                    <span style={{ fontSize: '11.5px', padding: '2px 8px', borderRadius: '9999px', backgroundColor: '#F0F4F8', color: '#6B7C93', width: 'fit-content', fontFamily: 'DM Mono, monospace' }}>{colType}</span>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                      <div style={{ width: '64px', height: '6px', backgroundColor: '#F0F4F8', borderRadius: '9999px', overflow: 'hidden' }}>
                        <div style={{ height: '100%', borderRadius: '9999px', width: `${Math.min(100, Math.max(0, missingVal))}%`, backgroundColor: missingVal > 10 ? '#EF4444' : missingVal > 3 ? '#F59E0B' : '#10B981' }} />
                      </div>
                      <span style={{ fontSize: '12px', fontFamily: 'DM Mono, monospace', fontVariantNumeric: 'tabular-nums', color: '#6B7C93' }}>{Number(missingVal).toFixed(1)}%</span>
                    </div>
                    <span style={{ fontSize: '12.5px', fontFamily: 'DM Mono, monospace', fontVariantNumeric: 'tabular-nums', color: '#0B1220' }}>{typeof uniqueVal === 'number' ? uniqueVal.toLocaleString() : uniqueVal}</span>
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}

      {/* New Version Modal */}
      {showModal && (
        <div className="datasetdetail-modal-overlay" onClick={() => !uploading && setShowModal(false)}>
          <div className="datasetdetail-modal-card" onClick={e => e.stopPropagation()}>
            <div className="datasetdetail-modal-header">
              <div>
                <h3 className="datasetdetail-modal-title">Upload New Version</h3>
                <p className="datasetdetail-modal-subtitle">Add a new version for {ds.name}</p>
              </div>
              <button
                className="datasetdetail-modal-close-btn"
                onClick={() => !uploading && setShowModal(false)}
                disabled={uploading}
              >
                <svg width="18" height="18" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
                </svg>
              </button>
            </div>

            <form onSubmit={handleUploadVersion}>
              <div className="datasetdetail-modal-body">
                {uploadError && (
                  <div className="datasetdetail-modal-error">
                    <svg width="16" height="16" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                      <circle cx="12" cy="12" r="10" />
                      <line x1="12" y1="8" x2="12" y2="12" />
                      <line x1="12" y1="16" x2="12.01" y2="16" />
                    </svg>
                    <span>{uploadError}</span>
                  </div>
                )}

                <div className="datasetdetail-modal-field">
                  <label className="datasetdetail-modal-label">Dataset File *</label>
                  <input
                    ref={fileInputRef}
                    type="file"
                    style={{ display: 'none' }}
                    onChange={e => {
                      if (e.target.files?.[0]) setVersionFile(e.target.files[0]);
                    }}
                  />
                  {versionFile ? (
                    <div className="datasetdetail-modal-file-selected">
                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px', overflow: 'hidden' }}>
                        <svg width="16" height="16" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                          <path strokeLinecap="round" strokeLinejoin="round" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                        </svg>
                        <span style={{ fontWeight: 600, textOverflow: 'ellipsis', overflow: 'hidden', whiteSpace: 'nowrap' }}>{versionFile.name}</span>
                        <span style={{ fontSize: '11px', opacity: 0.8 }}>({(versionFile.size / 1024).toFixed(0)} KB)</span>
                      </div>
                      <button
                        type="button"
                        className="datasetdetail-modal-remove-file"
                        onClick={() => setVersionFile(null)}
                        aria-label="Remove selected file"
                      >
                        <svg width="14" height="14" fill="none" viewBox="0 0 14 14"><path d="M3 3l8 8M11 3l-8 8" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" /></svg>
                      </button>
                    </div>
                  ) : (
                    <div
                      className={`datasetdetail-modal-dropzone ${dragOver ? 'dragover' : ''}`}
                      onClick={() => fileInputRef.current?.click()}
                      onDragOver={e => { e.preventDefault(); setDragOver(true); }}
                      onDragLeave={() => setDragOver(false)}
                      onDrop={e => {
                        e.preventDefault();
                        setDragOver(false);
                        if (e.dataTransfer.files?.[0]) setVersionFile(e.dataTransfer.files[0]);
                      }}
                    >
                      <svg width="24" height="24" fill="none" viewBox="0 0 24 24" stroke="#0F9D8A" strokeWidth="1.8" style={{ margin: '0 auto 8px', display: 'block' }}>
                        <path strokeLinecap="round" strokeLinejoin="round" d="M7 16a4 4 0 01-.88-7.903A5 5 0 1115.9 6L16 6a5 5 0 011 9.9M15 13l-3-3m0 0l-3 3m3-3v12" />
                      </svg>
                      <p style={{ fontSize: '13px', fontWeight: 500, color: '#0B1220', margin: '0 0 4px 0' }}>
                        Click to browse or drag file here
                      </p>
                      <p style={{ fontSize: '11px', color: '#6B7C93', margin: 0 }}>
                        Supports CSV, TSV, JSON, Parquet, and Excel
                      </p>
                    </div>
                  )}
                </div>

                <div className="datasetdetail-modal-field">
                  <label className="datasetdetail-modal-label">Version Label *</label>
                  <input
                    type="text"
                    className="datasetdetail-modal-input"
                    placeholder="e.g. V2"
                    value={versionLabel}
                    onChange={e => setVersionLabel(e.target.value)}
                    required
                  />
                </div>

                <div className="datasetdetail-modal-field">
                  <label className="datasetdetail-modal-label">Version Note</label>
                  <textarea
                    rows="3"
                    className="datasetdetail-modal-textarea"
                    placeholder="Describe what changed in this version..."
                    value={versionNote}
                    onChange={e => setVersionNote(e.target.value)}
                  />
                </div>
              </div>

              <div className="datasetdetail-modal-footer">
                <button
                  type="button"
                  className="datasetdetail-modal-cancel-btn"
                  onClick={() => setShowModal(false)}
                  disabled={uploading}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="datasetdetail-modal-submit-btn"
                  disabled={uploading || !versionFile}
                >
                  {uploading ? (
                    <>
                      <svg className="animate-spin" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
                        <circle cx="12" cy="12" r="10" strokeOpacity="0.25" />
                        <path d="M12 2a10 10 0 0 1 10 10" strokeLinecap="round" />
                      </svg>
                      Uploading &amp; Profiling…
                    </>
                  ) : (
                    <>
                      <svg width="14" height="14" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                        <path strokeLinecap="round" strokeLinejoin="round" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12" />
                      </svg>
                      Upload Version
                    </>
                  )}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      <ConfirmModal
        open={showDeleteModal}
        title="Delete Dataset"
        itemName={ds.name}
        message="This will permanently delete the dataset, all of its version snapshots, cached files, and linked lineage nodes. This action cannot be undone."
        confirmLabel="Delete Dataset"
        loading={deleting}
        error={deleteError}
        onConfirm={handleDeleteDataset}
        onCancel={() => !deleting && setShowDeleteModal(false)}
      />
    </div>
  );
}
