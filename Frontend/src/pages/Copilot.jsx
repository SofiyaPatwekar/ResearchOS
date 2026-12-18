import { useState, useRef, useEffect } from 'react';
import './Copilot.css';
import './CopilotSteps.css';
import { fetchProjects } from '../lib/api';
import { askCopilot } from '../lib/copilotApi';

const ALL = '__all__';

const SUGGESTIONS = [
  'Which experiment has the highest accuracy?',
  'Why did Experiment 25 perform better than Experiment 20?',
  'Which experiments used learning rate 0.01?',
  'Which runs had overfitting problems?',
  'What is the average accuracy per dataset version?',
];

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

export default function Copilot() {
  const [messages, setMessages] = useState(INITIAL);
  const historyStart = useRef(1);   // index 0 is the greeting
  const [input, setInput] = useState('');
  const [typing, setTyping] = useState(false);
  const [projects, setProjects] = useState([]);
  const [projectId, setProjectId] = useState('');
  const bottomRef = useRef(null);

  useEffect(() => {
    fetchProjects().then(list => {
      setProjects(list);
      if (list.length) setProjectId(prev => prev || list[0].id);
    });
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, typing]);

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

  const showSuggestions = messages.length <= 1;

  return (
    <div className="copilot-container">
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
            <p className="copilot-subtitle">Answers from your project records, with the evidence shown</p>
          </div>
          <div className="copilot-stats-right">
            <select className="copilot-project-select" value={projectId}
              onChange={e => { historyStart.current = messages.length; setProjectId(e.target.value); }} aria-label="Project">
              {projects.length === 0 && <option value="">No projects</option>}
              {projects.length > 0 && <option value={ALL}>All my projects</option>}
              {projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
            <div className="copilot-context-badge">
              <div className="copilot-context-dot animate-pulse" />
              Project context
            </div>
          </div>
        </div>
      </div>

      {/* Messages */}
      <div className="copilot-messages-area">
        <div className="copilot-messages-inner">
          {messages.map((msg, i) => (
            <div key={i} className={`copilot-msg-row ${msg.role}`}>
              {msg.role === 'assistant' && (
                <div className="copilot-bot-avatar">
                  <svg width="14" height="14" fill="none" viewBox="0 0 14 14">
                    <path d="M7 1.5C4.52 1.5 2.5 3.52 2.5 6c0 2.17 1.4 4 3.33 4.67L7 11.75l1.17-1.08A4.5 4.5 0 0011.5 6c0-2.48-2.02-4.5-4.5-4.5z" fill="white"/>
                  </svg>
                </div>
              )}
              <div className={`copilot-msg-bubble-wrap ${msg.role}`}>
                <div className={`copilot-msg-bubble ${msg.role}${msg.failed ? ' failed' : ''}`}>
                  {parseMarkdown(msg.content)}
                  <LineageGraph graph={msg.graph} />
                  <Steps trace={msg.trace} />
                </div>
                <p className="copilot-msg-time">{msg.time}</p>
              </div>
            </div>
          ))}

          {typing && (
            <div className="copilot-msg-row assistant">
              <div className="copilot-bot-avatar">
                <svg width="14" height="14" fill="none" viewBox="0 0 14 14">
                  <path d="M7 1.5C4.52 1.5 2.5 3.52 2.5 6c0 2.17 1.4 4 3.33 4.67L7 11.75l1.17-1.08A4.5 4.5 0 0011.5 6c0-2.48-2.02-4.5-4.5-4.5z" fill="white"/>
                </svg>
              </div>
              <div className="copilot-typing-bubble">
                <div className="copilot-typing-dots">
                  {[0, 150, 300].map(d => (
                    <div key={d} className="copilot-typing-dot animate-bounce" style={{ animationDelay: `${d}ms` }} />
                  ))}
                </div>
              </div>
            </div>
          )}
          <div ref={bottomRef} />
        </div>
      </div>

      {/* Suggestions */}
      {showSuggestions && (
        <div className="copilot-suggestions-bar">
          <p className="copilot-suggestions-lbl">Try asking:</p>
          <div className="copilot-suggestions-chips">
            {SUGGESTIONS.map((s, i) => (
              <button
                key={i}
                onClick={() => send(s)}
                className="copilot-suggestion-chip"
              >
                {s}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Input */}
      <div className="copilot-input-bar">
        <div className="copilot-input-inner">
          <input
            value={input}
            onChange={e => setInput(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && !e.shiftKey && send(input)}
            placeholder="Ask about datasets, experiments, lineage, accuracy, preprocessing..."
            className="copilot-input-field"
          />
          <button
            onClick={() => send(input)}
            disabled={!input.trim() || typing}
            className="copilot-send-btn"
          >
            <svg width="16" height="16" fill="none" viewBox="0 0 16 16">
              <path d="M2 8L14 2L8 14L7 9L2 8Z" stroke="white" strokeWidth="1.5" strokeLinejoin="round" fill="white"/>
            </svg>
          </button>
        </div>
      </div>
    </div>
  );
}
