-- Learner cards and parental consent.
--
-- Safe to run more than once. Adds a column and a table; changes no
-- existing rows.

-- 1. A learner code per student: 6 digits, the last a check digit, printed
--    on the learner card (as digits and a QR code) and used to sign in.
ALTER TABLE users ADD COLUMN IF NOT EXISTS learner_code text;
CREATE UNIQUE INDEX IF NOT EXISTS users_learner_code_key ON users (learner_code);

-- 2. Parental consent. A learner can sign in to Buddy only while they have
--    an active (not withdrawn) consent. Their own words (questions and
--    answers) are stored only if the consent says so.
CREATE TABLE IF NOT EXISTS consents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    org_id uuid REFERENCES organisations(id),
    guardian_name text NOT NULL,
    guardian_relationship text,
    guardian_phone text,
    form_version text NOT NULL,           -- which consent form was signed
    providers text[] NOT NULL,            -- services named in the form, e.g. {deepseek,groq,azure}
    store_transcripts boolean NOT NULL DEFAULT false,
    given_at timestamp with time zone NOT NULL DEFAULT now(),
    recorded_by uuid REFERENCES users(id),
    withdrawn_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS consents_student_id_idx ON consents (student_id);
