import { useState, useRef, useEffect } from 'react';
import './Copilot.css';
import './CopilotSteps.css';
import { fetchProjects } from '../lib/api';
import { askCopilot } from '../lib/copilotApi';

const ALL = '__all__';

// Edit these to match your own data. Each card sends its question when clicked.
const ICONS = {
  best: 'M8 1.5l1.9 3.9 4.3.6-3.1 3 .7 4.3L8 11.3 4.2 13.3l.7-4.3-3.1-3 4.3-.6z',
  why: 'M8 2v4M8 10v4M2 8h4M10 8h4',
  notes: 'M4 2h6l3 3v9H4zM10 2v3h3',
  numbers: 'M3 13V8M8 13V3M13 13V6',
  projects: 'M2 6l6-3 6 3-6 3zM2 10l6 3 6-3',
};
const STARTERS = [
  { icon: 'best', title: 'Find the best run', hint: 'Highest accuracy, best model', q: 'Which experiment has the highest accuracy?' },
  { icon: 'why', title: 'Explain a result', hint: 'Why one run beat another', q: 'Why did Experiment 25 perform better than Experiment 20?' },
  { icon: 'notes', title: 'Search my notes', hint: 'Dataset notes and run logs', q: 'What did we note about noisy samples?' },
  { icon: 'numbers', title: 'Crunch the numbers', hint: 'Averages, counts, rankings', q: 'What is the average accuracy per dataset version?' },
];
const COMPARE_PROJECTS = { icon: 'projects', title: 'Compare projects', hint: 'Which one performs best', q: 'Which project performs best?' };

const nowLabel = () => new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

const INITIAL = [
  {
    role: 'assistant',
    content: "Hi! I'm your Research Copilot. Pick a project above and ask about its experiments, dataset versions, notes and lineage. Every answer shows the records it came from.",
    time: nowLabel(),
  },
];

function inline(text) {
  return text.split(/(\*\*[^*]+\*\*|\*[^*\s][^*]*\*)/g).map((p, j) => {
    if (p.length > 4 && p.startsWith('**') && p.endsWith('**')) return <strong key={j} style={{ fontWeight: 600, color: '#0B1220' }}>{p.slice(2, -2)}</strong>;
    if (p.length > 2 && p.startsWith('*') && p.endsWith('*')) return <em key={j}>{p.slice(1, -1)}</em>;
    return p;
  });
}

const isTableRow = line => /^\s*\|.*\|\s*$/.test(line);
const isDivider = line => /^\s*\|[\s|:-]+\|\s*$/.test(line);
const cells = line => line.trim().replace(/^\||\|$/g, '').split('|').map(c => c.trim());

// Paragraphs, bullets, **bold**, *italic* and simple | tables |.
function parseMarkdown(text) {
  const lines = text.split('\n'), out = [];
  for (let i = 0; i < lines.length; i++) {
    if (isTableRow(lines[i]) && lines[i + 1] && isDivider(lines[i + 1])) {
      const head = cells(lines[i]), body = [];
      i += 2;
      while (i < lines.length && isTableRow(lines[i])) body.push(cells(lines[i++]));
      i--;
      out.push(
        <div key={`t${i}`} className="copilot-table-wrap">
          <table className="copilot-table">
            <thead><tr>{head.map((h, j) => <th key={j}>{inline(h)}</th>)}</tr></thead>
            <tbody>{body.map((r, k) => <tr key={k}>{r.map((c, j) => <td key={j}>{inline(c)}</td>)}</tr>)}</tbody>
          </table>
        </div>);
      continue;
    }
    if (!lines[i].trim() && out.length) continue;        // blank lines only separate blocks
    out.push(<p key={i} style={out.length ? { marginTop: '6px' } : { margin: 0 }}>{inline(lines[i].replace(/^\s*[*-]\s+/, '• '))}</p>);
  }
  return out;
}

const BOX_W = 100, BOX_H = 34, GAP_X = 84, GAP_Y = 22;
const short = (text, n) => (text.length > n ? `${text.slice(0, n - 1)}…` : text);

// Left-to-right layers: a node sits one column after the furthest-back node that feeds it.
function layoutGraph(graph) {
  const depth = Object.fromEntries(graph.nodes.map(n => [n.id, 0]));
  for (let i = 0; i < graph.nodes.length; i++) {
    graph.edges.forEach(e => { depth[e.to] = Math.max(depth[e.to], depth[e.from] + 1); });
  }
  const layers = {};
  graph.nodes.forEach(n => { (layers[Math.min(depth[n.id], graph.nodes.length)] ||= []).push(n); });
  const pos = {};
  Object.entries(layers).forEach(([d, list]) => list.forEach((n, row) => {
    pos[n.id] = { x: 8 + d * (BOX_W + GAP_X), y: 8 + row * (BOX_H + GAP_Y) };
  }));
  const columns = Object.keys(layers).length;
  const rows = Math.max(...Object.values(layers).map(l => l.length));
  return { pos, width: 16 + columns * BOX_W + (columns - 1) * GAP_X, height: 16 + rows * BOX_H + (rows - 1) * GAP_Y };
}

function LineageGraph({ graph }) {
  if (!graph?.nodes?.length || !graph?.edges?.length) return null;
  const { pos, width, height } = layoutGraph(graph);
  const byId = Object.fromEntries(graph.nodes.map(n => [n.id, n]));
  return (
    <div className="copilot-graph">
      <div className="copilot-graph-title">Lineage</div>
      <div className="copilot-graph-scroll">
        <svg viewBox={`0 0 ${width} ${height}`} style={{ width: '100%', maxWidth: width, height: 'auto' }} role="img" aria-label="Lineage graph">
          <defs>
            <marker id="lg-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
              <path d="M0,0 L8,4 L0,8 z" fill="#94A3B8" />
            </marker>
          </defs>
          {graph.edges.map((e, i) => {
            const a = pos[e.from], b = pos[e.to];
            if (!a || !b) return null;
            const x1 = a.x + BOX_W, y1 = a.y + BOX_H / 2, x2 = b.x, y2 = b.y + BOX_H / 2, mid = (x1 + x2) / 2;
            return (
              <g key={i}>
                <path d={`M${x1},${y1} C${mid},${y1} ${mid},${y2} ${x2},${y2}`} className="copilot-graph-edge" markerEnd="url(#lg-arrow)" />
                {e.label && <text x={mid} y={(y1 + y2) / 2 - 6} className="copilot-graph-edge-label" textAnchor="middle">{short(e.label, 14)}<title>{e.label}</title></text>}
              </g>
            );
          })}
          {graph.nodes.map(n => (
            <g key={n.id} transform={`translate(${pos[n.id].x},${pos[n.id].y})`}>
              <rect width={BOX_W} height={BOX_H} rx="8" className={`copilot-graph-node ${n.kind}${n.focus ? ' focus' : ''}`} />
              <text x={BOX_W / 2} y={BOX_H / 2 + 4} textAnchor="middle" className="copilot-graph-label">{short(byId[n.id].id, 15)}<title>{n.id}</title></text>
            </g>
          ))}
        </svg>
      </div>
    </div>
  );
}

function Steps({ trace }) {
  if (!trace?.length) return null;
  return (
    <details className="copilot-steps">
      <summary>How I got this · {trace.length} step{trace.length > 1 ? 's' : ''}</summary>
      {trace.map((step, i) => (
        <div key={i} className="copilot-step">
          <div className="copilot-step-head">{i + 1}. {step.action}</div>
          {step.thought && <p className="copilot-step-thought">{step.thought}</p>}
          <pre className="copilot-step-pre">
            {step.action === 'query_database' && step.input?.sql ? step.input.sql : JSON.stringify(step.input)}
          </pre>
          <details>
            <summary>Records returned</summary>
            <pre className="copilot-step-pre">{JSON.stringify(step.observation, null, 2)}</pre>
          </details>
        </div>
      ))}
    </details>
  );
}

const TOOL_LABEL = {
  best_experiment: 'Experiments', find_experiments: 'Experiments', list_experiments: 'Experiments',
  compare_experiments: 'Experiments', compare_versions: 'Dataset versions', trace_lineage: 'Lineage',
  query_database: 'SQL', search_notes: 'Notes', project_overview: 'Projects',
};

function recordCount(obs) {
  if (!obs || obs.ok === false) return 0;
  if (obs.first && obs.second) return 2;
  return (obs.rows || obs.matches || obs.experiments || obs.best || obs.steps || obs.projects || []).length;
}

// What an answer was built from, read straight from the steps the server returned.
function evidenceOf(trace = []) {
  return {
    sources: [...new Set(trace.map(s => TOOL_LABEL[s.action]).filter(Boolean))],
    records: trace.reduce((n, s) => n + recordCount(s.observation), 0),
  };
}

function caveatsOf(trace = []) {
  const all = trace.flatMap(s => s.observation?.warnings || []).filter(w => typeof w === 'string');
  return [...new Set(all)].slice(0, 3);
}

const BotMark = ({ size = 14 }) => (
  <svg width={size} height={size} fill="none" viewBox="0 0 14 14">
    <path d="M7 1.5C4.52 1.5 2.5 3.52 2.5 6c0 2.17 1.4 4 3.33 4.67L7 11.75l1.17-1.08A4.5 4.5 0 0011.5 6c0-2.48-2.02-4.5-4.5-4.5z" fill="white"/>
  </svg>
);

export default function Copilot() {
  const [messages, setMessages] = useState(INITIAL);
  const historyStart = useRef(1);   // index 0 is the greeting
  const [input, setInput] = useState('');
  const [typing, setTyping] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [copied, setCopied] = useState(-1);
  const [projects, setProjects] = useState([]);
  const [projectId, setProjectId] = useState('');
  const bottomRef = useRef(null);
  const boxRef = useRef(null);

  useEffect(() => {
    fetchProjects().then(list => {
      setProjects(list);
      if (list.length) setProjectId(prev => prev || list[0].id);
    });
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, typing]);

  useEffect(() => {                       // how long the current question has been running
    if (!typing) return undefined;
    setSeconds(0);
    const timer = setInterval(() => setSeconds(n => n + 1), 1000);
    return () => clearInterval(timer);
  }, [typing]);

  useEffect(() => {                       // the input grows with what you type, up to about 5 lines
    const box = boxRef.current;
    if (!box) return;
    box.style.height = 'auto';
    box.style.height = `${Math.min(box.scrollHeight, 132)}px`;
  }, [input]);

  // Earlier messages for context. A new project (or "All my projects") starts a fresh context.
  function recentHistory() {
    return messages.slice(historyStart.current).filter(m => !m.failed && m.content)
      .slice(-6).map(m => ({ role: m.role, content: m.content }));
  }

  async function send(text) {
    if (!text.trim() || typing) return;
    setMessages(prev => [...prev, { role: 'user', content: text, time: nowLabel() }]);
    setInput('');
    if (!projectId) {
      setMessages(prev => [...prev, { role: 'assistant', time: nowLabel(), failed: true,
        content: 'Please create a project first, or choose "All my projects".' }]);
      return;
    }
    setTyping(true);
    const result = await askCopilot(projectId === ALL ? null : projectId, text, recentHistory());
    setTyping(false);
    setMessages(prev => [...prev, {
      role: 'assistant', time: nowLabel(), content: result.answer || 'No answer was returned.',
      trace: result.trace, graph: result.graph, failed: !result.ok,
    }]);
  }

  function newChat() {
    historyStart.current = 1;
    setMessages([{ ...INITIAL[0], time: nowLabel() }]);
    setInput('');
  }

  async function copy(index, text) {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(index);
      setTimeout(() => setCopied(c => (c === index ? -1 : c)), 1500);
    } catch { /* clipboard can be blocked; nothing to do */ }
  }

  const isEmpty = messages.length <= 1;
  const everything = projectId === ALL;
  const scopeName = everything ? 'all your projects' : (projects.find(p => p.id === projectId)?.name || 'your project');
  const starters = everything ? [...STARTERS.slice(0, 3), COMPARE_PROJECTS] : STARTERS;

  return (
    <div className="copilot-container">
      {/* Soft moving colour behind the chat (decoration only) */}
      <div className="copilot-bg" aria-hidden="true">
        <span className="copilot-orb orb-a" /><span className="copilot-orb orb-b" /><span className="copilot-orb orb-c" />
      </div>

      {/* Header */}
      <div className="copilot-header">
        <div className="copilot-header-inner">
          <div className="copilot-avatar-icon">
            <svg width="18" height="18" fill="none" viewBox="0 0 18 18">
              <path d="M9 2C5.69 2 3 4.69 3 8c0 2.8 1.8 5.18 4.33 6.02L9 15.5l1.67-1.48A6 6 0 0015 8c0-3.31-2.69-6-6-6z" fill="white" fillOpacity="0.9"/>
              <path d="M7 8.5h4M9 6.5v4" stroke="white" strokeWidth="1.4" strokeLinecap="round"/>
            </svg>
          </div>
          <div className="copilot-title-info">
            <h1 className="copilot-title">Research Copilot</h1>
            <p className="copilot-subtitle">Answering about {scopeName}, with the evidence shown</p>
          </div>
          <div className="copilot-header-actions">
            <label className="copilot-scope">
              <span>Scope</span>
              <select className="copilot-project-select" value={projectId}
                onChange={e => { historyStart.current = messages.length; setProjectId(e.target.value); }} aria-label="Project">
                {projects.length === 0 && <option value="">No projects</option>}
                {projects.length > 0 && <option value={ALL}>All my projects</option>}
                {projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </label>
            <button className="copilot-newchat" onClick={newChat} disabled={isEmpty || typing} title="Clear this conversation">
              <svg width="13" height="13" fill="none" viewBox="0 0 16 16"><path d="M8 3v10M3 8h10" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round"/></svg>
              New chat
            </button>
          </div>
        </div>
      </div>

      {/* Messages */}
      <div className="copilot-messages-area">
        <div className="copilot-messages-inner">
          {isEmpty && (
            <div className="copilot-hero">
              <div className="copilot-hero-mark"><BotMark size={26} /></div>
              <h2 className="copilot-hero-title">What would you like to know?</h2>
              <p className="copilot-hero-sub">
                I answer from {scopeName}: experiments, dataset versions, notes and lineage.
                Every answer shows the records it came from.
              </p>
              <div className="copilot-starters">
                {starters.map(item => (
                  <button key={item.title} className="copilot-starter" onClick={() => send(item.q)}>
                    <span className="copilot-starter-icon">
                      <svg width="16" height="16" fill="none" viewBox="0 0 16 16">
                        <path d={ICONS[item.icon]} stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round"/>
                      </svg>
                    </span>
                    <span className="copilot-starter-text">
                      <strong>{item.title}</strong>
                      <small>{item.hint}</small>
                      <em>{item.q}</em>
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((msg, i) => {
            if (i === 0) return null;                      // the greeting is replaced by the welcome screen
            const answer = msg.role === 'assistant' && !msg.failed;
            const { sources, records } = answer ? evidenceOf(msg.trace) : { sources: [], records: 0 };
            const caveats = answer ? caveatsOf(msg.trace) : [];
            return (
              <div key={i} className={`copilot-msg-row ${msg.role}`}>
                {msg.role === 'assistant' && <div className="copilot-bot-avatar"><BotMark /></div>}
                <div className={`copilot-msg-bubble-wrap ${msg.role}`}>
                  <div className={`copilot-msg-bubble ${msg.role}${msg.failed ? ' failed' : ''}`}>
                    {parseMarkdown(msg.content)}
                    {caveats.length > 0 && (
                      <div className="copilot-caveats">
                        {caveats.map(c => (
                          <div key={c} className="copilot-caveat">
                            <svg width="13" height="13" fill="none" viewBox="0 0 16 16"><path d="M8 2l6.5 11.5h-13zM8 6.5v3M8 11.5v.1" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round"/></svg>
                            <span>{c}</span>
                          </div>
                        ))}
                      </div>
                    )}
                    <LineageGraph graph={msg.graph} />
                    {sources.length > 0 && (
                      <div className="copilot-evidence">
                        <span className="copilot-evidence-lbl">Based on</span>
                        {sources.map(src => <span key={src} className="copilot-chip">{src}</span>)}
                        {records > 0 && <span className="copilot-chip muted">{records} record{records > 1 ? 's' : ''}</span>}
                      </div>
                    )}
                    <Steps trace={msg.trace} />
                  </div>
                  <div className="copilot-msg-meta">
                    <span className="copilot-msg-time">{msg.time}</span>
                    {answer && (
                      <button className="copilot-copy" onClick={() => copy(i, msg.content)}>
                        {copied === i ? 'Copied' : 'Copy'}
                      </button>
                    )}
                  </div>
                </div>
              </div>
            );
          })}

          {typing && (
            <div className="copilot-msg-row assistant">
              <div className="copilot-bot-avatar"><BotMark /></div>
              <div className="copilot-typing-bubble">
                <div className="copilot-typing-dots">
                  {[0, 150, 300].map(d => (
                    <div key={d} className="copilot-typing-dot animate-bounce" style={{ animationDelay: `${d}ms` }} />
                  ))}
                  <span className="copilot-typing-text">
                    {seconds < 20 ? 'Looking through your records…' : 'Still working. The model can be slow when it is busy.'} {seconds}s
                  </span>
                </div>
              </div>
            </div>
          )}
          <div ref={bottomRef} />
        </div>
      </div>

      {/* Input */}
      <div className="copilot-input-bar">
        <div className="copilot-input-inner">
          <textarea
            ref={boxRef}
            rows={1}
            value={input}
            onChange={e => setInput(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(input); } }}
            placeholder="Ask about datasets, experiments, lineage, accuracy, preprocessing..."
            className="copilot-input-field"
          />
          <button
            onClick={() => send(input)}
            disabled={!input.trim() || typing}
            className="copilot-send-btn"
            aria-label="Send"
          >
            <svg width="16" height="16" fill="none" viewBox="0 0 16 16">
              <path d="M2 8L14 2L8 14L7 9L2 8Z" stroke="white" strokeWidth="1.5" strokeLinejoin="round" fill="white"/>
            </svg>
          </button>
        </div>
        <p className="copilot-input-hint">Enter to send · Shift+Enter for a new line</p>
      </div>
    </div>
  );
}
