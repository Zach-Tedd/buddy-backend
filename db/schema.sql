-- Buddy database schema (Supabase / PostgreSQL)
--
-- Reconstructed from information_schema and pg_constraint on 2026-12-01, so
-- it documents the live database rather than recreating it exactly: index
-- definitions and row-level security policies are not included. Primary
-- keys are assumed to be `id` (and the column pair for device_content).
-- For an exact copy: supabase db dump --schema-only
--
-- Changes to the database go in db/migrations/, one file per change.

CREATE TABLE organisations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL,
    type text NOT NULL,
    country_code text NOT NULL DEFAULT 'KE'::text,
    county text,
    region text,
    address text,
    contact_email text,
    contact_phone text,
    is_active boolean NOT NULL DEFAULT true,
    plan text NOT NULL DEFAULT 'pilot'::text,
    created_at timestamp with time zone NOT NULL DEFAULT now(),
    updated_at timestamp with time zone NOT NULL DEFAULT now(),
    CHECK ((plan = ANY (ARRAY['pilot'::text, 'basic'::text, 'pro'::text, 'enterprise'::text]))),
    CHECK ((type = ANY (ARRAY['school'::text, 'ngo'::text, 'government'::text, 'individual'::text])))
);

CREATE TABLE users (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid REFERENCES organisations(id),
    role text NOT NULL,
    first_name text NOT NULL,
    last_name text NOT NULL,
    email text,
    phone text,
    grade integer,
    class_section text,
    preferred_language text NOT NULL DEFAULT 'en'::text,
    gender text,
    date_of_birth date,
    is_active boolean NOT NULL DEFAULT true,
    pin text,
    last_active_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL DEFAULT now(),
    updated_at timestamp with time zone NOT NULL DEFAULT now(),
    learner_code text,  -- 20261201_learner_codes_and_consent
    tour_completed_at timestamp with time zone,  -- 20261205_learner_tour_and_colours
    ui_prefs jsonb NOT NULL DEFAULT '{}'::jsonb,  -- 20261205_learner_tour_and_colours
    UNIQUE (email),
    UNIQUE (learner_code),
    CHECK ((gender = ANY (ARRAY['male'::text, 'female'::text, 'other'::text, 'prefer_not_to_say'::text]))),
    CHECK ((grade = ANY (ARRAY[7, 8, 9]))),
    CHECK ((preferred_language = ANY (ARRAY['en'::text, 'sw'::text, 'en-sw'::text]))),
    CHECK ((role = ANY (ARRAY['student'::text, 'teacher'::text, 'school_admin'::text, 'org_admin'::text, 'system_admin'::text])))
);

CREATE TABLE devices (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id text NOT NULL,
    org_id uuid REFERENCES organisations(id),
    serial_number text NOT NULL,
    firmware_version text NOT NULL DEFAULT '1.0.0'::text,
    hardware_version text NOT NULL DEFAULT '1.0.0'::text,
    mode text NOT NULL DEFAULT 'shared'::text,
    assigned_student_id uuid,
    is_active boolean NOT NULL DEFAULT true,
    is_registered boolean NOT NULL DEFAULT false,
    last_seen_at timestamp with time zone,
    last_ip text,
    battery_level integer,
    firmware_notes text,
    manufactured_at timestamp with time zone,
    location_note text,
    created_at timestamp with time zone NOT NULL DEFAULT now(),
    updated_at timestamp with time zone NOT NULL DEFAULT now(),
    device_key_hash text,
    UNIQUE (device_id),
    CHECK ((mode = ANY (ARRAY['shared'::text, 'individual'::text]))),
    UNIQUE (serial_number)
);

CREATE TABLE device_sessions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    device_id uuid REFERENCES devices(id),
    student_id uuid REFERENCES users(id),
    org_id uuid REFERENCES organisations(id),
    started_at timestamp with time zone NOT NULL DEFAULT now(),
    ended_at timestamp with time zone,
    duration_seconds integer,
    interaction_count integer DEFAULT 0,
    wifi_ssid text,
    app_version text,
    created_at timestamp with time zone NOT NULL DEFAULT now()
);

CREATE TABLE interactions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id uuid REFERENCES device_sessions(id),
    device_id uuid REFERENCES devices(id),
    student_id uuid REFERENCES users(id),
    org_id uuid REFERENCES organisations(id),
    transcript text NOT NULL,
    language_detected text NOT NULL DEFAULT 'en'::text,
    interaction_type text NOT NULL,
    subject text,
    grade integer,
    strand_id text,
    strand_title text,
    from_cache boolean DEFAULT false,
    response_text text NOT NULL,
    response_audio_url text,
    response_latency_ms integer,
    stt_latency_ms integer,
    ai_latency_ms integer,
    tts_latency_ms integer,
    ai_model text,
    was_cached boolean DEFAULT false,
    cache_hit_key text,
    error_occurred boolean DEFAULT false,
    error_message text,
    created_at timestamp with time zone NOT NULL DEFAULT now(),
    CHECK ((grade = ANY (ARRAY[7, 8, 9]))),
    CHECK ((interaction_type = ANY (ARRAY['qa'::text, 'pronunciation'::text, 'textbook_read'::text, 'textbook_qa'::text, 'quiz'::text, 'assignment'::text]))),
    CHECK ((language_detected = ANY (ARRAY['en'::text, 'sw'::text, 'en-sw'::text]))),
    CHECK ((subject = ANY (ARRAY['science'::text, 'mathematics'::text, 'kiswahili'::text, 'english'::text, 'agriculture'::text, 'social_studies'::text, 'pre_technical'::text, 'creative_arts'::text, 'religious_education'::text, 'ai_literacy'::text])))
);

CREATE TABLE pronunciation_attempts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    interaction_id uuid REFERENCES interactions(id),
    student_id uuid REFERENCES users(id),
    org_id uuid REFERENCES organisations(id),
    target_word text NOT NULL,
    target_sentence text,
    language text NOT NULL DEFAULT 'sw-KE'::text,
    accuracy_score numeric,
    fluency_score numeric,
    completeness_score numeric,
    overall_score numeric,
    phoneme_details jsonb,
    feedback_text text,
    attempt_number integer DEFAULT 1,
    audio_url text,
    created_at timestamp with time zone NOT NULL DEFAULT now()
);

CREATE TABLE content_versions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    version text NOT NULL,
    subject text NOT NULL,
    grade integer NOT NULL,
    curriculum_year integer NOT NULL,
    change_summary text,
    file_url text,
    checksum text,
    is_current boolean DEFAULT false,
    released_at timestamp with time zone NOT NULL DEFAULT now(),
    created_at timestamp with time zone NOT NULL DEFAULT now(),
    UNIQUE (version)
);

CREATE TABLE device_content (
    device_id uuid NOT NULL REFERENCES devices(id),
    content_version_id uuid NOT NULL REFERENCES content_versions(id),
    installed_at timestamp with time zone NOT NULL DEFAULT now(),
    PRIMARY KEY (device_id, content_version_id)
);

CREATE TABLE textbook_reading_sessions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id uuid REFERENCES device_sessions(id),
    student_id uuid REFERENCES users(id),
    org_id uuid REFERENCES organisations(id),
    subject text NOT NULL,
    grade integer NOT NULL,
    chapter_id text NOT NULL,
    chapter_title text NOT NULL,
    strand_id text,
    pages_read integer DEFAULT 0,
    total_pages integer,
    completed boolean DEFAULT false,
    time_spent_seconds integer DEFAULT 0,
    questions_asked integer DEFAULT 0,
    quiz_attempted boolean DEFAULT false,
    quiz_score numeric,
    started_at timestamp with time zone NOT NULL DEFAULT now(),
    completed_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL DEFAULT now()
);

CREATE TABLE assignments (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id uuid REFERENCES organisations(id),
    teacher_id uuid REFERENCES users(id),
    title text NOT NULL,
    instructions text NOT NULL,
    instructions_audio_url text,
    subject text,
    grade integer,
    strand_id text,
    target_type text NOT NULL,
    target_value text NOT NULL,
    due_date timestamp with time zone,
    is_active boolean DEFAULT true,
    created_at timestamp with time zone NOT NULL DEFAULT now(),
    updated_at timestamp with time zone NOT NULL DEFAULT now(),
    CHECK ((target_type = ANY (ARRAY['class'::text, 'individual'::text, 'grade'::text])))
);

CREATE TABLE assignment_responses (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    assignment_id uuid REFERENCES assignments(id),
    student_id uuid REFERENCES users(id),
    device_id uuid REFERENCES devices(id),
    org_id uuid REFERENCES organisations(id),
    response_transcript text,
    response_audio_url text,
    ai_grade numeric,
    ai_feedback text,
    teacher_grade numeric,
    teacher_notes text,
    status text NOT NULL DEFAULT 'submitted'::text,
    submitted_at timestamp with time zone NOT NULL DEFAULT now(),
    graded_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL DEFAULT now(),
    CHECK ((status = ANY (ARRAY['pending'::text, 'submitted'::text, 'graded'::text, 'returned'::text])))
);

CREATE TABLE quiz_attempts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id uuid REFERENCES users(id),
    org_id uuid REFERENCES organisations(id),
    session_id uuid REFERENCES device_sessions(id),
    subject text NOT NULL,
    grade integer NOT NULL,
    strand_id text,
    question_id text,
    question_text text NOT NULL,
    question_type text NOT NULL,
    student_answer text NOT NULL,
    correct_answer text NOT NULL,
    is_correct boolean NOT NULL,
    ai_evaluation text,
    score numeric,
    feedback_given text,
    created_at timestamp with time zone NOT NULL DEFAULT now(),
    CHECK ((question_type = ANY (ARRAY['mcq'::text, 'short_answer'::text, 'true_false'::text])))
);

CREATE TABLE student_progress (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id uuid REFERENCES users(id),
    org_id uuid REFERENCES organisations(id),
    subject text NOT NULL,
    grade integer NOT NULL,
    strand_id text NOT NULL,
    strand_title text,
    interactions_count integer DEFAULT 0,
    quiz_attempts_count integer DEFAULT 0,
    quiz_correct_count integer DEFAULT 0,
    quiz_accuracy numeric,
    avg_pronunciation_score numeric,
    time_spent_seconds integer DEFAULT 0,
    last_interaction_at timestamp with time zone,
    mastery_level text DEFAULT 'not_started'::text,
    created_at timestamp with time zone NOT NULL DEFAULT now(),
    updated_at timestamp with time zone NOT NULL DEFAULT now(),
    CHECK ((mastery_level = ANY (ARRAY['not_started'::text, 'emerging'::text, 'approaching'::text, 'meeting'::text, 'exceeding'::text]))),
    UNIQUE (student_id, subject, grade, strand_id)
);

CREATE TABLE career_compass_reports (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id uuid REFERENCES users(id),
    org_id uuid REFERENCES organisations(id),
    generated_at timestamp with time zone NOT NULL DEFAULT now(),
    data_period_days integer NOT NULL,
    interaction_count integer,
    subjects_covered text[],
    top_pathway text NOT NULL,
    pathway_scores jsonb NOT NULL,
    strength_strands jsonb,
    gap_strands jsonb,
    career_suggestions text[],
    report_text text NOT NULL,
    report_pdf_url text,
    is_shared_with_parent boolean DEFAULT false,
    is_shared_with_teacher boolean DEFAULT true,
    created_at timestamp with time zone NOT NULL DEFAULT now()
);

CREATE TABLE system_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    event_type text NOT NULL,
    entity_type text,
    entity_id uuid,
    org_id uuid REFERENCES organisations(id),
    actor_id uuid,
    actor_type text,
    payload jsonb,
    ip_address text,
    severity text DEFAULT 'info'::text,
    created_at timestamp with time zone NOT NULL DEFAULT now(),
    CHECK ((actor_type = ANY (ARRAY['device'::text, 'user'::text, 'system'::text]))),
    CHECK ((severity = ANY (ARRAY['debug'::text, 'info'::text, 'warning'::text, 'error'::text, 'critical'::text])))
);

-- 20261201_learner_codes_and_consent
CREATE TABLE consents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    org_id uuid REFERENCES organisations(id),
    guardian_name text NOT NULL,
    guardian_relationship text,
    guardian_phone text,
    form_version text NOT NULL,
    providers text[] NOT NULL,
    store_transcripts boolean NOT NULL DEFAULT false,
    given_at timestamp with time zone NOT NULL DEFAULT now(),
    recorded_by uuid REFERENCES users(id),
    withdrawn_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL DEFAULT now()
);
