-- V站体育(vzhan310)竞彩归档。仅 CREATE IF NOT EXISTS,不改现有 matches/jczq_*/wx_* 表。
-- 本地 MySQL = 生产库;表已在生产建好时本脚本为幂等 no-op。

CREATE TABLE IF NOT EXISTS vzhan_match (
    vzhan_match_id VARCHAR(32) NOT NULL,
    match_id VARCHAR(64) DEFAULT NULL,
    issue_no VARCHAR(32) DEFAULT NULL,
    match_date DATE DEFAULT NULL,
    league_name VARCHAR(64) DEFAULT NULL,
    home_team VARCHAR(80) NOT NULL DEFAULT '',
    away_team VARCHAR(80) NOT NULL DEFAULT '',
    home_rank INT DEFAULT NULL,
    away_rank INT DEFAULT NULL,
    kickoff_time DATETIME DEFAULT NULL,
    match_url VARCHAR(512) DEFAULT NULL,
    total_tips INT NOT NULL DEFAULT 0,
    free_tips INT NOT NULL DEFAULT 0,
    last_scraped_at DATETIME DEFAULT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (vzhan_match_id),
    KEY idx_match_id (match_id),
    KEY idx_match_date (match_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS vzhan_intel (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    vzhan_match_id VARCHAR(32) NOT NULL,
    match_id VARCHAR(64) DEFAULT NULL,
    section VARCHAR(32) NOT NULL COMMENT '极品爆料/精品爆料/伤停名单',
    side VARCHAR(16) NOT NULL DEFAULT 'neutral' COMMENT 'home/away/neutral',
    tag VARCHAR(64) DEFAULT NULL,
    title VARCHAR(255) NOT NULL DEFAULT '',
    detail_json JSON DEFAULT NULL,
    scraped_at DATETIME DEFAULT NULL,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uk_vzhan_intel (vzhan_match_id, section, side, title(180)),
    KEY idx_vzhan_match (vzhan_match_id),
    KEY idx_match_id (match_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS vzhan_article (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    article_id VARCHAR(64) NOT NULL,
    vzhan_match_id VARCHAR(32) NOT NULL,
    match_id VARCHAR(64) DEFAULT NULL,
    author VARCHAR(64) DEFAULT NULL,
    title VARCHAR(255) NOT NULL DEFAULT '',
    url VARCHAR(512) DEFAULT NULL,
    is_free TINYINT(1) NOT NULL DEFAULT 0,
    market VARCHAR(16) NOT NULL DEFAULT 'other' COMMENT 'spf/ah/ou/nspf/other',
    line DECIMAL(5,2) DEFAULT NULL,
    line_text VARCHAR(32) DEFAULT NULL,
    selection VARCHAR(16) DEFAULT NULL COMMENT 'home/draw/away/over/under',
    odds DECIMAL(6,3) DEFAULT NULL,
    content MEDIUMTEXT,
    key_intel VARCHAR(1000) DEFAULT NULL,
    is_off_topic TINYINT(1) NOT NULL DEFAULT 0,
    result VARCHAR(16) NOT NULL DEFAULT 'pending' COMMENT 'pending/hit/half_hit/push/half_miss/miss',
    settled_at DATETIME DEFAULT NULL,
    scraped_at DATETIME DEFAULT NULL,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uk_article_id (article_id),
    KEY idx_vzhan_match (vzhan_match_id),
    KEY idx_match_id (match_id),
    KEY idx_result (result)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS vzhan_odds_ah (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    vzhan_match_id VARCHAR(32) NOT NULL,
    match_id VARCHAR(64) DEFAULT NULL,
    company VARCHAR(64) NOT NULL,
    open_handicap DECIMAL(5,2) DEFAULT NULL,
    open_handicap_text VARCHAR(32) DEFAULT NULL,
    open_home_odds DECIMAL(6,3) DEFAULT NULL,
    open_away_odds DECIMAL(6,3) DEFAULT NULL,
    close_handicap DECIMAL(5,2) DEFAULT NULL,
    close_handicap_text VARCHAR(32) DEFAULT NULL,
    close_home_odds DECIMAL(6,3) DEFAULT NULL,
    close_away_odds DECIMAL(6,3) DEFAULT NULL,
    scraped_at DATETIME DEFAULT NULL,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uk_vzhan_ah (vzhan_match_id, company),
    KEY idx_match_id (match_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS vzhan_odds_eu (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    vzhan_match_id VARCHAR(32) NOT NULL,
    match_id VARCHAR(64) DEFAULT NULL,
    company VARCHAR(64) NOT NULL,
    open_win DECIMAL(6,3) DEFAULT NULL,
    open_draw DECIMAL(6,3) DEFAULT NULL,
    open_lose DECIMAL(6,3) DEFAULT NULL,
    close_win DECIMAL(6,3) DEFAULT NULL,
    close_draw DECIMAL(6,3) DEFAULT NULL,
    close_lose DECIMAL(6,3) DEFAULT NULL,
    scraped_at DATETIME DEFAULT NULL,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uk_vzhan_eu (vzhan_match_id, company),
    KEY idx_match_id (match_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
