-- Run ONCE in SSMS after seed_data.sql.
-- Lets a program accept several study groups (ADMISSION_CRITERIA alone allows only one).
USE University_Bot;
GO
CREATE TABLE PROGRAM_ACCEPTED_GROUPS (
    criteria_id  INT NOT NULL,
    group_id     INT NOT NULL,
    CONSTRAINT PK_PROGRAM_ACCEPTED_GROUPS PRIMARY KEY (criteria_id, group_id),
    CONSTRAINT FK_PAG_CRITERIA FOREIGN KEY (criteria_id) REFERENCES ADMISSION_CRITERIA(criteria_id) ON DELETE CASCADE,
    CONSTRAINT FK_PAG_GROUP    FOREIGN KEY (group_id)    REFERENCES STUDY_GROUPS(group_id)
);
CREATE INDEX IX_PAG_group ON PROGRAM_ACCEPTED_GROUPS(group_id);
GO

-- Sample data (invented, like the rest of seed_data.sql). The group already in
-- ADMISSION_CRITERIA.required_group_id is also accepted; these rows ADD more groups.
INSERT INTO PROGRAM_ACCEPTED_GROUPS (criteria_id, group_id)
SELECT c.criteria_id, g.group_id
FROM (VALUES
    ('BS Computer Science',       'Pre-Engineering'),
    ('BS Computer Science',       'A-Level Science'),
    ('BS Software Engineering',   'Pre-Engineering'),
    ('BS Software Engineering',   'A-Level Science'),
    ('BS Electrical Engineering', 'DAE'),
    ('BS Electrical Engineering', 'A-Level Science'),
    ('BBA', 'I.Com (Commerce)'), ('BBA', 'FA (Arts)'), ('BBA', 'ICS (Computer Science)'),
    ('BBA', 'Pre-Engineering'),  ('BBA', 'A-Level Commerce')
) AS v(prog, grp)
JOIN PROGRAMS p ON p.name = v.prog
JOIN ADMISSION_CRITERIA c ON c.program_id = p.program_id AND c.academic_year = 2026
JOIN STUDY_GROUPS g ON g.group_name = v.grp;
GO
SELECT COUNT(*) AS accepted_group_rows FROM PROGRAM_ACCEPTED_GROUPS;   -- expect 11
GO
