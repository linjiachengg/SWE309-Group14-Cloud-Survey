CREATE TABLE IF NOT EXISTS meta (
    singleton TINYINT PRIMARY KEY CHECK (singleton = 1),
    db_tag CHAR(8) CHARACTER SET ascii COLLATE ascii_bin NOT NULL
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS responses (
    seq BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    response_id VARCHAR(18) NOT NULL UNIQUE,
    submission_key VARCHAR(36) NOT NULL UNIQUE,
    rating VARCHAR(8) NOT NULL,
    created_at_utc BIGINT NOT NULL CHECK (created_at_utc >= 0),
    CHECK (rating IN ('Good','OK','Poor')),
    CHECK (REGEXP_LIKE(response_id,'^R-[0-9A-F]{16}$','c')),
    CHECK (REGEXP_LIKE(submission_key,'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$','c')),
    INDEX responses_by_time (created_at_utc DESC, seq DESC)
) ENGINE=InnoDB DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin;
