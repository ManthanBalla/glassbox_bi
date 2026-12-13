-- Evaluation Agent persistence. Also included in schema.sql for startup initialization.
CREATE TABLE IF NOT EXISTS evaluation_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    processed_dataset_id UUID NOT NULL REFERENCES processed_datasets(id) ON DELETE CASCADE,
    forecast_job_id UUID NOT NULL REFERENCES forecast_jobs(id) ON DELETE CASCADE,
    selected_model VARCHAR(100),
    status VARCHAR(30) NOT NULL DEFAULT 'queued',
    config_json JSONB,
    reliability_score NUMERIC(5,1),
    evidence_completeness NUMERIC(5,1),
    decision VARCHAR(40),
    methodology_version VARCHAR(40),
    artifact_dir TEXT,
    error_message TEXT,
    started_at TIMESTAMP WITH TIME ZONE,
    finished_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_evaluation_jobs_user ON evaluation_jobs(user_id);
CREATE INDEX IF NOT EXISTS idx_evaluation_jobs_forecast ON evaluation_jobs(forecast_job_id);
