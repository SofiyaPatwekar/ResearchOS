import { supabase } from './supabaseClient';

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';

async function getAuthHeader() {
    try {
        const { data: { session } } = await supabase.auth.getSession();
        if (session?.access_token) {
            return {
                Authorization: `Bearer ${session.access_token}`,
                'Content-Type': 'application/json',
            };
        }
    } catch {
        // ignore
    }
    return { 'Content-Type': 'application/json' };
}

async function parseApiError(res, fallbackMsg) {
    try {
        const json = await res.json();
        return json.detail || json.message || JSON.stringify(json);
    } catch {
        try {
            return (await res.text()) || `${fallbackMsg} (${res.status})`;
        } catch {
            return `${fallbackMsg} (${res.status})`;
        }
    }
}

async function apiRequest(endpoint, options = {}) {
    try {
        const headers = await getAuthHeader();
        const res = await fetch(`${API_BASE_URL}${endpoint}`, {
            ...options,
            headers: {
                ...headers,
                ...(options.headers || {}),
            },
        });

        if (!res.ok) {
            // Handle HTTP errors
            return null;
        }

        return await res.json();
    } catch (err) {
        // Backend offline or network error — fail gracefully
        console.warn(`[API] Failed to fetch ${endpoint}:`, err.message);
        return null;
    }
}

async function apiMutateStrict(endpoint, method, payload, fallbackMsg) {
    const headers = await getAuthHeader();
    const res = await fetch(`${API_BASE_URL}${endpoint}`, {
        method,
        headers,
        ...(payload !== undefined ? { body: JSON.stringify(payload) } : {}),
    });
    if (!res.ok) {
        throw new Error(await parseApiError(res, fallbackMsg));
    }
    return await res.json();
}

// ── Exported API Methods ─────────────────────────────────────────────────────

export async function fetchDashboard() {
    return await apiRequest('/api/dashboard');
}

export async function fetchProjects() {
    const data = await apiRequest('/api/projects');
    return Array.isArray(data) ? data : [];
}

export async function fetchProject(id) {
    return await apiRequest(`/api/projects/${id}`);
}

export async function createProject(payload) {
    return await apiRequest('/api/projects', {
        method: 'POST',
        body: JSON.stringify(payload),
    });
}

export async function fetchDatasets() {
    const data = await apiRequest('/api/datasets');
    return Array.isArray(data) ? data : [];
}

export async function fetchDataset(id) {
    return await apiRequest(`/api/datasets/${id}`);
}

export async function createDataset(payload) {
    return await apiRequest('/api/datasets', {
        method: 'POST',
        body: JSON.stringify(payload),
    });
}

export async function fetchExperiments() {
    const data = await apiRequest('/api/experiments');
    return Array.isArray(data) ? data : [];
}

export async function fetchExperiment(id) {
    return await apiRequest(`/api/experiments/${id}`);
}

export async function createExperiment(payload) {
    return await apiMutateStrict('/api/experiments', 'POST', payload, 'Failed to create experiment');
}

export async function updateExperiment(id, payload) {
    return await apiMutateStrict(`/api/experiments/${id}`, 'PATCH', payload, 'Failed to update experiment');
}

export async function deleteExperiment(id) {
    return await apiMutateStrict(`/api/experiments/${id}`, 'DELETE', undefined, 'Failed to delete experiment');
}

export async function deleteDataset(id) {
    return await apiMutateStrict(`/api/datasets/${encodeURIComponent(id)}`, 'DELETE', undefined, 'Failed to delete dataset');
}

export async function updateDataset(id, payload) {
    return await apiMutateStrict(`/api/datasets/${encodeURIComponent(id)}`, 'PATCH', payload, 'Failed to update dataset');
}

export async function restoreDatasetVersion(datasetId, versionRef) {
    return await apiMutateStrict(
        `/api/datasets/${encodeURIComponent(datasetId)}/versions/${encodeURIComponent(versionRef)}/restore`,
        'POST',
        undefined,
        'Failed to restore dataset version',
    );
}

export async function downloadDatasetFile(datasetId, version, fallbackName = 'dataset') {
    const { data: { session } } = await supabase.auth.getSession();
    const headers = session?.access_token ? { Authorization: `Bearer ${session.access_token}` } : {};
    const q = version ? `?version=${encodeURIComponent(version)}` : '';
    const res = await fetch(`${API_BASE_URL}/api/datasets/${encodeURIComponent(datasetId)}/download${q}`, { headers });
    if (!res.ok) {
        throw new Error(await parseApiError(res, 'File download failed'));
    }
    const disp = res.headers.get('content-disposition') || '';
    const match = disp.match(/filename="?([^"]+)"?/i);
    const filename = match?.[1] || `${fallbackName.replace(/\s+/g, '_')}_${version || 'V1'}.csv`;
    const blob = await res.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
    return filename;
}

export async function exportDatasetProfileJson(datasetId, fallbackName = 'dataset') {
    const { data: { session } } = await supabase.auth.getSession();
    const headers = session?.access_token ? { Authorization: `Bearer ${session.access_token}` } : {};
    const res = await fetch(`${API_BASE_URL}/api/datasets/${encodeURIComponent(datasetId)}/export`, { headers });
    if (!res.ok) {
        throw new Error(await parseApiError(res, 'Export failed'));
    }
    const blob = await res.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${fallbackName.replace(/[^a-z0-9_-]+/gi, '_')}_profile.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
}

export async function fetchLineage() {
    const data = await apiRequest('/api/lineage');
    return data || { nodes: [], edges: [] };
}

export async function fetchResults() {
    const data = await apiRequest('/api/results');
    return Array.isArray(data) ? data : [];
}

export async function fetchTracking() {
    const data = await apiRequest('/api/tracking');
    return Array.isArray(data) ? data : [];
}

export async function uploadDatasetFile(formData) {
    try {
        const { data: { session } } = await supabase.auth.getSession();
        const headers = {};
        if (session?.access_token) {
            headers['Authorization'] = `Bearer ${session.access_token}`;
        }
        const res = await fetch(`${API_BASE_URL}/api/datasets/upload`, {
            method: 'POST',
            headers,
            body: formData,
        });
        if (!res.ok) {
            throw new Error(await parseApiError(res, 'Upload failed'));
        }
        return await res.json();
    } catch (err) {
        console.error('[API] Failed to upload dataset file:', err);
        throw err;
    }
}

export async function uploadNewVersion(datasetId, formData) {
    try {
        const { data: { session } } = await supabase.auth.getSession();
        const headers = {};
        if (session?.access_token) {
            headers['Authorization'] = `Bearer ${session.access_token}`;
        }
        const res = await fetch(`${API_BASE_URL}/api/datasets/${datasetId}/versions`, {
            method: 'POST',
            headers,
            body: formData,
        });
        if (!res.ok) {
            throw new Error(await parseApiError(res, 'Version upload failed'));
        }
        return await res.json();
    } catch (err) {
        console.error('[API] Failed to upload new version:', err);
        throw err;
    }
}

export async function compareDatasetVersions(datasetId, baseVersion, targetVersion) {
    const params = new URLSearchParams();
    if (baseVersion) params.append('base', baseVersion);
    if (targetVersion) params.append('target', targetVersion);
    const queryString = params.toString() ? `?${params.toString()}` : '';
    return await apiRequest(`/api/datasets/${datasetId}/compare${queryString}`);
}

export async function syncTrackingBatch(payload) {
    return await apiRequest('/api/tracking/sync', {
        method: 'POST',
        body: JSON.stringify(payload),
    });
}

export async function toggleTrackingSession(sessionId, status) {
    const q = `session_id=${encodeURIComponent(sessionId)}&status=${encodeURIComponent(status)}`;
    return await apiRequest(`/api/tracking/session/toggle?${q}`, {
        method: 'POST',
    });
}

export async function updateTrackingSession(sessionId, payload) {
    return await apiRequest(`/api/tracking/sessions/${encodeURIComponent(sessionId)}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
    });
}

export async function deleteTrackingSession(sessionId) {
    return await apiRequest(`/api/tracking/sessions/${encodeURIComponent(sessionId)}`, {
        method: 'DELETE',
    });
}

export async function fetchSettings() {
    return await apiRequest('/api/settings');
}

export async function saveSettings(payload) {
    return await apiRequest('/api/settings', {
        method: 'POST',
        body: JSON.stringify(payload),
    });
}
export async function fetchSdkTokens() {
    const data = await apiRequest('/api/settings/sdk-tokens');
    return Array.isArray(data) ? data : [];
}

export async function createSdkToken(payload) {
    return await apiRequest('/api/settings/sdk-tokens', {
        method: 'POST',
        body: JSON.stringify(payload),
    });
}

export async function revokeSdkToken(tokenId) {
    return await apiRequest(`/api/settings/sdk-tokens/${encodeURIComponent(tokenId)}`, {
        method: 'DELETE',
    });
}
