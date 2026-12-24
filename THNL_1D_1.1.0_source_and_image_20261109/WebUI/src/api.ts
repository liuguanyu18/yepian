import type {
  Health,
  Progress,
  ProposalResponse,
  ResultResponse,
  RunData,
  TabularResponse,
  Task,
  TaskSpec,
  WorkspaceFile,
  FileContent,
  Attachment,
  AssistantResponse,
  ChatMessage,
  ChatRecord,
  ChatSummary,
  KnowledgeDocument,
  KnowledgeSource,
  RetrievalMode,
  ModelSettings,
  ModelSettingsUpdate,
  Phase2Health,
  Phase2Job,
} from './types';

export class ThnlApi {
  constructor(public readonly baseUrl: string) {}

  private async request<T>(path: string, init?: RequestInit): Promise<T> {
    const adminToken = localStorage.getItem('thnl-knowledge-admin-token') || '';
    const headers = new Headers(init?.headers);
    if (adminToken) headers.set('X-Knowledge-Admin-Token', adminToken);
    const response = await fetch(`${this.baseUrl}${path}`, { ...init, headers });
    if (!response.ok) {
      let detail = await response.text();
      try {
        detail = JSON.parse(detail).detail ?? detail;
      } catch {
        // Keep the text body when the server does not return JSON.
      }
      throw new Error(`${response.status} ${detail}`);
    }
    if (response.status === 204) return undefined as T;
    return response.json() as Promise<T>;
  }

  health() {
    return this.request<Health>('/api/v1/health');
  }

  modelSettings() {
    return this.request<ModelSettings>('/api/v1/settings/model');
  }

  updateModelSettings(settings: ModelSettingsUpdate) {
    return this.request<ModelSettings>('/api/v1/settings/model', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(settings),
    });
  }

  restoreDefaultModelSettings() {
    return this.request<ModelSettings>('/api/v1/settings/model/restore-default', { method: 'POST' });
  }

  listTasks() {
    return this.request<Task[]>('/api/v1/tasks');
  }

  createTask(
    inputText: string,
    knowledge?: { source_id?: string; query?: string; top_k?: number; filters?: Record<string, unknown> },
    attachments: Attachment[] = [],
    chatId?: string | null,
  ) {
    return this.request<{ run_id: string; status: string }>('/api/v1/tasks', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        input_text: inputText,
        ...(knowledge ? { knowledge } : {}),
        attachments,
        ...(chatId ? { chat_id: chatId } : {}),
      }),
    });
  }

  knowledgeStatus() {
    return this.request<{ configured: boolean; provider: string; endpoint?: string | null; contract_version: string; document_count?: number; indexed_count?: number; processing_count?: number; failed_count?: number; supported_formats?: string[] }>('/api/v1/knowledge/status');
  }

  assistantRespond(message: string, history: ChatMessage[] = [], chatId?: string | null, attachments: Attachment[] = [], retrievalMode: RetrievalMode = 'auto') {
    return this.request<AssistantResponse>('/api/v1/assistant/respond', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        message,
        history: history.slice(-10).map(({ role, content }) => ({ role, content })),
        chat_id: chatId || null,
        attachments,
        retrieval_mode: retrievalMode,
      }),
    });
  }

  listKnowledgeDocuments() { return this.request<KnowledgeDocument[]>('/api/v1/knowledge/documents'); }

  uploadKnowledgeDocument(filename: string, contentBase64: string, source?: string, collection = 'aerospace') {
    return this.request<KnowledgeDocument>('/api/v1/knowledge/documents', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ filename, content_base64: contentBase64, source, collection }) });
  }

  previewKnowledgeDocument(documentId: string) { return this.request<{ document: KnowledgeDocument; content: string }>(`/api/v1/knowledge/documents/${encodeURIComponent(documentId)}/preview`); }
  reindexKnowledgeDocument(documentId: string) { return this.request<KnowledgeDocument>(`/api/v1/knowledge/documents/${encodeURIComponent(documentId)}/reindex`, { method: 'POST' }); }
  deleteKnowledgeDocument(documentId: string) { return this.request<void>(`/api/v1/knowledge/documents/${encodeURIComponent(documentId)}`, { method: 'DELETE' }); }
  searchKnowledge(query: string, topK = 5) { return this.request<{ items: Array<KnowledgeSource & { content?: string }>; sources: KnowledgeSource[]; count: number }>('/api/v1/knowledge/search', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ query, top_k: topK }) }); }

  listChats() {
    return this.request<ChatSummary[]>('/api/v1/chats');
  }

  getChat(chatId: string) {
    return this.request<ChatRecord>(`/api/v1/chats/${encodeURIComponent(chatId)}`);
  }

  renameChat(chatId: string, title: string) {
    return this.request<ChatSummary>(`/api/v1/chats/${encodeURIComponent(chatId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title }),
    });
  }

  deleteChat(chatId: string) {
    return this.request<{ chat_id: string; deleted: boolean }>(`/api/v1/chats/${encodeURIComponent(chatId)}`, {
      method: 'DELETE',
    });
  }

  deleteChatExchange(chatId: string, messageId: string) {
    return this.request<ChatRecord>(`/api/v1/chats/${encodeURIComponent(chatId)}/messages/${encodeURIComponent(messageId)}`, {
      method: 'DELETE',
    });
  }

  ensureTaskChat(runId: string) {
    return this.request<ChatRecord>(`/api/v1/tasks/${encodeURIComponent(runId)}/chat`, {
      method: 'POST',
    });
  }

  progress(runId: string) {
    return this.request<Progress>(`/api/v1/tasks/${encodeURIComponent(runId)}/progress`);
  }

  taskSpec(runId: string) {
    return this.request<TaskSpec>(`/api/v1/tasks/${encodeURIComponent(runId)}/task-spec`);
  }

  proposals(runId: string) {
    return this.request<ProposalResponse>(`/api/v1/tasks/${encodeURIComponent(runId)}/proposals`);
  }

  candidatePoints(runId: string) {
    return this.request<TabularResponse>(`/api/v1/tasks/${encodeURIComponent(runId)}/candidate-points?limit=1000`);
  }

  evaluations(runId: string) {
    return this.request<TabularResponse>(`/api/v1/tasks/${encodeURIComponent(runId)}/evaluations?limit=1000`);
  }

  result(runId: string) {
    return this.request<ResultResponse>(`/api/v1/tasks/${encodeURIComponent(runId)}/result`);
  }

  files(runId: string) {
    return this.request<WorkspaceFile[]>(`/api/v1/tasks/${encodeURIComponent(runId)}/files`);
  }

  content(runId: string, path: string) {
    return this.request<FileContent>(`/api/v1/tasks/${encodeURIComponent(runId)}/content?path=${encodeURIComponent(path)}`);
  }

  belief(runId: string) {
    return this.request<RunData['belief']>(`/api/v1/tasks/${encodeURIComponent(runId)}/belief`);
  }

  stop(runId: string) {
    return this.request<{ run_id: string; status: string }>(`/api/v1/tasks/${encodeURIComponent(runId)}/stop`, {
      method: 'POST',
    });
  }

  deleteTask(runId: string) {
    return this.request<{ run_id: string; deleted: boolean }>(`/api/v1/tasks/${encodeURIComponent(runId)}`, {
      method: 'DELETE',
    });
  }

  resume(runId: string) {
    return this.request<Task>(`/api/v1/tasks/${encodeURIComponent(runId)}/resume`, { method: 'POST' });
  }

  fileUrl(runId: string, path: string) {
    return `${this.baseUrl}/api/v1/tasks/${encodeURIComponent(runId)}/file?path=${encodeURIComponent(path)}`;
  }

  phase2Analysis(jobId: string) {
    return this.request<Phase2Job>(`/api/v1/phase2/analyses/${encodeURIComponent(jobId)}`);
  }

  phase2Health() {
    return this.request<Phase2Health>('/api/v1/phase2/health');
  }

  phase2Content(jobId: string, path: string) {
    return this.request<unknown>(`/api/v1/phase2/analyses/${encodeURIComponent(jobId)}/file?path=${encodeURIComponent(path)}`);
  }

  phase2ReportUrl(jobId: string, path: string) {
    const encoded = path.split('/').map(encodeURIComponent).join('/');
    return `${this.baseUrl}/api/v1/phase2/analyses/${encodeURIComponent(jobId)}/report/${encoded}`;
  }

  phase2ReportRaw(jobId: string, path: string) {
    return fetch(this.phase2ReportUrl(jobId, path)).then((response) => {
      if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
      return response.text();
    });
  }

  phase2ReportAsset(jobId: string, reportPath: string, assetPath: string) {
    const baseDir = reportPath.includes('/') ? reportPath.slice(0, reportPath.lastIndexOf('/') + 1) : '';
    const encoded = (baseDir + assetPath).split('/').map(encodeURIComponent).join('/');
    return fetch(`${this.baseUrl}/api/v1/phase2/analyses/${encodeURIComponent(jobId)}/report/${encoded}`).then(async (response) => {
      if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
      const blob = await response.blob();
      return { blob, contentType: response.headers.get('content-type') || 'application/octet-stream' };
    });
  }

  phase2PdfExport(html: string, filename?: string) {
    return fetch(`${this.baseUrl}/api/v1/phase2/pdf-export`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ html, filename }),
    }).then(async (response) => {
      if (!response.ok) {
        let detail = '';
        try {
          detail = (await response.json())?.detail || '';
        } catch {
          detail = await response.text().catch(() => '');
        }
        throw new Error(detail || `${response.status} ${response.statusText}`);
      }
      return response.blob();
    });
  }
}
