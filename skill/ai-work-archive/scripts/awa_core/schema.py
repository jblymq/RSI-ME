"""台账 schema：与 docs/detailed-design.md §5.3 保持一致（单一事实来源是本文件，文档同步更新）。

契约 v2（2026-12-08）：在 v1 基础上把 §5.2 冻结枚举落为 CHECK 约束。
契约 v3（2026-12-08）：新增 event_identity（§5.4.1）——事件身份取定位键而非内容，
标题、类型、日期、分类变化都不改已登记的事件 ID。
低版本库靠版本不匹配拒绝混用（无存量数据，直接重建）。
"""

CONTRACT_VERSION = 3

LEDGER_DDL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS meta(
  key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS source_instance(
  id TEXT PRIMARY KEY, source TEXT NOT NULL,
  label TEXT NOT NULL, adapter_version TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS cursor(
  source_instance_id TEXT NOT NULL REFERENCES source_instance(id),
  stream TEXT NOT NULL,
  position TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY(source_instance_id, stream));

CREATE TABLE IF NOT EXISTS batch(
  id TEXT PRIMARY KEY, source_instance_id TEXT NOT NULL,
  window_start TEXT NOT NULL, window_end TEXT NOT NULL,
  upper_bound TEXT NOT NULL,
  status TEXT NOT NULL,
  adapter_version TEXT NOT NULL, stats TEXT NOT NULL DEFAULT '{}',
  started_at TEXT NOT NULL, finished_at TEXT,
  UNIQUE(source_instance_id, window_start, window_end, upper_bound),
  CHECK (status IN ('open','collected','distilled','committed','failed')));

CREATE TABLE IF NOT EXISTS raw_ref(
  id TEXT PRIMARY KEY, source_instance_id TEXT NOT NULL,
  locator TEXT NOT NULL, anchor TEXT NOT NULL,
  revision TEXT NOT NULL, observed_at TEXT NOT NULL,
  content_hash TEXT,
  UNIQUE(source_instance_id, locator, anchor, revision));

CREATE TABLE IF NOT EXISTS event(
  id TEXT PRIMARY KEY, occurred_at TEXT NOT NULL, observed_at TEXT NOT NULL,
  tz TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL,
  actor TEXT NOT NULL, title TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '',
  project_id TEXT REFERENCES project(id), work_item_id TEXT REFERENCES work_item(id),
  confidence TEXT NOT NULL, sensitivity TEXT NOT NULL DEFAULT 'internal',
  batch_id TEXT NOT NULL REFERENCES batch(id), created_at TEXT NOT NULL,
  CHECK (kind IN ('task','decision','artifact','delivery','bug','review','learning','admin')),
  CHECK (status IN ('planned','in_progress','done','blocked','cancelled','unknown')),
  CHECK (actor IN ('user','assistant','tool','human_confirm')),
  CHECK (confidence IN ('high','medium','low')),
  CHECK (sensitivity IN ('public','internal','private')));

CREATE TABLE IF NOT EXISTS event_source(
  event_id TEXT NOT NULL REFERENCES event(id),
  raw_ref_id TEXT NOT NULL REFERENCES raw_ref(id),
  role TEXT NOT NULL,
  PRIMARY KEY(event_id, raw_ref_id),
  CHECK (role IN ('primary','supporting')));

CREATE TABLE IF NOT EXISTS event_identity(
  source_instance_id TEXT NOT NULL REFERENCES source_instance(id),
  locator TEXT NOT NULL, anchor TEXT NOT NULL, fact_slot TEXT NOT NULL,
  event_id TEXT NOT NULL UNIQUE REFERENCES event(id),
  PRIMARY KEY(source_instance_id, locator, anchor, fact_slot));

CREATE TABLE IF NOT EXISTS work_item(
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES project(id),
  key TEXT NOT NULL,
  title TEXT NOT NULL, goal TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'in_progress',
  opened_at TEXT NOT NULL, closed_at TEXT,
  UNIQUE(project_id, key));

CREATE TABLE IF NOT EXISTS project(
  id TEXT PRIMARY KEY, display_name TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  sensitivity TEXT NOT NULL DEFAULT 'internal',
  CHECK (status IN ('active','pending','archived')),
  CHECK (sensitivity IN ('public','internal','private')));

CREATE TABLE IF NOT EXISTS project_alias(
  alias TEXT NOT NULL, alias_type TEXT NOT NULL,
  project_id TEXT NOT NULL REFERENCES project(id),
  confidence TEXT NOT NULL, PRIMARY KEY(alias, alias_type));

CREATE TABLE IF NOT EXISTS artifact(
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES project(id),
  logical_name TEXT NOT NULL, kind TEXT NOT NULL, created_at TEXT NOT NULL,
  UNIQUE(project_id, logical_name));

CREATE TABLE IF NOT EXISTS artifact_version(
  id TEXT PRIMARY KEY, artifact_id TEXT NOT NULL REFERENCES artifact(id),
  locator TEXT NOT NULL, locator_kind TEXT NOT NULL,
  content_hash TEXT, size INTEGER, captured_at TEXT NOT NULL,
  availability TEXT NOT NULL,
  archive_state TEXT NOT NULL DEFAULT 'reference_only',
  snapshot_ref TEXT,
  archive_hash TEXT, archive_verified_at TEXT,
  version_at TEXT, version_date_basis TEXT,
  evidence_status TEXT NOT NULL DEFAULT 'unverified',
  UNIQUE(artifact_id, id),
  CHECK (availability IN ('unverified','available','changed','missing','no_permission')),
  CHECK (archive_state IN ('reference_only','stored','incomplete','unavailable')),
  CHECK (archive_state NOT IN ('stored','incomplete') OR
         (snapshot_ref IS NOT NULL AND archive_hash IS NOT NULL AND archive_verified_at IS NOT NULL)));

CREATE TABLE IF NOT EXISTS artifact_preferred(
  artifact_id TEXT PRIMARY KEY REFERENCES artifact(id),
  version_id TEXT NOT NULL, decision_reason TEXT NOT NULL,
  decided_at TEXT NOT NULL,
  FOREIGN KEY(artifact_id, version_id) REFERENCES artifact_version(artifact_id, id));

CREATE TABLE IF NOT EXISTS evidence(
  id TEXT PRIMARY KEY,
  artifact_version_id TEXT REFERENCES artifact_version(id),
  raw_ref_id TEXT REFERENCES raw_ref(id),
  claim_scope TEXT NOT NULL,
  verified_fact TEXT NOT NULL, status TEXT NOT NULL,
  verified_at TEXT, sensitivity TEXT NOT NULL DEFAULT 'internal',
  CHECK (artifact_version_id IS NOT NULL OR raw_ref_id IS NOT NULL),
  CHECK (status IN ('model_claim','located','verified','confirmed','contradicted','stale')),
  CHECK (sensitivity IN ('public','internal','private')));

CREATE TABLE IF NOT EXISTS claim(
  id TEXT PRIMARY KEY, period TEXT NOT NULL, project_id TEXT REFERENCES project(id),
  role TEXT NOT NULL, statement TEXT NOT NULL,
  scope TEXT NOT NULL, metric TEXT NOT NULL DEFAULT '{}',
  review_state TEXT NOT NULL, audience TEXT NOT NULL,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  CHECK (review_state IN ('draft','pending_review','approved','rejected','superseded')));

CREATE TABLE IF NOT EXISTS claim_evidence(
  claim_id TEXT NOT NULL REFERENCES claim(id),
  evidence_id TEXT NOT NULL REFERENCES evidence(id),
  support TEXT NOT NULL,
  PRIMARY KEY(claim_id, evidence_id),
  CHECK (support IN ('full','partial','counter')));

CREATE TABLE IF NOT EXISTS rule_index(
  rule_id TEXT PRIMARY KEY, domain TEXT NOT NULL, title TEXT NOT NULL,
  status TEXT NOT NULL, confidence TEXT NOT NULL,
  file TEXT NOT NULL, line INTEGER NOT NULL, updated_at TEXT NOT NULL,
  CHECK (status IN ('active','proposed','deprecated','conflict')));

CREATE TABLE IF NOT EXISTS proposal(
  id TEXT PRIMARY KEY, date TEXT NOT NULL, domain TEXT NOT NULL,
  kind TEXT NOT NULL,
  payload TEXT NOT NULL, status TEXT NOT NULL,
  decided_at TEXT, decided_by TEXT,
  CHECK (kind IN ('add','strengthen','conflict','deprecate')),
  CHECK (status IN ('pending','accepted','rejected')));

CREATE TABLE IF NOT EXISTS profile_snapshot(
  id TEXT PRIMARY KEY, period TEXT NOT NULL,
  dimension TEXT NOT NULL,
  kind TEXT NOT NULL,
  statement TEXT NOT NULL, confidence TEXT NOT NULL,
  evidence_refs TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(period, dimension, statement),
  CHECK (dimension IN ('strength','pattern','weakness','style','collab','growth')),
  CHECK (kind IN ('fact','inference')));

CREATE TABLE IF NOT EXISTS run_receipt(
  id TEXT PRIMARY KEY, entry TEXT NOT NULL, mode TEXT NOT NULL,
  version TEXT NOT NULL, contract_version INTEGER NOT NULL,
  config_hash TEXT NOT NULL, workspace_id TEXT NOT NULL,
  started_at TEXT NOT NULL, finished_at TEXT,
  status TEXT NOT NULL, coverage TEXT NOT NULL DEFAULT '{}',
  outputs TEXT NOT NULL DEFAULT '[]', error_class TEXT,
  CHECK (status IN ('ok','partial','busy','needs_review','failed','version_mismatch')));

CREATE INDEX IF NOT EXISTS idx_event_day ON event(occurred_at);
CREATE INDEX IF NOT EXISTS idx_event_project ON event(project_id, occurred_at);
CREATE INDEX IF NOT EXISTS idx_event_wi ON event(work_item_id);
CREATE INDEX IF NOT EXISTS idx_av_artifact ON artifact_version(artifact_id);
CREATE INDEX IF NOT EXISTS idx_receipt_day ON run_receipt(started_at);
"""

# locators.db 独立库：真实路径与原始会话 ID（最大泄露面），默认不出现在任何导出（§5.3）。
LOCATORS_DDL = """
CREATE TABLE IF NOT EXISTS locator_map(
  id TEXT PRIMARY KEY,
  real_path TEXT,
  session_ref TEXT,
  sensitivity TEXT NOT NULL DEFAULT 'private');
"""

EXPECTED_TABLES = {
    "meta", "source_instance", "cursor", "batch", "raw_ref", "event",
    "event_source", "event_identity", "work_item", "project", "project_alias", "artifact",
    "artifact_version", "artifact_preferred", "evidence", "claim",
    "claim_evidence", "rule_index", "proposal", "profile_snapshot",
    "run_receipt",
}
