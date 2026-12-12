export interface User { id: string; email: string; display_name: string; created_at: string }

export type RepoStatus = "pending" | "indexing" | "ready" | "failed";

export interface LanguageStat { files: number; lines: number; symbols: number }

export interface Repository {
  id: string; source: string; gh_owner: string; name: string; full_name: string; url: string; description: string | null;
  default_branch: string; head_sha: string | null; primary_language: string | null; stars: number | null; size_kb: number | null;
  status: RepoStatus; status_message: string | null; tree_file_count: number; indexed_file_count: number; skipped_file_count: number;
  symbol_count: number; chunk_count: number; indexed_bytes: number; skip_summary: Record<string, number>;
  language_stats: Record<string, LanguageStat>; is_truncated: boolean; embedding_model: string | null; embedding_dimensions: number | null; embedding_semantic: boolean | null;
  last_indexed_at: string | null; created_at: string;
}

export interface IndexingJob {
  id: string; repository_id: string; status: "queued" | "running" | "completed" | "failed" | "cancelled"; phase: string; commit_sha: string | null;
  files_total: number; files_done: number; files_unchanged: number; chunks_total: number; chunks_embedded: number; chunks_reused: number;
  progress_ratio: number; error: string | null; report: { skipped?: Record<string, number>; failed_files?: { path: string; error: string }[]; warnings?: string[]; embedding?: { provider: string; model: string; dimensions: number; semantic: boolean } };
  started_at: string | null; finished_at: string | null; created_at: string;
}

export interface ConnectResponse { repository: Repository; job: IndexingJob; already_connected: boolean }

export interface FileEntry { path: string; language: string | null; size_bytes: number; line_count: number; status: "indexed" | "skipped" | "failed"; skip_reason: string | null }

export interface Symbol { id: string; name: string; qualified_name: string; kind: string; parent_name: string | null; start_line: number; end_line: number; signature: string | null; docstring: string | null; calls: string[]; file_path: string }

export interface FileDetail {
  path: string; language: string | null; size_bytes: number; line_count: number; status: string; skip_reason: string | null; commit_sha: string | null;
  content: string | null; parse_method: string | null; parse_error: string | null; imports: string[]; has_redactions: boolean; symbols: Symbol[]; chunk_count: number;
}

export interface Citation {
  ref: string; chunk_id: string; file_path: string; symbol_name: string | null; symbol_kind: string; parent_name: string | null; language: string | null;
  start_line: number; end_line: number; commit_sha: string | null; score: number; truncated?: boolean;
}

export interface MessageMeta {
  warnings?: string[]; confidence?: "high" | "medium" | "low"; evidence?: string; insufficient_evidence?: boolean; retrieved_sources?: Citation[];
  meta?: { llm?: { provider: string; model: string | null; configured: boolean }; mode?: string; timings_ms?: Record<string, number>; query?: { rewritten?: boolean } };
  error?: string;
}

export interface Message { id: string; role: "user" | "assistant"; content: string; sources: Citation[]; meta: MessageMeta; created_at: string }
export interface Conversation { id: string; repository_id: string; title: string; created_at: string; updated_at: string }
export interface ConversationDetail extends Conversation { messages: Message[] }

export interface SearchResult { chunk_id: string; file_path: string; symbol_name: string | null; symbol_kind: string; start_line: number; end_line: number; content: string; commit_sha: string | null; score: number; similarity: number | null; signals: Record<string, number> }
export interface SearchResponse { results: SearchResult[]; evidence: string; timings_ms: Record<string, number>; candidate_counts: Record<string, number>; embedding: { provider: string; model: string; semantic: boolean } }

export interface IssueSummary { number: number; title: string; state: string; labels: string[]; comments: number; url: string; updated_at: string | null; author: string | null }

export interface InvestigationStep { name: string; label: string; status: "running" | "done" | "failed"; detail: string | null; at: string }
export interface PatchProposal {
  title: string; file_path: string; ref: string | null; original_code: string; proposed_code: string; explanation: string; risks: string[]; anchored: boolean;
  start_line: number | null; end_line: number | null; diff: string; match_mode: string | null; syntax_check: "ok" | "failed" | "not_checked"; syntax_detail: string | null; status: string; applied: boolean; tests_run: boolean;
}
export interface InvestigationReport {
  issue_summary: string; affected_components: { name: string; description: string; files: string[] }[]; relevant_files: { path: string; reason: string; refs: string[] }[];
  root_causes: { description: string; reasoning: string; confidence: "low" | "medium" | "high"; refs: string[]; status: string }[]; debugging_steps: string[];
  proposed_patches: PatchProposal[]; suggested_tests: { title: string; file_path: string | null; framework: string | null; code: string; covers: string; syntax_check: string }[];
  limitations: string[]; warnings: string[]; overall_confidence: "low" | "medium" | "high"; evidence_strength: string; mode: string;
  evidence: (Citation & { retrieval_query: string | null; relation: string | null })[]; signals: { error_messages: string[]; identifiers: string[]; file_paths: string[] };
  meta: { llm: { provider: string; model: string | null; configured: boolean }; commit_sha: string | null; duration_ms: number };
}
export interface Investigation {
  id: string; repository_id: string; issue_number: number; issue_url: string; issue_title: string; status: "running" | "completed" | "failed";
  issue_snapshot: { labels?: string[]; body?: string; state?: string; author?: string; comments?: { author: string; body: string }[]; injection_suspected?: boolean };
  steps: InvestigationStep[]; report: InvestigationReport | null; error: string | null; commit_sha: string | null; llm_provider: string | null; llm_model: string | null; created_at: string; updated_at: string;
}

export interface Dashboard {
  totals: { repositories: number; ready: number; indexed_files: number; symbols: number; chunks: number; conversations: number; messages: number; investigations: number };
  languages: Record<string, number>;
  recent_activity: { type: "conversation" | "investigation" | "indexing"; id: string; title: string; repository: string; repository_id: string; status?: string; at: string }[];
  recent_conversations: { id: string; title: string; repository: string; repository_id: string; updated_at: string }[];
}

export interface LLMSettings {
  user_provider: string | null; user_model: string | null; saved_keys: { provider: string; last4: string }[];
  active: { provider: string; model: string | null; configured: boolean; source: string };
  server_default: { provider: string; configured: boolean }; supported_providers: Record<string, { default_model: string }>;
  embedding: { provider: string; model: string; dimensions: number; semantic: boolean };
}
