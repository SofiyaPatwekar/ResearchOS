import { supabase } from './supabaseClient';

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';

// Unlike lib/api.js, this keeps the server's error message so the chat can show it.
export async function askCopilot(projectId, question, history = []) {
  try {
    const { data: { session } } = await supabase.auth.getSession();
    const res = await fetch(`${API_BASE_URL}/api/copilot/ask`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(session?.access_token ? { Authorization: `Bearer ${session.access_token}` } : {}),
      },
      body: JSON.stringify({ project_id: projectId, question, history }),
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      const detail = typeof body.detail === 'string' ? body.detail : `The server returned an error (${res.status}).`;
      return { ok: false, answer: detail, trace: [] };
    }
    return body;
  } catch {
    return { ok: false, answer: 'Could not reach the backend. Is it running?', trace: [] };
  }
}
