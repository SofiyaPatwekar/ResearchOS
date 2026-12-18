import { useState, useEffect } from 'react';
import { fetchDataset, compareDatasetVersions } from '../lib/api';
import { downloadVersionComparisonPdf } from '../lib/pdfReport';
import './VersionComparison.css';

function fmt(n) {
  if (n === undefined || n === null) return '0';
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(0)}K`;
  return n.toString();
}

function DiffBadge({ val, inverse }) {
  const positive = inverse ? val < 0 : val > 0;
  const neutral = val === 0;
  return (
    <span className={`version-comp-diff-badge ${neutral ? 'neutral' : positive ? 'positive' : 'negative'}`}>
      {val > 0 ? '+' : ''}{typeof val === 'number' && Math.abs(val) < 1 ? val.toFixed(1) : fmt(Math.round(val))}
    </span>
  );
}

export default function VersionComparison({ datasetId, onBack }) {
  const [ds, setDs] = useState(null);
  const [loading, setLoading] = useState(true);
  const [leftIdx, setLeftIdx] = useState(0);
  const [rightIdx, setRightIdx] = useState(0);
  const [backendDiff, setBackendDiff] = useState(null);

  useEffect(() => {
    async function load() {
      setLoading(true);
      try {
        const data = await fetchDataset(datasetId);
        if (data) {
          const versions = (data.versions && data.versions.length > 0) ? data.versions : [
            {
              id: data.id || 'v1',
              label: data.current_version || 'V1',
              version: data.current_version || 'V1',
              rows: data.rows_count ?? 0,
              columns: data.columns_count ?? 0,
              size: data.size_str || '—',
              qualityScore: data.quality_score ?? 100,
              missingValues: data.missing_values_pct ?? 0,
              duplicates: data.duplicates_pct ?? 0,
              author: 'You',
              note: 'Current active version.',
              date: data.created_at ? new Date(data.created_at).toLocaleDateString() : 'Initial',
            }
          ];
          setDs({ ...data, versions });
          // Backend returns versions newest-first; compare Oldest (Base) -> Newest (HEAD)
          setLeftIdx(versions.length > 1 ? versions.length - 1 : 0);
          setRightIdx(0);
        }
      } catch (err) {
        console.error('Failed to load dataset for comparison', err);
      } finally {
        setLoading(false);
      }
    }
    if (datasetId) load();
  }, [datasetId]);

  // Fetch live comparison diff and PCA drift whenever selected versions change
  useEffect(() => {
    async function fetchDiff() {
      if (!ds?.versions || ds.versions.length < 2) return;
      const leftVer = ds.versions[leftIdx]?.version;
      const rightVer = ds.versions[rightIdx]?.version;
      if (!leftVer || !rightVer) return;

      try {
        const res = await compareDatasetVersions(datasetId, leftVer, rightVer);
        if (res) {
          setBackendDiff(res);
        }
      } catch (err) {
        console.warn('Could not fetch backend comparison', err);
      }
    }
    if (datasetId && ds) fetchDiff();
  }, [datasetId, ds, leftIdx, rightIdx]);

  if (loading) {
    return (
      <div className="version-comp-container" style={{ padding: '60px 0', textAlign: 'center', color: '#6B7C93' }}>
        Loading dataset versions for comparison…
      </div>
    );
  }

  if (!ds) {
    return (
      <div className="version-comp-container" style={{ padding: '40px 0' }}>
        <button onClick={onBack} className="version-comp-breadcrumb-btn" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <svg width="13" height="13" fill="none" viewBox="0 0 13 13"><path d="M8.5 2.5L4.5 6.5l4 4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"/></svg>
          Back to Datasets
        </button>
        <div style={{ color: '#EF4444', marginTop: '20px' }}>Dataset not found.</div>
      </div>
    );
  }

  const left = ds.versions[leftIdx] || ds.versions[0] || {};
  const right = ds.versions[rightIdx] || ds.versions[ds.versions.length - 1] || {};

  const rowDiff = backendDiff?.row_diff ?? ((right.rows || 0) - (left.rows || 0));
  const colDiff = backendDiff?.col_diff ?? ((right.columns || 0) - (left.columns || 0));
  const qualityDiff = backendDiff?.quality_diff ?? ((right.qualityScore || 0) - (left.qualityScore || 0));
  const missingDiff = backendDiff?.missing_diff ?? ((right.missingValues || 0) - (left.missingValues || 0));
  const dupDiff = backendDiff?.dup_diff ?? ((right.duplicates || 0) - (left.duplicates || 0));

  const addedCols = backendDiff?.added_columns ?? [];
  const removedCols = backendDiff?.removed_columns ?? [];
  const typeChanges = backendDiff?.type_changes ?? [];

  const pcaDriftList = (backendDiff?.pca_drift && backendDiff.pca_drift.length > 0)
    ? backendDiff.pca_drift
    : (ds.pcaDrift && ds.pcaDrift.length > 0 ? ds.pcaDrift : []);
  const driftMeta = backendDiff?.drift_metadata || ds.drift_metadata || null;
  const reconstructionMse = driftMeta?.reconstruction_mse ?? null;
  const maxShift = pcaDriftList.length > 0 ? Math.max(...pcaDriftList.map(p => Number(p.shift) || 0)) : 0;
  const maxAxis = Math.max(0.5, maxShift * 1.15);

  const handleExportJson = () => {
    const payload = {
      dataset: { id: ds.id, name: ds.name, current_version: ds.current_version },
      base_version: left,
      compare_version: right,
      diffs: {
        rows: rowDiff,
        columns: colDiff,
        quality_score: qualityDiff,
        missing_values_pct: missingDiff,
        duplicates_pct: dupDiff,
      },
      added_columns: addedCols,
      removed_columns: removedCols,
      type_changes: typeChanges,
      pca_drift: pcaDriftList,
      reconstruction_mse: reconstructionMse,
      exported_at: new Date().toISOString(),
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${(ds.name || 'dataset').replace(/[^a-z0-9._-]/gi, '_')}_${left.label}_vs_${right.label}.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="version-comp-container">
      {/* Breadcrumb */}
      <div className="version-comp-breadcrumb">
        <button onClick={onBack} className="version-comp-breadcrumb-btn">Datasets</button>
        <svg width="12" height="12" fill="none" viewBox="0 0 12 12"><path d="M4.5 3L7.5 6L4.5 9" stroke="#A0AEBF" strokeWidth="1.3" strokeLinecap="round"/></svg>
        <button onClick={onBack} className="version-comp-breadcrumb-btn">{ds.name}</button>
        <svg width="12" height="12" fill="none" viewBox="0 0 12 12"><path d="M4.5 3L7.5 6L4.5 9" stroke="#A0AEBF" strokeWidth="1.3" strokeLinecap="round"/></svg>
        <span className="version-comp-breadcrumb-current">Version Comparison</span>
      </div>

      <div className="version-comp-header">
        <div>
          <h1 className="version-comp-title">Compare Versions — {ds.name}</h1>
          <p className="version-comp-subtitle">Side-by-side schema, quality, and distributional drift comparison</p>
        </div>
        <div className="version-comp-actions">
          <button
            type="button"
            onClick={handleExportJson}
            className="version-comp-export-btn"
          >
            <svg width="13" height="13" fill="none" viewBox="0 0 13 13"><path d="M4 3.5L2 6.5l2 3M9 3.5l2 3-2 3M7 2.5l-1 8" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round"/></svg>
            Export JSON
          </button>
          <button
            type="button"
            onClick={() => downloadVersionComparisonPdf({
              datasetName: ds.name,
              baseVersion: left,
              compareVersion: right,
              diffs: { rowDiff, colDiff, qualityDiff, missingDiff, dupDiff },
              addedCols,
              removedCols,
              typeChanges,
              pcaDriftList,
              maxShift,
              reconstructionMse,
            })}
            className="version-comp-export-btn primary"
          >
            <svg width="13" height="13" fill="none" viewBox="0 0 13 13"><path d="M6.5 1v8M3.5 6.5l3 3 3-3M2 11.5h9" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round"/></svg>
            Export Report
          </button>
        </div>
      </div>

      {/* Version selectors */}
      <div className="version-comp-selectors-grid">
        {[
          { label: 'Base Version', idx: leftIdx, set: setLeftIdx, isBase: true },
          { label: 'Compare Version', idx: rightIdx, set: setRightIdx, isBase: false }
        ].map((sel, si) => (
          <div key={si} className={`version-comp-selector-card ${sel.isBase ? 'base' : 'compare'}`}>
            <p className="version-comp-selector-label">{sel.label}</p>
            <select
              value={sel.idx}
              onChange={e => sel.set(Number(e.target.value))}
              className="version-comp-select"
            >
              {ds.versions.map((v, i) => (
                <option key={v.id} value={i}>{v.label} — {v.date}</option>
              ))}
            </select>
            <div className="version-comp-stats-3">
              {[
                { label: 'Rows', val: fmt(si === 0 ? left.rows : right.rows) },
                { label: 'Columns', val: String(si === 0 ? left.columns : right.columns) },
                { label: 'Quality', val: String(si === 0 ? left.qualityScore : right.qualityScore) }
              ].map(s => (
                <div key={s.label} className="version-comp-stat-cell">
                  <p className="version-comp-stat-lbl">{s.label}</p>
                  <p className="version-comp-stat-val">{s.val}</p>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>

      {/* Change summary cards */}
      <div className="version-comp-summary-grid">
        {[
          { label: 'Row Changes', val: rowDiff, suffix: ' rows' },
          { label: 'Column Changes', val: colDiff, suffix: ' cols' },
          { label: 'Quality Delta', val: qualityDiff, suffix: ' pts' },
          { label: 'Missing Values', val: parseFloat((missingDiff).toFixed(1)), suffix: '%', inverse: true },
        ].map(s => (
          <div key={s.label} className="version-comp-summary-card card-shadow">
            <p className="version-comp-summary-lbl">{s.label}</p>
            <div className="version-comp-summary-val-wrap">
              <span className="version-comp-summary-val">
                {s.val > 0 ? '+' : ''}{s.val < 1 && s.val > -1 ? s.val.toFixed(1) : fmt(Math.round(s.val))}{s.suffix}
              </span>
            </div>
            <div className="version-comp-summary-sub">
              {s.val === 0
                ? <span className="version-comp-no-change">No change</span>
                : <span className={((s.inverse ? s.val < 0 : s.val > 0) ? 'version-comp-status-pos' : 'version-comp-status-neg')} style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                    {(s.inverse ? s.val < 0 : s.val > 0) ? (
                      <>
                        <svg width="10" height="10" viewBox="0 0 10 10" fill="none"><path d="M5 2L8.5 7H1.5L5 2z" fill="currentColor"/></svg>
                        Improved
                      </>
                    ) : (
                      <>
                        <svg width="10" height="10" viewBox="0 0 10 10" fill="none"><path d="M5 8L1.5 3H8.5L5 8z" fill="currentColor"/></svg>
                        Regressed
                      </>
                    )}
                  </span>
              }
            </div>
          </div>
        ))}
      </div>

      {/* Detailed diff table */}
      <div className="version-comp-table-card card-shadow">
        <div className="version-comp-table-header">
          <h2 className="version-comp-table-title">Detailed Diff</h2>
        </div>
        <div className="version-comp-table-rows">
          {[
            { label: 'Rows', base: fmt(left.rows), head: fmt(right.rows), change: rowDiff, inverse: false },
            { label: 'Columns', base: String(left.columns), head: String(right.columns), change: colDiff, inverse: false },
            { label: 'File Size', base: left.size, head: right.size, change: 0, inverse: false },
            { label: 'Missing Values', base: `${left.missingValues}%`, head: `${right.missingValues}%`, change: missingDiff, inverse: true },
            { label: 'Duplicate Records', base: `${left.duplicates}%`, head: `${right.duplicates}%`, change: dupDiff, inverse: true },
            { label: 'Quality Score', base: String(left.qualityScore), head: String(right.qualityScore), change: qualityDiff, inverse: false },
            { label: 'Author', base: left.author, head: right.author, change: 0, inverse: false },
          ].map(row => (
            <div key={row.label} className="version-comp-row">
              <span className="version-comp-col-label">{row.label}</span>
              <span className="version-comp-col-base">{row.base}</span>
              <span className="version-comp-col-head">{row.head}</span>
              <DiffBadge val={row.change} inverse={row.inverse} />
            </div>
          ))}
        </div>
        <div className="version-comp-table-cols-head">
          <span className="version-comp-th">Dimension</span>
          <span className="version-comp-th">{left.label}</span>
          <span className="version-comp-th">{right.label}</span>
          <span className="version-comp-th">Change</span>
        </div>
      </div>

      {/* Column changes & PCA Drift */}
      <div className="version-comp-lower-grid">
        <div className="version-comp-card card-shadow">
          <h2 className="version-comp-sec-title">Column Changes</h2>
          {addedCols.length === 0 && removedCols.length === 0 ? (
            <p className="version-comp-empty-text">No column additions or removals between these versions.</p>
          ) : (
            <div className="version-comp-cols-list">
              {addedCols.map(col => (
                <div key={col} className="version-comp-col-added">
                  <span className="version-comp-col-plus">+</span>
                  <span className="version-comp-col-name-add">{col}</span>
                  <span className="version-comp-col-badge-add">Added</span>
                </div>
              ))}
              {removedCols.map(col => (
                <div key={col} className="version-comp-col-removed">
                  <span className="version-comp-col-minus">−</span>
                  <span className="version-comp-col-name-rem">{col}</span>
                  <span className="version-comp-col-badge-rem">Removed</span>
                </div>
              ))}
            </div>
          )}

          <div className="version-comp-type-changes">
            <p className="version-comp-sub-head">Data Type Changes</p>
            {typeChanges.length === 0 ? (
              <p className="version-comp-sub-desc">No data type changes detected between these versions.</p>
            ) : (
              <div className="version-comp-type-list">
                {typeChanges.map(tc => (
                  <div key={tc.column} className="version-comp-type-row">
                    <span className="version-comp-type-col">{tc.column}</span>
                    <span className="version-comp-type-diff">
                      <code>{tc.base_type ?? tc.from}</code>
                      <svg width="11" height="11" fill="none" viewBox="0 0 12 12"><path d="M2.5 6h7M6.5 3l3 3-3 3" stroke="#6B7C93" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round"/></svg>
                      <code>{tc.head_type ?? tc.to}</code>
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* PCA Drift */}
        <div className="version-comp-card card-shadow">
          <div className="version-comp-card-hdr">
            <h2 className="version-comp-sec-title">PCA Drift Analysis</h2>
            {pcaDriftList && pcaDriftList.length > 0 && (
              <span className={`version-comp-drift-pill ${maxShift > 0.3 ? 'warn' : 'ok'}`} style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                {maxShift > 0.3 ? (
                  <>
                    <svg width="12" height="12" fill="none" viewBox="0 0 12 12"><path d="M6 1.5l4.8 8.5H1.2L6 1.5z" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round"/><path d="M6 4.8v2.4M6 8.6v.2" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round"/></svg>
                    Drift detected
                  </>
                ) : (
                  <>
                    <svg width="12" height="12" fill="none" viewBox="0 0 12 12"><circle cx="6" cy="6" r="4.8" stroke="currentColor" strokeWidth="1.2"/><path d="M3.8 6.1l1.5 1.5 3-3" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round"/></svg>
                    Stable
                  </>
                )}
              </span>
            )}
          </div>
          {!pcaDriftList || pcaDriftList.length === 0 ? (
            <p className="version-comp-empty-text">
              {driftMeta?.message || 'PCA drift analysis requires at least 2 stored dataset versions with numeric columns.'}
            </p>
          ) : (
            <div className="version-comp-drift-list">
              {pcaDriftList.map(pc => {
                const shiftVal = Number(pc.shift) || 0;
                const color = shiftVal > 0.3 ? '#EF4444' : shiftVal > 0.15 ? '#F59E0B' : '#10B981';
                const pct = Math.min(100, (shiftVal / maxAxis) * 100);
                const thresholdPct = Math.min(100, (0.3 / maxAxis) * 100);
                return (
                  <div key={pc.component} className="version-comp-drift-row">
                    <div className="version-comp-drift-content">
                      <div className="version-comp-drift-top">
                        <span className="version-comp-drift-name">
                          {pc.component}
                          {pc.explainedVar != null && (
                            <span style={{ color: '#94A3B8', marginLeft: 6, fontSize: 11 }}>
                              ({(Number(pc.explainedVar) * 100).toFixed(0)}% var)
                            </span>
                          )}
                        </span>
                        <span className="version-comp-drift-delta" style={{ color }}>Shift {shiftVal.toFixed(3)}</span>
                      </div>
                      <div className="version-comp-drift-track">
                        <div className="version-comp-drift-threshold" style={{ left: `${thresholdPct}%` }} title="0.30 significance threshold" />
                        <div
                          className="version-comp-drift-bar"
                          style={{
                            left: '0%',
                            width: `${pct}%`,
                            backgroundColor: color,
                          }}
                        />
                      </div>
                    </div>
                  </div>
                );
              })}
              <p className="version-comp-drift-note">
                Shift measured as normalized centroid L2 distance across principal components (dashed marker at 0.30 threshold).
                {reconstructionMse != null && ` Reconstruction MSE: ${Number(reconstructionMse).toFixed(4)}.`}
              </p>
            </div>
          )}
        </div>
      </div>

      {/* Version notes */}
      <div className="version-comp-notes-box">
        <h2 className="version-comp-notes-title">Change Notes</h2>
        <div className="version-comp-notes-grid">
          {[left, right].map((v, i) => (
            <div key={v.id || i} className="version-comp-note-item">
              <p className="version-comp-note-head" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <span>{v.label}</span>
                {i === 1 && (
                  <span className="version-comp-note-head-tag" style={{ display: 'inline-flex', alignItems: 'center', gap: 3 }}>
                    <svg width="10" height="10" fill="none" viewBox="0 0 12 12"><path d="M2.5 6h7M6.5 3l3 3-3 3" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round"/></svg>
                    COMPARE TARGET
                  </span>
                )}
              </p>
              <p className="version-comp-note-desc">{v.note || 'No changelog note recorded for this version.'}</p>
              <p className="version-comp-note-meta">{v.date} · {v.author}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
