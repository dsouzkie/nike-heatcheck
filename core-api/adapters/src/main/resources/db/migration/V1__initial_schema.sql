-- HeatCheck Core API Initial Schema (ADR-0011, ADR-0017, ADR-0018)

CREATE TABLE families (
    family_id     VARCHAR(32) PRIMARY KEY,
    name          VARCHAR(255) NOT NULL,
    product_type  VARCHAR(128),
    department    VARCHAR(128),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE model_versions (
    version       VARCHAR(64) PRIMARY KEY,
    data_cutoff   DATE,
    is_active     BOOLEAN NOT NULL DEFAULT FALSE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Range-partitioned by week_start with a DEFAULT partition so unlisted weeks always succeed.
CREATE TABLE weekly_scores (
    family_id        VARCHAR(32)      NOT NULL REFERENCES families(family_id),
    week_start       DATE             NOT NULL,
    model_version    VARCHAR(64)      NOT NULL REFERENCES model_versions(version),
    raw_score        DOUBLE PRECISION NOT NULL,
    calibrated_prob  DOUBLE PRECISION NOT NULL,
    rank             INTEGER          NOT NULL,
    is_flagged       BOOLEAN          NOT NULL DEFAULT FALSE,
    created_at       TIMESTAMPTZ      NOT NULL DEFAULT NOW(),
    PRIMARY KEY (family_id, week_start, model_version)
) PARTITION BY RANGE (week_start);

CREATE TABLE weekly_scores_2018 PARTITION OF weekly_scores
    FOR VALUES FROM ('2018-01-01') TO ('2019-01-01');
CREATE TABLE weekly_scores_2019 PARTITION OF weekly_scores
    FOR VALUES FROM ('2019-01-01') TO ('2020-01-01');
CREATE TABLE weekly_scores_2020 PARTITION OF weekly_scores
    FOR VALUES FROM ('2020-01-01') TO ('2021-01-01');
CREATE TABLE weekly_scores_default PARTITION OF weekly_scores DEFAULT;

-- Watchlist access pattern: WHERE week_start = ? AND model_version = ? AND calibrated_prob >= ? ORDER BY rank ASC
CREATE INDEX idx_weekly_scores_watchlist
    ON weekly_scores (week_start, model_version, rank)
    INCLUDE (family_id, raw_score, calibrated_prob, is_flagged);

CREATE INDEX idx_weekly_scores_family_timeline
    ON weekly_scores (family_id, week_start DESC);

CREATE TABLE flags (
    id                UUID PRIMARY KEY,
    event_id          UUID             NOT NULL UNIQUE,
    family_id         VARCHAR(32)      NOT NULL REFERENCES families(family_id),
    week_start        DATE             NOT NULL,
    model_version     VARCHAR(64)      NOT NULL REFERENCES model_versions(version),
    status            VARCHAR(32)      NOT NULL,
    disposition_note  TEXT,
    updated_by        VARCHAR(128),
    updated_at        TIMESTAMPTZ      NOT NULL DEFAULT NOW(),
    UNIQUE (family_id, week_start, model_version)
);

CREATE TABLE reasons (
    id             BIGSERIAL PRIMARY KEY,
    family_id      VARCHAR(32)      NOT NULL REFERENCES families(family_id),
    week_start     DATE             NOT NULL,
    model_version  VARCHAR(64)      NOT NULL REFERENCES model_versions(version),
    rank_order     INTEGER          NOT NULL,
    feature        VARCHAR(128)     NOT NULL,
    feature_value  DOUBLE PRECISION,
    contribution   DOUBLE PRECISION NOT NULL,
    unit           VARCHAR(32)      NOT NULL DEFAULT 'log-odds',
    direction      VARCHAR(32)      NOT NULL,
    text           TEXT             NOT NULL,
    UNIQUE (family_id, week_start, model_version, rank_order)
);

CREATE TABLE simulations (
    id                          UUID PRIMARY KEY,
    idempotency_key             VARCHAR(128)     NOT NULL UNIQUE,
    request_hash                VARCHAR(64)      NOT NULL,
    family_id                   VARCHAR(32)      NOT NULL REFERENCES families(family_id),
    week_start                  DATE             NOT NULL,
    baseline_raw_score          DOUBLE PRECISION NOT NULL,
    baseline_calibrated_prob    DOUBLE PRECISION NOT NULL,
    counterfactual_raw_score    DOUBLE PRECISION NOT NULL,
    counterfactual_calibrated_prob DOUBLE PRECISION NOT NULL,
    model_version               VARCHAR(64)      NOT NULL,
    response_json               TEXT             NOT NULL,
    created_at                  TIMESTAMPTZ      NOT NULL DEFAULT NOW()
);

CREATE TABLE audit_log (
    id          BIGSERIAL PRIMARY KEY,
    entity_type VARCHAR(64)  NOT NULL,
    entity_id   VARCHAR(128) NOT NULL,
    action      VARCHAR(64)  NOT NULL,
    actor       VARCHAR(128) NOT NULL,
    detail      TEXT,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);
