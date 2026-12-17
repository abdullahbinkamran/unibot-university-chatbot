USE University_Bot;
GO

-- 1) All teachers
CREATE TABLE teachers (
    teacher_id   INT IDENTITY(1,1) PRIMARY KEY,
    teacher_name VARCHAR(100) NOT NULL UNIQUE      -- e.g. 'Mr. Zahid', 'Dr. Sadaf'
);
GO

-- 2) Every slot a teacher teaches
CREATE TABLE teacher_slots (
    slot_id      INT IDENTITY(1,1) PRIMARY KEY,
    teacher_id   INT NOT NULL,
    day_of_week  VARCHAR(10) NOT NULL,
    start_time   TIME NOT NULL,                    -- 24h, e.g. '14:00:00' for 2:00 PM
    end_time     TIME NOT NULL,
    course_name  VARCHAR(100) NOT NULL,            -- e.g. 'Programming Fund'
    program      VARCHAR(30)  NOT NULL,            -- e.g. 'BSCS(AI)', 'BSSE', 'BBA(Hons)'
    section      VARCHAR(20)  NOT NULL,            -- e.g. '4A', '1F', 'Section-I'
    room         VARCHAR(20)  NOT NULL,            -- e.g. 'Lt6', 'Lab2', 'DLDLab', 'Online'
    CONSTRAINT fk_slot_teacher FOREIGN KEY (teacher_id)
        REFERENCES teachers(teacher_id) ON DELETE CASCADE,
    CONSTRAINT ck_day CHECK (day_of_week IN ('Monday','Tuesday','Wednesday','Thursday','Friday')),
    -- a teacher can't be in two places at the same time
    CONSTRAINT uq_teacher_time UNIQUE (teacher_id, day_of_week, start_time)
);
GO

CREATE INDEX idx_slots_day_time ON teacher_slots (day_of_week, start_time);
CREATE INDEX idx_slots_room     ON teacher_slots (room);
GO

USE University_Bot;
GO

-- Allow the same teacher in several sections at the same time (shared lectures)
IF EXISTS (SELECT 1 FROM sys.key_constraints WHERE name='uq_teacher_time')
    ALTER TABLE teacher_slots DROP CONSTRAINT uq_teacher_time;
GO

-- Timetable data is not included. Add your own rows to teachers and teacher_slots.
