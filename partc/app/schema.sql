PRAGMA user_version = 1;

CREATE TABLE meta (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    db_tag TEXT NOT NULL CHECK (length(db_tag) = 8 AND db_tag NOT GLOB '*[^a-f0-9]*')
) STRICT;

CREATE TABLE responses (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    response_id TEXT NOT NULL UNIQUE CHECK (
        length(response_id) = 18 AND substr(response_id, 1, 2) = 'R-'
        AND substr(response_id, 3) NOT GLOB '*[^0-9A-F]*'
    ),
    submission_key TEXT NOT NULL UNIQUE CHECK (
        length(submission_key) = 36
        AND submission_key GLOB '????????-????-4???-[89ab]???-????????????'
        AND length(replace(submission_key, '-', '')) = 32
        AND replace(submission_key, '-', '') NOT GLOB '*[^0-9a-f]*'
    ),
    rating TEXT NOT NULL COLLATE BINARY CHECK (rating IN ('Good', 'OK', 'Poor')),
    created_at_utc INTEGER NOT NULL CHECK (created_at_utc >= 0)
) STRICT;

CREATE INDEX responses_by_time ON responses (created_at_utc DESC, seq DESC);
