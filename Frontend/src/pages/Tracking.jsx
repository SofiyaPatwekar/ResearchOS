import { useState, useEffect, useCallback } from 'react';
import {
  fetchTracking,
  fetchSettings,
  syncTrackingBatch,
  toggleTrackingSession,
  updateTrackingSession,
  deleteTrackingSession,
} from '../lib/api';
import './Tracking.css';

const TRACKED_EVENT_ICONS = [
  <svg key="0" width="16" height="16" fill="none" viewBox="0 0 16 16"><ellipse cx="8" cy="4.5" rx="5" ry="2" stroke="currentColor" strokeWidth="1.3"/><path d="M3 4.5v4c0 1.1 2.24 2 5 2s5-.9 5-2v-4" stroke="currentColor" strokeWidth="1.3"/><path d="M3 8.5v3c0 1.1 2.24 2 5 2s5-.9 5-2v-3" stroke="currentColor" strokeWidth="1.3"/></svg>,
  <svg key="1" width="16" height="16" fill="none" viewBox="0 0 16 16"><path d="M6 2v5.5L3 13h10l-3-5.5V2" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round"/><path d="M6 2h4" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round"/></svg>,
  <svg key="2" width="16" height="16" fill="none" viewBox="0 0 16 16"><rect x="3" y="2" width="10" height="12" rx="1.5" stroke="currentColor" strokeWidth="1.3"/><path d="M5.5 6h5M5.5 9h3" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round"/></svg>,
  <svg key="3" width="16" height="16" fill="none" viewBox="0 0 16 16"><path d="M3 8h2l2-5 2 10 2-6 1 3h1" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round"/></svg>,
];

const INITIAL_CONSENT = [
  { id: 'datasets', key: 'upload_dataset_file', label: 'Upload Dataset File', detail: 'Raw data files (Requires explicit consent)', checked: false, required: false },
  { id: 'metadata', key: 'log_metadata', label: 'Log Experiment Metadata', detail: 'Run config, hyperparams, epoch metrics — no raw data', checked: true, required: true },
  { id: 'lineage', key: 'sync_lineage', label: 'Sync Lineage Graph', detail: 'Node/edge structure of your pipeline', checked: true, required: false },
  { id: 'versions', key: 'log_version_hashes', label: 'Log Dataset Version Hashes', detail: 'SHA-256 fingerprints for reproducibility', checked: true, required: false },
];

function StatusDot({ active }) {
  return (
    <span className={`tracking-status-dot ${active ? 'active animate-pulse' : 'inactive'}`} />
  );
}

export default function Tracking() {
  const [consent, setConsent] = useState(INITIAL_CONSENT);
  const [syncing, setSyncing] = useState(false);
  const [synced, setSynced] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [tracking, setTracking] = useState(true);
  const [sessions, setSessions] = useState([]);
  const [selectedToken, setSelectedToken] = useState('');
  const [trackPrefs, setTrackPrefs] = useState({
    autoTrack: true,
    trackDatasets: true,
    trackModels: true,
    trackMetadata: true,
    trackPreprocessing: true,
  });
  const [loading, setLoading] = useState(true);

  const activeSession = sessions.find(s => s.session_token === selectedToken) || sessions[0] || null;

  const applySessionConsent = useCallback((sess) => {
    if (!sess?.consent || Object.keys(sess.consent).length === 0) return;
    setConsent(prev =>
      prev.map(c => ({
        ...c,
        checked: c.required ? true : Boolean(sess.consent[c.key] ?? c.checked),
      }))
    );
  }, []);

  const loadSessions = useCallback(async () => {
    try {
      const [sessList, settingsData] = await Promise.all([
        fetchTracking(),
        fetchSettings(),
      ]);

      if (settingsData?.tracking) {
        setTrackPrefs(prev => ({ ...prev, ...settingsData.tracking }));
      }

      if (Array.isArray(sessList)) {
        setSessions(sessList);
        if (sessList.length > 0) {
          const target = sessList.find(s => s.session_token === selectedToken) || sessList[0];
          if (!selectedToken && target?.session_token) {
            setSelectedToken(target.session_token);
            applySessionConsent(target);
          }
          setTracking(target.status !== 'paused' && target.status !== 'closed' && target.status !== 'discarded');
        }
      }
    } catch (err) {
      console.error('Failed to load tracking sessions', err);
    } finally {
      setLoading(false);
    }
  }, [selectedToken, applySessionConsent]);

  useEffect(() => {
    loadSessions();
    const interval = setInterval(loadSessions, 3500);
    return () => clearInterval(interval);
  }, [loadSessions]);

  function handleSelectSession(tokenVal) {
    setSelectedToken(tokenVal);
    const chosen = sessions.find(s => s.session_token === tokenVal);
    if (chosen) {
      setTracking(chosen.status !== 'paused' && chosen.status !== 'closed' && chosen.status !== 'discarded');
      applySessionConsent(chosen);
    }
  }

  function toggle(id) {
    setConsent(prev => prev.map(c => (c.id === id && !c.required ? { ...c, checked: !c.checked } : c)));
  }

  async function handleToggleStatus() {
    const nextState = !tracking;
    setTracking(nextState);
    if (activeSession?.session_token) {
      const res = await toggleTrackingSession(activeSession.session_token, nextState ? 'active' : 'paused');
      if (!res) {
        setErrorMsg('Could not update session status on backend.');
      } else {
        setErrorMsg('');
      }
    }
  }

  async function handleSync() {
    setSyncing(true);
    setErrorMsg('');
    try {
      const consentObj = {
        upload_dataset_file: Boolean(consent.find(c => c.id === 'datasets')?.checked),
        log_metadata: Boolean(consent.find(c => c.id === 'metadata')?.checked ?? true),
        sync_lineage: Boolean(consent.find(c => c.id === 'lineage')?.checked ?? true),
        log_version_hashes: Boolean(consent.find(c => c.id === 'versions')?.checked ?? true),
      };

      let res;
      if (activeSession?.session_token) {
        res = await updateTrackingSession(activeSession.session_token, {
          status: tracking ? 'active' : 'paused',
          consent: consentObj,
        });
      } else {
        res = await syncTrackingBatch({
          session_id: `ros-sdk-web-${Date.now().toString().slice(-6)}`,
          consent: consentObj,
          datasets: [],
          experiments: [],
        });
      }

      if (!res) {
        setErrorMsg('Failed to sync consent preferences with backend.');
        return;
      }

      await loadSessions();
      setSynced(true);
      setTimeout(() => setSynced(false), 4000);
    } catch (err) {
      console.error('Failed to sync tracking batch', err);
      setErrorMsg('Failed to sync tracking session.');
    } finally {
      setSyncing(false);
    }
  }

  async function handleDiscardSession() {
    if (!activeSession?.session_token) {
      setConsent(INITIAL_CONSENT);
      return;
    }
    const ok = await deleteTrackingSession(activeSession.session_token);
    if (ok) {
      setSelectedToken('');
      await loadSessions();
    } else {
      setErrorMsg('Could not discard session.');
    }
  }

  const trackedEvents = [
    {
      label: 'Dataset loading',
      iconIdx: 0,
      desc: 'File paths, SHA-256 fingerprints, row/column counts',
      active: trackPrefs.autoTrack && trackPrefs.trackDatasets,
    },
    {
      label: 'Model training',
      iconIdx: 1,
      desc: 'Hyperparameters, epoch curves, evaluation scores',
      active: trackPrefs.autoTrack && trackPrefs.trackModels,
    },
    {
      label: 'Experiment metadata',
      iconIdx: 2,
      desc: 'Run IDs, git commit, Python & framework versions',
      active: trackPrefs.autoTrack && trackPrefs.trackMetadata,
    },
    {
      label: 'Preprocessing steps',
      iconIdx: 3,
      desc: 'Scalers, encoders, splits, transform durations',
      active: trackPrefs.autoTrack && trackPrefs.trackPreprocessing,
    },
  ];

  const logs = activeSession?.logs || [];
  const datasetsTouched = logs.filter(l => l.type === 'dataset');
  const preprocessingSteps = logs.filter(l => l.type === 'preprocessing');
  const experimentsRun = logs.filter(l => l.type === 'experiment');
  const modelsTrained = logs.filter(l => l.type === 'model');

  return (
    <div className="tracking-container">
      {/* Header */}
      <div className="tracking-header">
        <div>
          <h1 className="tracking-title">Tracking SDK</h1>
          <p className="tracking-subtitle">Monitor data lineage, experiments, and model training in real time</p>
        </div>
        <div className="tracking-header-actions">
          {sessions.length > 0 && (
            <select
              value={activeSession?.session_token || ''}
              onChange={e => handleSelectSession(e.target.value)}
              aria-label="Select tracking session"
              className="tracking-btn-pause"
              style={{ maxWidth: '220px' }}
            >
              {sessions.map(s => (
                <option key={s.session_token} value={s.session_token}>
                  {s.session_token} ({s.events_count || 0} events)
                </option>
              ))}
            </select>
          )}
          <div className={`tracking-status-badge ${tracking ? 'active' : 'paused'}`}>
            <StatusDot active={tracking} />
            Tracking {tracking ? 'Active' : 'Paused'}
          </div>
          <button onClick={handleToggleStatus} className="tracking-btn-pause">
            {tracking ? 'Pause' : 'Resume'}
          </button>
        </div>
      </div>

      {errorMsg && (
        <div style={{ padding: '10px 14px', background: '#FEF2F2', border: '1px solid #FECACA', borderRadius: '10px', fontSize: '12.5px', color: '#B91C1C' }}>
          {errorMsg}
        </div>
      )}

      <div className="tracking-grid">
        {/* Left column: status + session */}
        <div className="tracking-col-main">
          {/* Tracking Status card */}
          <div className="tracking-card card-shadow">
            <div className="tracking-card-header">
              <h2 className="tracking-card-title">Tracking Status</h2>
              <span className="tracking-session-id">
                {activeSession?.session_token || (loading ? 'Loading…' : 'ros-sdk-standby')}
              </span>
            </div>
            <div className="tracking-events-grid">
              {trackedEvents.map(ev => (
                <div key={ev.label} className={`tracking-event-item ${ev.active ? 'active' : 'inactive'}`}>
                  <span className={`tracking-event-icon ${ev.active ? 'active' : 'inactive'}`}>
                    {TRACKED_EVENT_ICONS[ev.iconIdx]}
                  </span>
                  <div className="tracking-event-body">
                    <div className="tracking-event-top">
                      <span className="tracking-event-label">{ev.label}</span>
                      <StatusDot active={ev.active} />
                    </div>
                    <p className="tracking-event-desc">{ev.desc}</p>
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Session Summary */}
          <div className="tracking-card card-shadow">
            <div className="tracking-card-header">
              <h2 className="tracking-card-title">Session Summary</h2>
              <div className="tracking-session-meta">
                <span className="tracking-session-time">
                  {activeSession?.created_at ? new Date(activeSession.created_at).toLocaleString() : 'Standby · Ready to track'}
                </span>
                <span style={{ margin: '0 6px' }}>·</span>
                {activeSession?.status || 'Standby'}
              </div>
            </div>

            {/* Datasets touched */}
            <div className="tracking-section-group">
              <h3 className="tracking-section-title">Datasets Touched</h3>
              <div className="tracking-items-list">
                {datasetsTouched.length > 0 ? (
                  datasetsTouched.map((d, i) => (
                    <div key={i} className="tracking-item-row">
                      <span className="tracking-item-icon-teal">
                        <svg width="16" height="16" fill="none" viewBox="0 0 16 16">
                          <ellipse cx="8" cy="4.5" rx="5" ry="2" stroke="currentColor" strokeWidth="1.3"/>
                          <path d="M3 4.5v4c0 1.1 2.24 2 5 2s5-.9 5-2v-4" stroke="currentColor" strokeWidth="1.3"/>
                          <path d="M3 8.5v3c0 1.1 2.24 2 5 2s5-.9 5-2v-3" stroke="currentColor" strokeWidth="1.3"/>
                        </svg>
                      </span>
                      <div className="tracking-item-content">
                        <span className="tracking-item-name">{d.name || d.label || d.title}</span>
                        <span className="tracking-item-version">{d.version || 'V1'}</span>
                      </div>
                      <span className="tracking-item-action">{d.action || 'loaded'}</span>
                      <span className="tracking-item-timestamp">{d.time || 'just now'}</span>
                    </div>
                  ))
                ) : (
                  <div style={{ padding: '14px', fontSize: '13px', color: '#94A3B8', textAlign: 'center' }}>
                    No dataset events recorded in current session
                  </div>
                )}
              </div>
            </div>

            {/* Preprocessing steps */}
            {preprocessingSteps.length > 0 && (
              <div className="tracking-section-group">
                <h3 className="tracking-section-title">Preprocessing Steps</h3>
                <div className="tracking-items-list">
                  {preprocessingSteps.map((p, i) => (
                    <div key={i} className="tracking-item-row">
                      <span className="tracking-item-icon-teal">{TRACKED_EVENT_ICONS[3]}</span>
                      <div className="tracking-item-content">
                        <span className="tracking-item-name">{p.name || p.title}</span>
                        <span className="tracking-item-model">{p.desc}</span>
                      </div>
                      <span className="tracking-item-action">{p.action || 'transformed'}</span>
                      <span className="tracking-item-timestamp">{p.time || 'just now'}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Experiments run */}
            <div className="tracking-section-group">
              <h3 className="tracking-section-title">Experiments Run</h3>
              <div className="tracking-items-list">
                {experimentsRun.length > 0 ? (
                  experimentsRun.map((e, i) => (
                    <div key={i} className="tracking-item-row">
                      <span className="tracking-item-icon-purple">
                        <svg width="16" height="16" fill="none" viewBox="0 0 16 16">
                          <path d="M6 2v5.5L3 13h10l-3-5.5V2" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round"/>
                          <path d="M6 2h4" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round"/>
                        </svg>
                      </span>
                      <div className="tracking-item-content">
                        <span className="tracking-item-name">{e.name || e.title || 'Experiment'}</span>
                        <span className="tracking-item-model">{e.model || e.desc || 'Estimator'}</span>
                      </div>
                      <span className="tracking-item-acc">{e.accuracy != null ? `${e.accuracy}%` : '—'}</span>
                      <span className="tracking-item-status">{e.status || 'completed'}</span>
                      <span className="tracking-item-timestamp">{e.time || 'just now'}</span>
                    </div>
                  ))
                ) : (
                  <div style={{ padding: '14px', fontSize: '13px', color: '#94A3B8', textAlign: 'center' }}>
                    No experiments initiated in current session
                  </div>
                )}
              </div>
            </div>

            {/* Models trained */}
            <div className="tracking-section-group">
              <h3 className="tracking-section-title">Models Trained</h3>
              <div className="tracking-items-list">
                {modelsTrained.length > 0 ? (
                  modelsTrained.map((m, i) => (
                    <div key={i} className="tracking-item-row">
                      <span className="tracking-item-icon-cyan">
                        <svg width="16" height="16" fill="none" viewBox="0 0 16 16">
                          <rect x="3" y="5" width="10" height="8" rx="1.5" stroke="currentColor" strokeWidth="1.3"/>
                          <path d="M6 5V4a2 2 0 0 1 4 0v1" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round"/>
                          <circle cx="6" cy="9" r="1" fill="currentColor"/>
                          <circle cx="10" cy="9" r="1" fill="currentColor"/>
                        </svg>
                      </span>
                      <div className="tracking-item-content">
                        <span className="tracking-item-name">{m.name || m.title}</span>
                      </div>
                      <span className="tracking-item-sub">{m.epochs ? `${m.epochs} epochs` : '—'}</span>
                      <span className="tracking-item-sub">{m.size || '—'}</span>
                      <span className="tracking-item-timestamp">{m.time || 'just now'}</span>
                    </div>
                  ))
                ) : (
                  <div style={{ padding: '14px', fontSize: '13px', color: '#94A3B8', textAlign: 'center' }}>
                    No model checkpoints saved in current session
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>

        {/* Right column: consent panel */}
        <div className="tracking-col-side">
          <div className="tracking-card card-shadow">
            <h2 className="tracking-card-title" style={{ marginBottom: 4 }}>Sync Consent</h2>
            <p className="tracking-event-desc" style={{ marginBottom: 16 }}>Choose what to sync to your ResearchOS workspace.</p>

            {/* Privacy notice */}
            <div className="tracking-privacy-alert">
              <span className="tracking-privacy-icon">
                <svg width="15" height="15" fill="none" viewBox="0 0 15 15">
                  <rect x="2.5" y="6.5" width="10" height="7.5" rx="1.5" stroke="currentColor" strokeWidth="1.3"/>
                  <path d="M5 6.5V5a2.5 2.5 0 0 1 5 0v1.5" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round"/>
                </svg>
              </span>
              <p className="tracking-privacy-text">
                Dataset files are never uploaded without your explicit consent in the SDK or here.
              </p>
            </div>

            <div className="tracking-consent-list">
              {consent.map(c => (
                <label
                  key={c.id}
                  className={`tracking-consent-item ${c.checked ? 'checked' : ''} ${c.required ? 'required' : ''}`}
                  onClick={() => toggle(c.id)}
                >
                  <div className={`tracking-checkbox ${c.checked ? 'checked' : ''}`}>
                    {c.checked && (
                      <svg width="10" height="8" viewBox="0 0 10 8" fill="none">
                        <path d="M1 4L3.5 6.5L9 1" stroke="white" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round"/>
                      </svg>
                    )}
                  </div>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div className="tracking-consent-top">
                      <span className="tracking-consent-label">{c.label}</span>
                      {c.required && <span className="tracking-consent-badge">required</span>}
                    </div>
                    <p className="tracking-consent-detail">{c.detail}</p>
                  </div>
                </label>
              ))}
            </div>

            {synced && (
              <div className="tracking-synced-banner">
                <svg width="14" height="14" fill="none" viewBox="0 0 14 14">
                  <path d="M2 7L5.5 10.5L12 3" stroke="#16A34A" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"/>
                </svg>
                Consent &amp; session updated!
              </div>
            )}

            <div className="tracking-actions">
              <button
                onClick={handleDiscardSession}
                className="tracking-btn-cancel"
              >
                {activeSession ? 'Discard Session' : 'Reset'}
              </button>
              <button
                onClick={handleSync}
                disabled={syncing || !consent.some(c => c.checked)}
                className="tracking-btn-sync gradient-teal"
              >
                {syncing ? (
                  <>
                    <svg className="animate-spin" width="13" height="13" viewBox="0 0 13 13" fill="none">
                      <circle cx="6.5" cy="6.5" r="5" stroke="rgba(255,255,255,0.35)" strokeWidth="1.5"/>
                      <path d="M6.5 1.5A5 5 0 0 1 11.5 6.5" stroke="white" strokeWidth="1.5" strokeLinecap="round"/>
                    </svg>
                    Syncing…
                  </>
                ) : 'Confirm & Sync'}
              </button>
            </div>
          </div>

          {/* SDK snippet */}
          <div className="tracking-code-card card-shadow">
            <h3 className="tracking-code-title">Python SDK</h3>
            <pre className="tracking-code-block">
{`import researchos as ros

ros.init(project="Cancer-Biomarkers-Study", token="ros_live_...")

with ros.experiment("rf-baseline"):
    df = pd.read_csv("cancer_biomarkers_v1_baseline.csv")
    clf.fit(X_train, y_train)
    clf.score(X_test, y_test)

ros.stop(interactive=True)`}
            </pre>
          </div>
        </div>
      </div>
    </div>
  );
}
